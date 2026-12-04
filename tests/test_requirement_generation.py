import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from codeforge.discovery.features import Feature
from codeforge.generators.ambiguity import reviewed_draft
from codeforge.generators.engine import RequirementGenerationEngine, task_id_for
from codeforge.generators.instruction import render_instruction_md
from codeforge.generators.quality import validate_requirement_spec
from codeforge.generators.spec_models import RequirementDraft
from codeforge.models import RequirementSpec
from codeforge.packaging.harbor import slugify


def _sample_feature() -> Feature:
    return Feature(
        title="Custom Help Section Ordering",
        description="Allow custom section order in help output.",
        difficulty="easy",
        category="Help Formatting",
        motivation="Developers need flexible help layouts.",
        target_files=["src/click/core.py", "src/click/formatting.py"],
        acceptance_criteria=[
            "Add optional help_section_order to Command and Group.",
            "Custom order rearranges emitted sections.",
        ],
        edge_cases=["Empty order list reverts to baseline."],
    )


def test_task_id_is_stable():
    feature = _sample_feature()
    assert task_id_for("click", feature, "08b803cf32ceb2ae6a772c62d5da42757a897d44") == (
        "click-custom-help-section-ordering-08b803cf"
    )


def test_quality_rejects_vague_acceptance_criteria():
    spec = RequirementSpec(
        task_id="click-demo-08b803cf",
        title="Demo",
        repository="click",
        baseline_commit="08b803cf32ceb2ae6a772c62d5da42757a897d44",
        difficulty="easy",
        feature_category="demo",
        problem_statement="Implement demo behavior for the benchmark task.",
        background="Click commands format help text for users.",
        expected_behavior=["Help order changes when configured."],
        public_api=["click.Command(help_section_order=None)"],
        functional_requirements=["Reorder help sections."],
        non_functional_requirements=["Default path unchanged."],
        acceptance_criteria=["It should work properly.", "Baseline help order is unchanged when unset."],
        edge_cases=["Empty order list."],
        error_handling=["Unknown section tokens are ignored."],
        backward_compatibility="Defaults unchanged.",
        implementation_constraints=["Do not break argparse compatibility."],
        out_of_scope=["New section types."],
        files_in_scope=["src/click/core.py"],
    )
    report = validate_requirement_spec(spec, known_api_names={"Command", "Group"})
    assert not report.passed
    assert any(issue.code == "vague_acceptance_criteria" for issue in report.issues)


def test_reviewed_contract_is_bound_to_proposal_and_commit():
    report = json.loads(Path("reports/click/accepted_features.json").read_text())
    feature = Feature.model_validate(report["features"][0]["feature"])
    draft, _ = reviewed_draft("click", report["commit"], feature)
    assert any("Positional arguments" in item for item in draft.expected_behavior)
    assert reviewed_draft("click", "0" * 40, feature) is None
    revised = feature.model_copy(update={"description": "A different scope."})
    assert reviewed_draft("click", report["commit"], revised) is None


def test_instruction_markdown_has_required_sections():
    spec = RequirementSpec(
        task_id="click-demo-08b803cf",
        title="Demo Feature",
        repository="click",
        baseline_commit="08b803cf32ceb2ae6a772c62d5da42757a897d44",
        difficulty="easy",
        feature_category="demo",
        problem_statement="Add demo behavior to Click without breaking defaults.",
        background="Click is a composable CLI toolkit.",
        expected_behavior=["When enabled, behavior matches acceptance criteria."],
        public_api=["click.command(..., demo: bool = False)"],
        functional_requirements=["Expose demo flag on command decorator."],
        non_functional_requirements=["No regression on unrelated commands."],
        acceptance_criteria=[
            "`--demo` sets the flag to True in CliRunner runs.",
            "Omitting `--demo` keeps the default False.",
        ],
        edge_cases=["Omitting the flag leaves the default False.", "Duplicate flags raise an error."],
        error_handling=["Invalid flag values raise BadParameter.", "Missing callback still raises UsageError."],
        backward_compatibility="Existing commands behave identically when demo is not used.",
        implementation_constraints=["Limit edits to declared files."],
        out_of_scope=["Documentation site theme changes."],
        files_in_scope=["src/click/core.py"],
    )
    text = render_instruction_md(spec)
    for heading in (
        "## Expected behavior",
        "## Public API requirements",
        "## Functional requirements",
        "## Non-functional requirements",
        "## Acceptance criteria",
        "## Error handling",
        "## Out of scope",
    ):
        assert heading in text
    assert "hidden test" not in text.lower()


def test_engine_writes_all_click_specifications(monkeypatch, tmp_path):
    from codeforge.generators import engine as engine_mod

    monkeypatch.setattr(engine_mod, "ROOT", tmp_path)
    reports = tmp_path / "reports" / "click"
    reports.mkdir(parents=True)
    (reports / "accepted_features.json").write_text(
        Path("reports/click/accepted_features.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    summary = engine_mod.generate_all_specifications("click", ai=None)
    assert len(summary) == 5
    for row in summary:
        spec_dir = tmp_path / row["path"]
        assert (spec_dir / "specification.json").exists()
        assert (spec_dir / "instruction.md").exists()
        payload = json.loads((spec_dir / "specification.json").read_text(encoding="utf-8"))
        assert payload["specification"]["task_id"] == row["task_id"]
        assert payload["specification"]["repository"] == "click"
        assert payload["quality"] == {"passed": True, "issues": []}
        spec = RequirementSpec.model_validate(payload["specification"])
        assert (spec_dir / "instruction.md").read_text() == render_instruction_md(spec)
    manifest = json.loads((reports / "specifications" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["repository"] == "click"
    assert len(manifest["tasks"]) == 5


def test_slugify_matches_spec_directory_names():
    feature = _sample_feature()
    assert slugify(feature.title) == "custom-help-section-ordering"

def test_draft_rejects_missing_expected_behavior():
    with pytest.raises(ValidationError, match="expected_behavior"):
        RequirementDraft.model_validate({"title": "Incomplete"})


def test_quality_checks_observable_contracts():
    spec = RequirementSpec.model_construct(
        repository="click",
        background="A command prints one line.",
        problem_statement="Expose the command's mode.",
        backward_compatibility="Existing invocations print the same line.",
        expected_behavior=[],
        public_api=["`click.Command.invented` selects a mode."],
        functional_requirements=["When enabled, the command must print the mode."],
        non_functional_requirements=["When enabled, the command prints the mode once."],
        acceptance_criteria=[
            "The feature should work properly.",
            "With the flag, the command prints the mode.",
            "With the flag the command prints the mode!",
        ],
        edge_cases=["When enabled, the command must not print the mode."],
        error_handling=["Invalid modes raise `click.BadParameter`."],
        implementation_constraints=["Use `inspect.iscoroutinefunction` to choose a mode."],
        out_of_scope=["Adding new modes."],
    )
    report = validate_requirement_spec(spec, known_api_names={"Command", "BadParameter"})
    assert not report.passed
    assert {issue.code for issue in report.issues} == {
        "missing_expected_behavior", "nonexistent_api", "vague_acceptance_criteria",
        "duplicate_acceptance_criteria", "implementation_restriction", "contradiction",
    }


def test_provider_retries_with_quality_feedback():
    accepted = json.loads(Path("reports/click/accepted_features.json").read_text())
    feature = Feature.model_validate(accepted["features"][0]["feature"])
    draft, _ = reviewed_draft("click", accepted["commit"], feature)
    proposal = feature.model_copy(update={"description": "A new proposal for help order."})

    class Provider:
        prompts = []

        def generate_json(self, prompt, schema):
            self.prompts.append(prompt)
            assert schema is RequirementDraft
            if len(self.prompts) == 1:
                return draft.model_copy(update={"public_api": ["`click.Command.missing`"]})
            return draft

    provider = Provider()
    spec, quality = RequirementGenerationEngine("click", provider).generate(proposal)
    assert quality.passed
    assert spec.title == feature.title
    assert len(provider.prompts) == 2
    assert "nonexistent_api" in provider.prompts[1]


def test_batch_rejects_non_novel_verdict_before_publishing(monkeypatch, tmp_path):
    from codeforge.generators import engine

    report = json.loads(Path("reports/click/accepted_features.json").read_text())
    report["features"][-1]["verdict"]["classification"] = "duplicate"
    reports = tmp_path / "reports" / "click"
    reports.mkdir(parents=True)
    (reports / "accepted_features.json").write_text(json.dumps(report))
    monkeypatch.setattr(engine, "ROOT", tmp_path)

    with pytest.raises(ValueError, match="without a novel verdict"):
        engine.generate_all_specifications("click")
    assert not (reports / "specifications").exists()
