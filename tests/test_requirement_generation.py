import json
from pathlib import Path

from codeforge.discovery.features import Feature
from codeforge.generators.ambiguity import resolve_ambiguities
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


def test_ambiguity_resolver_pins_click_help_order():
    draft = RequirementDraft(
        title="Custom Help Section Ordering",
        problem_statement=(
            "Click renders help in a fixed order ('Usage', 'Options', 'Arguments', 'Commands')."
        ),
        background="Help layout is not customizable today.",
        expected_behavior=["Sections can be reordered.", "Unknown section tokens are ignored."],
        public_api=["click.Command(help_section_order: list[str] | None = None)"],
        functional_requirements=[
            "Support custom order.",
            "Preserve baseline defaults.",
            "Reorder only emitted sections.",
        ],
        non_functional_requirements=["Keep defaults.", "No extra allocations on help for unset order."],
        acceptance_criteria=[
            "Default order is maintained when unset.",
            "Arguments can appear before options when configured.",
            "Empty order list matches baseline.",
        ],
        edge_cases=["Unknown names ignored.", "Duplicate section names deduplicated."],
        error_handling=["No crash on unknown section names.", "Empty sections are skipped."],
        backward_compatibility="Fully backward compatible when help_section_order is omitted.",
        implementation_constraints=["Only reorder existing sections."],
        out_of_scope=["Custom section titles."],
        files_in_scope=["src/click/core.py"],
    )
    spec = RequirementSpec.model_validate(
        {
            **draft.model_dump(),
            "task_id": "click-custom-help-section-ordering-08b803cf",
            "repository": "click",
            "baseline_commit": "08b803cf32ceb2ae6a772c62d5da42757a897d44",
            "difficulty": "easy",
            "feature_category": "Help Formatting",
        }
    )
    resolved = resolve_ambiguities(spec, _sample_feature())
    assert "Positional arguments" in resolved.problem_statement
    assert any("baseline order" in item.lower() for item in resolved.expected_behavior)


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

    def fake_generate(self, feature, *, max_attempts=3):
        draft = RequirementDraft(
            title=feature.title,
            problem_statement=f"Implement {feature.title} in Click.",
            background=feature.motivation,
        expected_behavior=[feature.description, "When unset, baseline commit behavior is preserved."],
        public_api=[f"Extend APIs for {feature.title}"],
        functional_requirements=feature.acceptance_criteria[:3],
        non_functional_requirements=[
            "Maintain default behavior when unset.",
            "Avoid regressions in unrelated commands.",
        ],
        acceptance_criteria=feature.acceptance_criteria,
        edge_cases=(
            feature.edge_cases[:2]
            if len(feature.edge_cases) > 1
            else feature.edge_cases + ["No crash when configuration is omitted."]
        ),
        error_handling=[
            "Raise Click usage errors on invalid configuration.",
            "Preserve existing exception types for parse failures.",
        ],
            backward_compatibility="Opt-in only; defaults unchanged.",
            implementation_constraints=["Keep changes within target files."],
            out_of_scope=["Unrelated refactors."],
            files_in_scope=feature.target_files,
        )
        spec = self._finalize(draft, feature, "08b803cf32ceb2ae6a772c62d5da42757a897d44")
        spec = resolve_ambiguities(spec, feature)
        report = validate_requirement_spec(spec, known_api_names={"Command", "Group", "ParamType"})
        return spec, report

    monkeypatch.setattr(RequirementGenerationEngine, "generate", fake_generate)
    summary = engine_mod.generate_all_specifications("click", ai=None)
    assert len(summary) == 5
    for row in summary:
        spec_dir = tmp_path / row["path"]
        assert (spec_dir / "specification.json").exists()
        assert (spec_dir / "instruction.md").exists()
        payload = json.loads((spec_dir / "specification.json").read_text(encoding="utf-8"))
        assert payload["specification"]["task_id"] == row["task_id"]
        assert payload["specification"]["repository"] == "click"
    manifest = json.loads((reports / "specifications" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["repository"] == "click"
    assert len(manifest["tasks"]) == 5


def test_slugify_matches_spec_directory_names():
    feature = _sample_feature()
    assert slugify(feature.title) == "custom-help-section-ordering"