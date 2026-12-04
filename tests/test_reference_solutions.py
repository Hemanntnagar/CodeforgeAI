import hashlib
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace

import pytest

from codeforge.generators.accepted_tasks import load_task
from codeforge.solutions import engine, execution
from codeforge.solutions.execution import Execution
from codeforge.solutions.repository import check_scope, isolated_checkout


SLUG = "custom-help-section-ordering"
CORE = "src/click/core.py"


@pytest.fixture
def source(tmp_path):
    checkout = tmp_path / "original"
    checkout.mkdir()
    subprocess.run(["git", "init", "-q", str(checkout)], check=True)
    (checkout / CORE).parent.mkdir(parents=True)
    (checkout / CORE).write_text("def answer():\n    return 41\n")
    subprocess.run(["git", "-C", str(checkout), "add", CORE], check=True)
    subprocess.run(["git", "-C", str(checkout), "-c", "user.name=Tester", "-c",
                    "user.email=test@example.test", "commit", "-qm", "baseline"], check=True)
    return checkout, subprocess.check_output(
        ["git", "-C", str(checkout), "rev-parse", "HEAD"], text=True
    ).strip()


def edit(path=CORE, old="    return 41", new="    return 42"):
    return engine.ReferenceEdit(path=path, old_code=old, new_code=new)


def test_disposable_checkout_patch_integrity_and_original_unchanged(source):
    original, commit = source
    contents = (original / CORE).read_text()
    # The worktree may have user edits. Fetch and patch only the pinned commit.
    (original / CORE).write_text("# local delta\n" + contents)
    with isolated_checkout(original, commit) as candidate:
        location = candidate.path
        patch, rows = candidate.apply_candidate([edit()], {CORE: contents})
        assert rows == [{"path": CORE, "status": "modified", "added_lines": 1, "removed_lines": 1}]
        assert b"diff --git a/src/click/core.py b/src/click/core.py" in patch
        assert (candidate.path / CORE).read_text().endswith("    return 42\n")
    assert not location.exists()
    assert (original / CORE).read_text() == "# local delta\n" + contents
    with isolated_checkout(original, commit) as clean:
        clean.check_patch(patch)
        assert (clean.path / CORE).read_text() == contents


@pytest.mark.parametrize("path", [
    "tests/test_public.py", "src/click/tests/hidden.py", "src/click/reward.py",
    "src/click/formatting.py", "src/click/verifier.py", "src/click/../click/core.py",
    "src/click/.git/config.py", "src/click/core.py\n", "/src/click/core.py",
])
def test_rejects_protected_untracked_and_unsafe_paths(path):
    analyzer = SimpleNamespace(repository="click", files={CORE})
    with pytest.raises(ValueError, match="approved tracked"):
        check_scope(analyzer, [path])


@pytest.mark.parametrize("candidate, error, message", [
    (edit("tests/test_public.py"), ValueError, "outside"),
    (edit(old="    return 12"), ValueError, "exactly once"),
    (edit(new="    return 41"), ValueError, "no effective"),
    (edit(new="    return \x00"), ValueError, "binary"),
    (edit(new="    return ("), SyntaxError, "never closed"),
])
def test_rejects_bad_candidate(source, candidate, error, message):
    original, commit = source
    contents = (original / CORE).read_text()
    with isolated_checkout(original, commit) as checkout, pytest.raises(error, match=message):
        checkout.apply_candidate([candidate], {CORE: contents})
    assert (original / CORE).read_text() == contents


def configure_mock_source(source, tmp_path, monkeypatch):
    location, commit = source
    spec = load_task("click", SLUG).model_copy(update={"baseline_commit": commit, "files_in_scope": [CORE]})
    monkeypatch.setattr(engine, "ROOT", tmp_path)

    class Analyzer:
        def __init__(self, repository, *, commit):
            assert commit == spec.baseline_commit
            self.repository, self.commit, self.repo_path = repository, commit, location
            self.files = {CORE}

        def context_engine(self):
            return self

        def for_query(self, query, *, target_files):
            assert target_files == [CORE]
            return {"baseline_evidence": True}

    monkeypatch.setattr(engine, "RepositoryAnalyzer", Analyzer)
    return spec


def test_repairs_from_execution_feedback_without_receiving_verifier_source(source, tmp_path, monkeypatch):
    spec = configure_mock_source(source, tmp_path, monkeypatch)
    prompts = []
    attempts = []

    class Provider:
        provider = "mock"
        model = "test"

        def generate_json(self, prompt, schema):
            assert schema is engine.Draft
            prompts.append(json.loads(prompt.split("\n", 1)[1]))
            assert "INDEPENDENT_TEST_SENTINEL" not in prompt
            return engine.Draft(summary="Change result", edits=[edit(new=f"    return {41 + len(prompts)}")])

    (tmp_path / "test_independent.py").write_text("INDEPENDENT_TEST_SENTINEL")

    def runner(checkout):
        attempts.append((checkout.path, (checkout.path / CORE).read_text()))
        return Execution("FAILED", "Observed 42; expected 43") if len(attempts) == 1 else Execution("PASSED")

    result = engine.ReferenceEngine(spec, ai=Provider(), runner=runner).generate(attempts=2)
    assert result["validation_status"] == "VALIDATED"
    assert len(attempts) == 2 and all(not path.exists() for path, _ in attempts)
    assert prompts[1]["feedback"] == "Observed 42; expected 43"
    assert prompts[1]["prior_edits"][0]["new_code"] == "    return 42"
    assert prompts[0]["complete_in_scope_files"][CORE].endswith("    return 41\n")
    bundle = tmp_path / result["bundle"]
    assert [entry["status"] for entry in json.loads((bundle / "repair_history.json").read_text())] == [
        "FAILED", "PASSED",
    ]
    assert hashlib.sha256((bundle / "solution.patch").read_bytes()).hexdigest() == result["patch_sha256"]
    assert len((bundle / "generation.log").read_text().splitlines()) == 2


def test_exhaustion_records_rejections_without_writing_patch(source, tmp_path, monkeypatch):
    spec = configure_mock_source(source, tmp_path, monkeypatch)

    class BadProvider:
        provider = "mock"
        model = "test"

        def generate_json(self, prompt, schema):
            return engine.Draft(summary="Out of scope", edits=[edit("tests/test_x.py")])

    with pytest.raises(ValueError, match="No applicable candidate"):
        engine.ReferenceEngine(spec, ai=BadProvider()).generate(attempts=2)
    assert not list(tmp_path.rglob("solution.patch"))
    history, = tmp_path.rglob("repair_history.json")
    assert [row["status"] for row in json.loads(history.read_text())] == ["REJECTED"] * 2


def test_reviewed_solution_is_reproducible_and_unvalidated(tmp_path, monkeypatch):
    spec = load_task("click", SLUG)
    monkeypatch.setattr(engine, "ROOT", tmp_path)
    reference = engine.ReferenceEngine(spec)
    result = reference.generate(reviewed=True)
    assert result == reference.generate(reviewed=True)
    assert result["patch_applicability"] == "PASSED"
    assert result["validation_status"] == "UNVALIDATED"
    assert result["execution"]["status"] == "NOT_RUN"
    path = tmp_path / result["bundle"] / "changed_files.json"
    assert [row["path"] for row in json.loads(path.read_text())] == [CORE]


def test_docker_offline_and_verifier_digest_check(tmp_path, monkeypatch):
    spec = load_task("click", SLUG)
    manifest = next((engine.ROOT / "independent_tests" / "click" / spec.task_id).glob("*/manifest.json"))
    candidate = tmp_path / "manifest.json"
    candidate.write_bytes(manifest.read_bytes())
    (tmp_path / "test_independent.py").write_text("modified")
    image = "python@sha256:" + "c" * 64
    with pytest.raises(ValueError, match="digest mismatch"):
        execution.ClickDockerRunner(spec, candidate, image)
    runner = execution.ClickDockerRunner(spec, manifest, image)
    monkeypatch.setattr(execution, "docker_command", lambda args, timeout: (1, "denied"))
    assert runner(None).status == "NOT_RUN"


def test_docker_validation_copies_candidate_and_protects_verifier(source, monkeypatch):
    spec = load_task("click", SLUG)
    manifest = next((engine.ROOT / "independent_tests" / "click" / spec.task_id).glob("*/manifest.json"))
    image = "python@sha256:" + "c" * 64
    runner = execution.ClickDockerRunner(spec, manifest, image)
    commands = []

    def docker(args, timeout):
        commands.append(args)
        if args[0] == "create":
            assert args[args.index("--network") + 1] == "none"
            assert args[args.index("--pull") + 1] == "never"
            assert args[args.index("--user") + 1] == "65534:65534"
            assert "--read-only" in args
            assert "--volume" not in args and "--mount" not in args
        elif args[0] == "cp":
            directory = Path(args[1])
            assert not (directory / "candidate/.git").exists()
            assert (directory / "candidate" / CORE).read_text().endswith("    return 42\n")
            assert (directory / "verifier/test_independent.py").read_bytes() == runner.tests
        elif args[0] == "start":
            return 1, "FAILED test_public_behavior"
        elif args[0] == "inspect":
            return 0, "exited 1 false\n"
        return 0, ""

    monkeypatch.setattr(execution, "docker_command", docker)
    original, commit = source
    with isolated_checkout(original, commit) as checkout:
        checkout.apply_candidate([edit()], {CORE: (original / CORE).read_text()})
        assert runner(checkout) == Execution("FAILED", "FAILED test_public_behavior")
    assert [args[0] for args in commands] == ["image", "create", "cp", "start", "inspect", "rm"]
