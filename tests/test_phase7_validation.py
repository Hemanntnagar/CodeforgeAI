import json
from pathlib import Path
import subprocess
import sys

import pytest

from codeforge.validation import phase7


def probe(names, failures=None):
    failures = failures or {}
    return {
        "selected": list(names),
        "outcomes": {name: failures.get(name, {"result": "passed"}) for name in names},
        "errors": [],
        "deselected": 0,
    }


def failure(exception, message=""):
    return {"result": "failed", "exception": exception, "message": message}


def test_noop_requires_reviewed_missing_feature_failures():
    missing = failure(
        "TypeError", "Command.__init__() got an unexpected keyword argument 'help_section_order'",
    )
    failures = dict.fromkeys(phase7.NOOP_FAILURES, missing)
    baseline = probe(phase7.FEATURE_TESTS, failures)
    assert phase7.classify_feature(baseline, "noop")[0] == phase7.Status.PASS

    name = next(iter(failures))
    del baseline["outcomes"][name]
    baseline["outcomes"][name] = {"result": "passed"}
    assert phase7.classify_feature(baseline, "noop")[0] == phase7.Status.FAIL

    baseline["outcomes"][name] = failure("TypeError", "unrelated constructor failure")
    assert phase7.classify_feature(baseline, "noop")[0] == phase7.Status.ERROR


@pytest.mark.parametrize(("exception", "status"), [
    ("AssertionError", phase7.Status.PASS),
    ("SyntaxError", phase7.Status.ERROR),
    ("ImportError", phase7.Status.ERROR),
])
def test_mutation_requires_a_behavioral_failure(exception, status):
    mutant = probe(["detector"], {"detector": failure(exception)})
    assert phase7.classify_feature(mutant, "mutation", "detector")[0] == status
    assert phase7.classify_feature(probe(["detector"]), "mutation", "detector")[0] == phase7.Status.FAIL


def test_discovery_rejects_collection_errors_and_missing_tests():
    candidate = probe(phase7.FEATURE_TESTS)
    assert phase7.check_probe(candidate, 0, "feature") is None
    candidate["errors"].append("collection problem")
    assert phase7.check_probe(candidate, 1, "feature") == "Collection, setup, or teardown errors"
    candidate = probe(phase7.FEATURE_TESTS - {"test_default_help_section_order"})
    assert phase7.check_probe(candidate, 0, "feature") == "Reviewed feature test inventory changed"
    assert phase7.check_probe(probe([]), 5, "original") == "Incomplete or empty test discovery/execution"


def test_regressions_compare_test_identities_even_when_counts_match():
    baseline = probe(["a", "b"], {"a": failure("AssertionError")})
    candidate = probe(["a", "b"], {"b": failure("AssertionError")})
    status, details = phase7.compare_regression(baseline, candidate)
    assert status == phase7.Status.FAIL
    assert details["newly_bad"] == ["b"]
    assert phase7.compare_regression(baseline, baseline)[0] == phase7.Status.PASS
    assert phase7.compare_regression(baseline, probe(["a"]))[1]["missing"] == ["b"]


def test_timeout_keeps_real_exit_code_unknown_and_logs_it(tmp_path):
    result = phase7.command(tmp_path, "timeout", [sys.executable, "-c", "while True: pass"], 0.1)
    assert result["status"] == phase7.Status.TIMEOUT
    assert result["exit_code"] is None
    assert "exceeded" in (tmp_path / result["log"]).read_text()


def test_container_is_isolated_and_removed_after_timeout(tmp_path, monkeypatch):
    calls = []

    def fake_run(argv, **kwargs):
        calls.append(argv)
        if argv[:2] == ["docker", "run"]:
            assert json.loads(kwargs["input"]) == {"patch": "", "mutation": None}
            raise subprocess.TimeoutExpired(argv, kwargs["timeout"])
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(subprocess, "run", fake_run)
    result, outcome = phase7.test_run(tmp_path, "run", "sha256:example", phase7.Limits(),
                                     mode="feature")
    argv = calls[0]
    assert argv[argv.index("--network") + 1] == "none"
    assert argv[argv.index("--user") + 1] == "65534:65534"
    assert {"--read-only", "--memory", "--cpus", "--pids-limit", "--cap-drop"} <= set(argv)
    assert not {"--mount", "-v", "--privileged"} & set(argv)
    assert calls[1] == ["docker", "rm", "-f", argv[argv.index("--name") + 1]]
    assert result["status"] == phase7.Status.TIMEOUT
    assert outcome is None


def test_build_failure_records_unrun_stages(tmp_path, monkeypatch):
    def fake_run(argv, **kwargs):
        assert argv[:2] in (["docker", "build"], ["docker", "image"])
        return subprocess.CompletedProcess(argv, 1)

    monkeypatch.setattr(subprocess, "run", fake_run)
    evidence = tmp_path / "evidence"
    task = Path(__file__).resolve().parents[1] / phase7.TASK
    report = phase7.validate_click(task, evidence)
    assert report["status"] == phase7.Status.ERROR
    assert report["build"]["exit_code"] == 1
    assert all(stage["status"] == phase7.Status.NOT_RUN for stage in report["stages"].values())
    assert json.loads((evidence / "report.json").read_text())["commit"].startswith("08b803cf")
