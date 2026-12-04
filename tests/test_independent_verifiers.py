import hashlib
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from codeforge.verifiers import engine
from codeforge.verifiers.compiler import compile_suite, syntax_check
from codeforge.verifiers.models import Suite


SLUG = "custom-help-section-ordering"
CATEGORIES = ["positive", "negative", "boundary", "edge_case", "error_handling", "backward_compatibility"]


def sample(actual, expected, *, op="eq", setup=None):
    return {"cases": [{"name": "public_behavior", "categories": CATEGORIES, "criteria": [1, 2],
                       "setup": setup or [], "checks": [{"actual": actual, "expected": expected, "op": op}]}]}


@pytest.mark.parametrize(("repository", "filename", "actual", "op", "expected", "needle"), [
    ("click", "test_independent.py", "helper.CliRunner().invoke(click.Command('demo'), ['--help']).exit_code",
     "eq", "0", "def test_public_behavior"),
    ("zod", "independent.test.ts", "z.string().parse(1)", "raises", "'ZodError'", ".toThrow(z.ZodError)"),
    ("jsoncpp", "independent.cpp", "Json.Value(Json.arrayValue).size()", "eq", "0", "Json::Value"),
    ("jsoncpp", "independent.cpp", "Json.Value('bad').asInt()", "raises", "'LogicError'", "Json::LogicError"),
])
def test_adapters_render_and_statically_parse(repository, filename, actual, op, expected, needle):
    suite = Suite.model_validate(sample(actual, expected, op=op))
    files, manifest = compile_suite(repository, suite, ["first", "second"])
    assert needle in files[filename]
    assert manifest["expected_discovery"]["count"] == 1
    assert manifest["execution"]["status"] == "NOT_RUN"
    assert manifest["acceptance_criterion_coverage"]["AC-2"]["tests"] == ["public_behavior"]
    if repository == "jsoncpp":
        assert "add_test(NAME public_behavior" in files["CMakeLists.txt"]


@pytest.mark.parametrize(("actual", "op", "expected", "message"), [
    ("click.Command(", "eq", "0", "Invalid expression syntax"),
    ("os.system('id')", "eq", "0", "unknown expression"),
    ("click.Nonexistent()", "eq", "0", "Unknown public import"),
    ("click.Command('demo')._format_help()", "eq", "0", "Unknown or private"),
    ("open('data')", "eq", "0", "supported public API"),
    ("True", "eq", "True", "must observe"),
    ("str(click.Command)", "eq", "'anything'", "must observe"),
    ("cmd.name", "eq", "alias.name", "Self-comparison"),
    ("cmd.name", "contains", "''", "nonempty"),
    ("cmd.name", "raises", "'TypeError'", "public call"),
])
def test_rejects_invalid_or_vacuous_assertions(actual, op, expected, message):
    suite = Suite.model_validate(sample(actual, expected, op=op, setup=[
        {"name": "cmd", "expression": "click.Command('demo')"},
        {"name": "alias", "expression": "cmd"},
    ]))
    with pytest.raises(ValueError, match=message):
        compile_suite("click", suite, ["first", "second"])


def test_rejects_empty_uncovered_and_duplicate_cases():
    with pytest.raises(ValidationError):
        Suite.model_validate({"cases": []})
    draft = sample("click.Command('demo').name", "'demo'")
    draft["cases"][0]["criteria"] = [1]
    with pytest.raises(ValueError, match="Uncovered.*AC-2"):
        compile_suite("click", Suite.model_validate(draft), ["first", "second"])
    draft["cases"].append(draft["cases"][0])
    with pytest.raises(ValueError, match="Duplicate case"):
        compile_suite("click", Suite.model_validate(draft), ["first", "second"])
    draft["cases"][0]["checks"] = []
    with pytest.raises(ValidationError):
        Suite.model_validate(draft)


@pytest.mark.parametrize(("repository", "source"), [
    ("click", "def test_missing():\n"),
    ("zod", "test('bad', () => {"),
    ("jsoncpp", "int main("),
])
def test_native_syntax_validation_rejects_invalid_source(repository, source):
    with pytest.raises((SyntaxError, ValueError)):
        syntax_check(repository, "generated", source)


def test_reviewed_click_publishes_reproducible_manifest(tmp_path, monkeypatch):
    spec = engine.load_task("click", SLUG)
    monkeypatch.setattr(engine, "ROOT", tmp_path)
    verifier = engine.IndependentVerifierEngine(spec)
    result = verifier.reviewed()
    assert result == verifier.reviewed()
    path = tmp_path / result["manifest"]
    assert result["expected_discovery"]["count"] == 6
    assert len(result["acceptance_criterion_coverage"]) == 3
    for filename, digest in result["file_sha256"].items():
        assert hashlib.sha256((path.parent / filename).read_bytes()).hexdigest() == digest
    assert "_codeforge_verifier/test_independent.py" in result["execution"]["test_argv"]


def test_ai_receives_only_contract_and_pinned_evidence_and_retries(tmp_path, monkeypatch):
    spec = engine.load_task("click", SLUG)
    reviewed_plan = Path(engine.__file__).with_name("reviewed") / f"{spec.task_id}.json"
    good = Suite.model_validate_json(reviewed_plan.read_text())
    monkeypatch.setattr(engine, "ROOT", tmp_path)
    (tmp_path / "solution.patch").write_text("SOLUTION_SENTINEL")
    (tmp_path / "reference_impl.py").write_text("REFERENCE_SENTINEL")
    prompts = []

    class Context:
        def for_query(self, query, *, target_files):
            assert spec.title in query
            assert target_files == spec.files_in_scope
            return {"source": "BASELINE_SENTINEL"}

    class Analyzer:
        def __init__(self, repository, *, commit):
            assert repository == spec.repository
            assert commit == spec.baseline_commit
            self.commit = commit

        def context_engine(self):
            return Context()

    class Provider:
        provider = "mock"
        model = "test"

        def generate_json(self, prompt, schema):
            assert schema is Suite
            prompts.append(json.loads(prompt.split("\n", 1)[1]))
            assert "SOLUTION_SENTINEL" not in prompt and "REFERENCE_SENTINEL" not in prompt
            assert "BASELINE_SENTINEL" in prompt
            if len(prompts) == 1:
                return Suite.model_validate(sample("True", "True"))
            return good

    monkeypatch.setattr(engine, "RepositoryAnalyzer", Analyzer)
    result = engine.IndependentVerifierEngine(spec, ai=Provider()).generate(attempts=2)
    assert result["generation"] == {"method": "ai", "provider": "mock", "model": "test"}
    assert set(prompts[0]) == {"specification", "baseline", "adapter_surface", "feedback"}
    assert "must observe" in prompts[1]["feedback"]
