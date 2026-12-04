import json
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from codeforge.analyzer.repository import ROOT, RepositoryAnalyzer
from codeforge.discovery.features import Feature, FeatureBatch
from codeforge.discovery.regeneration import execute, save_reports
from codeforge.providers.llm import AIProvider, AIRequestError, AIResponseError
from codeforge.validation.novelty import (
    Assessment, Evidence, NoveltyValidator, RepositoryEvidence,
)


@pytest.fixture
def click_features():
    data = (ROOT / "reports/click/features.json").read_text()
    return FeatureBatch.model_validate_json(data).features


def test_existing_envvar_behavior_rejected(click_features):
    analyzer = RepositoryAnalyzer("click")
    snapshot = RepositoryEvidence(analyzer, analyzer.git("rev-parse", "HEAD"))
    ai = Mock()
    verdict = NoveltyValidator(snapshot, ai).validate(click_features[1])
    assert verdict.classification == "duplicate"
    assert verdict.method == "deterministic"
    assert {item.kind for item in verdict.evidence} == {"source", "documentation", "test"}
    assert "os.environ.get" in verdict.evidence[0].excerpt
    assert "PREFIX_COMMAND_VARIABLE" in verdict.evidence[1].excerpt
    ai.generate_json.assert_not_called()


def stub_repository(features):
    paths = {path: "source" for feature in features for path in feature.target_files}
    return SimpleNamespace(
        files=paths, click_envvar_prefix=lambda feature: [],
        collect=Mock(return_value=[Evidence(
            kind="source", path=features[0].target_files[0], line=1, excerpt="Example source",
        )]),
    )


def test_duplicate_proposal_is_guarded_before_ai(click_features):
    feature = click_features[0]
    paraphrase = feature.model_copy(update={"title": feature.title.upper() + "!"})
    ai = Mock()
    validator = NoveltyValidator(stub_repository(click_features), ai)
    verdict = validator.validate(paraphrase, [feature])
    assert verdict.classification == "duplicate"
    assert feature.title in verdict.reason
    ai.generate_json.assert_not_called()


def test_invalid_citation_cannot_accept(click_features):
    ai = Mock()
    ai.generate_json.return_value = Assessment(
        classification="novel", reason="Claim with invalid reference", confidence=0.99,
        evidence_ids=[2],
    )
    verdict = NoveltyValidator(stub_repository(click_features), ai).validate(click_features[0])
    assert verdict.classification == "needs_refinement"


def test_regeneration_revalidates_and_preserves_distribution(click_features, tmp_path):
    original = click_features[1]
    candidate = original.model_copy(update={
        "title": "Mock replacement", "description": "Distinct mock feature",
    })
    repo = stub_repository(click_features)
    ai = Mock()
    ai.generate_json.side_effect = [
        Assessment(classification=classification, reason="Mock reasoning",
                   confidence=0.95, evidence_ids=[1])
        for classification in ["novel", "duplicate", "novel", "novel", "novel"]
    ] + [
        candidate.model_copy(update={"difficulty": "hard"}),
        candidate.model_copy(update={"title": "Another mock", "description": "Another mock"}),
        Assessment(classification="novel", reason="Mock gap", confidence=0.95, evidence_ids=[1]),
    ]
    results = execute(click_features, NoveltyValidator(repo, ai), ai)
    originals, accepted, rejected, history = results
    assert len(originals) == 5
    assert len(accepted) == 5
    assert len(rejected) == 2
    assert [row["attempt"] for row in history] == [1, 2]
    assert "preserve easy" in history[0]["result"]["verdict"]["reason"]
    assert history[1]["result"]["verdict"]["classification"] == "novel"
    regeneration_payloads = [
        json.loads(call.args[0][call.args[0].index("{"):])
        for call in ai.generate_json.call_args_list if call.args[1] is Feature
    ]
    assert [payload["required_difficulty"] for payload in regeneration_payloads] == ["easy", "easy"]
    assert any(call.args[1] == "Mock reasoning" for call in repo.collect.call_args_list if len(call.args) > 1)
    summary = save_reports(tmp_path, {"commit": "mock-commit"}, results)
    assert summary["accepted_counts"] == {"easy": 2, "medium": 2, "hard": 1}
    assert len(list(tmp_path.glob("*.json"))) == 4
    for report in tmp_path.glob("*.json"):
        payload = json.loads(report.read_text())
        assert payload["commit"] == "mock-commit"
        assert payload["run_id"] == summary["run_id"]


def test_regeneration_stops_at_attempt_limit(click_features):
    ai = Mock()
    original = click_features[0]

    def respond(prompt, schema):
        if schema is Feature:
            return original
        return Assessment(
            classification="duplicate" if original.title in json.loads(prompt[prompt.index("{"):])["proposal"]["title"]
            else "novel", confidence=0.95, reason="Mock assessment", evidence_ids=[1],
        )

    ai.generate_json.side_effect = respond
    results = execute(click_features, NoveltyValidator(stub_repository(click_features), ai), ai, 2)
    assert len(results[1]) == 4
    assert len(results[3]) == 2
    assert all(row["result"]["verdict"]["classification"] == "duplicate" for row in results[3])


@pytest.fixture
def provider(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    provider = AIProvider(max_retries=2)
    provider._request = Mock()
    return provider


@pytest.mark.parametrize("response", ["not json", "```", '{"classification":"invalid"}'])
def test_invalid_ai_responses_are_safe_and_uncached(provider, response):
    provider._request.return_value = response
    for _ in range(2):
        with pytest.raises(AIResponseError, match="requested JSON format"):
            provider.generate_json("prompt", Assessment)
    assert provider._request.call_count == 2


def test_transient_retries_and_validated_cache(provider, monkeypatch):
    sleep = Mock()
    monkeypatch.setattr("codeforge.providers.llm.time.sleep", sleep)
    provider._request.side_effect = [
        httpx.ConnectError("sensitive detail"), httpx.ReadTimeout("sensitive detail"), '{"ok": true}',
    ]
    assert provider.generate_json("prompt") == {"ok": True}
    assert provider.generate_json("prompt") == {"ok": True}
    assert provider._request.call_count == 3
    assert [call.args[0] for call in sleep.call_args_list] == [1, 2]


def test_retry_limit_and_redacted_error(provider, monkeypatch):
    monkeypatch.setattr("codeforge.providers.llm.time.sleep", Mock())
    provider._request.side_effect = httpx.ConnectError("sensitive detail")
    with pytest.raises(AIRequestError, match=r"^AI request failed \(ConnectError\)$"):
        provider.generate_json("prompt")
    assert provider._request.call_count == 3


def test_invalid_distribution_is_rejected(click_features):
    with pytest.raises(ValueError, match="two easy"):
        execute(click_features[:-1], Mock(), Mock())


def test_repository_search_cites_real_lines_and_history(click_features):
    analyzer = RepositoryAnalyzer("click")
    snapshot = RepositoryEvidence(analyzer, analyzer.git("rev-parse", "HEAD"))
    evidence = snapshot.collect(click_features[0])
    assert {"source", "test", "documentation", "history"} <= {item.kind for item in evidence}
    for item in evidence:
        if item.line is None:
            assert analyzer.git("show", "-s", "--format=%s", item.path) == item.excerpt
        else:
            assert item.excerpt.startswith(snapshot.lines(item.path)[item.line - 1])


def test_provider_failure_does_not_accept_proposals(click_features):
    ai = Mock()
    ai.generate_json.side_effect = AIRequestError("AI request failed (HTTP 403)")
    originals, accepted, rejected, history = execute(
        click_features, NoveltyValidator(stub_repository(click_features), ai), ai,
    )
    assert not accepted and not history
    assert originals == rejected
    assert all(row["verdict"]["method"] == "unavailable" for row in originals)
