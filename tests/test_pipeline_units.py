from pathlib import Path

from codeforge.adapters import get_adapter
from codeforge.discovery.features import Feature
from codeforge.generators.patchutil import files_to_patch
from codeforge.models import FileRewrite
from codeforge.models import GeneratedTests, PipelineTask, RequirementSpec
from codeforge.packaging.harbor import instruction_markdown, slugify, task_toml
from codeforge.pipeline import collect_status
from codeforge.settings import get_settings


def test_difficulty_target_and_harbor_version():
    settings = get_settings()
    assert settings.harbor_version == "0.25.0"
    assert settings.difficulty_target.model_dump() == {"easy": 2, "medium": 2, "hard": 1}


def test_slugify_and_adapters():
    assert slugify("Custom Help Section Ordering") == "custom-help-section-ordering"
    python = get_adapter("python")
    spec = python.spec({"test_command": "python -m pytest tests -q"})
    dockerfile = python.dockerfile(base_image="python:3.12-slim@sha256:abc", extra_packages=[])
    assert "FROM python:3.12-slim@sha256:abc" in dockerfile
    assert "COPY repo.tar" in dockerfile
    assert "/tests/test_feature.py" in python.test_sh(spec)
    assert "patch -p1" in python.solve_sh()
    mutated = python.mutate_source("def test_x():\n    assert True\n")
    assert "assert not " in mutated


def test_instruction_does_not_leak_hidden_tests():
    feature = Feature(
        title="Demo",
        description="Add a demo flag",
        difficulty="easy",
        category="cli",
        motivation="test",
        target_files=["src/click/core.py"],
        acceptance_criteria=["Flag exists", "Default is off"],
        edge_cases=["Empty input"],
    )
    req = RequirementSpec(
        task_id="click-demo-abc12345",
        title="Demo",
        repository="click",
        baseline_commit="abc1234567890abcdef1234567890abcdef12345678",
        difficulty="easy",
        feature_category="cli",
        problem_statement="Add a documented demo flag.",
        background="Click commands already accept options.",
        expected_behavior=["When --demo is passed, the flag is True."],
        functional_requirements=["Parse --demo on commands."],
        non_functional_requirements=["No measurable slowdown on help generation."],
        acceptance_criteria=["The flag is parsed", "Default remains backward compatible"],
        implementation_constraints=["Do not break existing options"],
        edge_cases=["Missing flag"],
        out_of_scope=["Rewrite the parser"],
        error_handling=["Unknown options still raise UsageError."],
        public_api=["Command(demo: bool = False)"],
        files_in_scope=["src/click/core.py"],
        backward_compatibility="Existing CLIs keep working.",
    )
    task = PipelineTask(
        repository="click",
        commit="abc",
        slug="demo",
        difficulty="easy",
        feature=feature,
        requirements=req,
    )
    text = instruction_markdown(task)
    assert "Harbor" not in text
    assert "reward" not in text.lower()
    assert "hidden" not in text.lower()
    toml = task_toml(task)
    assert 'schema_version = "1.4"' in toml
    assert 'environment_mode = "separate"' in toml
    assert 'artifacts = ["/app/src/click/core.py"]' in toml
    assert 'user = "codeforge"' in toml


def test_collect_status_reads_disk_not_fixtures(tmp_path, monkeypatch):
    status = collect_status()
    assert "validated_count" in status
    assert status["validated_count"] == sum(
        1 for item in status["tasks"] if item.get("status") == "validated"
    )
    assert Path("reports").exists() or status["task_count"] == 0


def test_files_to_patch_uses_pinned_blob():
    from codeforge.analyzer.repository import RepositoryAnalyzer
    from codeforge.analyzer.git_source import GitSource

    analyzer = RepositoryAnalyzer("click")
    git = GitSource(analyzer.repo_path, analyzer.commit)
    original = git.read_text("src/click/__init__.py")
    rewritten = original + "\n# codeforge-marker\n"
    patch = files_to_patch(git, [FileRewrite(path="src/click/__init__.py", content=rewritten)])
    assert "codeforge-marker" in patch
    assert "src/click/__init__.py" in patch


def test_generated_tests_schema():
    tests = GeneratedTests(
        language="python",
        filename="test_feature.py",
        source="def test_feature():\n    assert True\n",
    )
    assert "assert" in tests.source


def test_generated_tests_reject_external_runner_fixture():
    from codeforge.generators.artifacts import validate_generated_tests

    validate_generated_tests(
        "from click.testing import CliRunner\n\ndef test_ok():\n"
        "    assert CliRunner().invoke\n",
        language="python",
    )
    try:
        validate_generated_tests(
            "def test_bad(runner):\n    assert runner\n",
            language="python",
        )
    except ValueError as exc:
        assert "runner" in str(exc)
    else:
        raise AssertionError("expected fixture rejection")


def test_validated_status_requires_all_core_gates(tmp_path):
    from codeforge.packaging.harbor import task_fingerprint
    from codeforge.pipeline import _validated

    names = ["build", "noop", "oracle", "regression", "mutation", "repeat-1", "repeat-2"]
    validation = {
        "passed": True,
        "harbor_lint": {"passed": True},
        "harbor_oracle": {"passed": True},
        "harbor_nop": {"passed": True},
        "gates": [{"name": name, "passed": True} for name in names],
    }
    record = {"status": "validated", "validation": validation, "fingerprint": task_fingerprint(tmp_path)}
    assert _validated(record, tmp_path)
    validation["gates"].pop()
    assert not _validated(record, tmp_path)
