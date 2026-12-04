"""Run the reviewed Click pilot with fresh, resource-limited Docker containers."""

import argparse
from collections import Counter
from dataclasses import dataclass
from enum import StrEnum
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
from uuid import uuid4

from codeforge.validation.click_checks import MUTATIONS, NOOP_FAILURES


TASK = Path("tasks/click/custom-help-section-ordering")
PREFIX = "CODEFORGE_PYTEST_REPORT "
FEATURE_TESTS = NOOP_FAILURES | {
    "test_default_help_section_order", "test_invalid_order_raises_type_error",
}


class Status(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    ERROR = "ERROR"
    TIMEOUT = "TIMEOUT"
    NOT_RUN = "NOT_RUN"


@dataclass(frozen=True)
class Limits:
    cpus: float = 2
    memory_mb: int = 2048
    pids: int = 128
    timeout: float = 600
    build_timeout: float = 900
    repeats: int = 2

    def __post_init__(self):
        if min(self.cpus, self.memory_mb, self.pids, self.timeout, self.build_timeout) <= 0:
            raise ValueError("Resource limits must be positive")
        if self.repeats < 2:
            raise ValueError("At least two fresh repeats are required")


def command(evidence, name, argv, timeout, payload=None):
    log = evidence / f"{name}.log"
    start = time.monotonic()
    exit_code = None
    timed_out = False
    with log.open("w") as stream:
        try:
            exit_code = subprocess.run(
                argv, input=payload, text=True, stdout=stream, stderr=subprocess.STDOUT,
                timeout=timeout, check=False,
            ).returncode
        except subprocess.TimeoutExpired:
            timed_out = True
            stream.write(f"\nCommand exceeded {timeout}s\n")
        except OSError as exc:
            stream.write(f"\n{exc}\n")
    return {
        "command": argv, "exit_code": exit_code,
        "duration_sec": round(time.monotonic() - start, 6), "log": log.name,
        "status": Status.TIMEOUT if timed_out else Status.PASS if exit_code == 0 else Status.ERROR,
    }


def provision(task, evidence, report, limits, tag):
    with tempfile.TemporaryDirectory(prefix="codeforge-build-") as scratch:
        context = Path(scratch) / "context"
        context.mkdir()
        environment = task / "environment"
        with tarfile.open(environment / "repo.tar") as archive:
            commit = archive.pax_headers.get("comment", "")
        declared = (task / "SOURCE.md").read_text()
        if not re.fullmatch(r"[a-f0-9]{40}", commit) or commit not in declared:
            raise ValueError("Click archive commit does not match SOURCE.md")
        dockerfile = (environment / "Dockerfile").read_text()
        bases = re.findall(r"^FROM\s+(\S+)", dockerfile, flags=re.MULTILINE | re.IGNORECASE)
        if not bases or any(not re.fullmatch(r"[^@]+@sha256:[a-f0-9]{64}", x) for x in bases):
            raise ValueError("Validation base images must be pinned by digest")
        inputs = {
            "repo.tar": environment / "repo.tar",
            "pytest_probe.py": Path(__file__).with_name("pytest_probe.py"),
            "test_feature.py": task / "tests" / "test_feature.py",
        }
        for name, source in inputs.items():
            shutil.copyfile(source, context / name)
        (context / "Dockerfile").write_text(
            dockerfile.rstrip() + "\nCOPY pytest_probe.py test_feature.py /checks/\n"
        )
        shutil.copyfile(context / "Dockerfile", evidence / "Dockerfile")
        report.update(commit=commit, base_images=bases, build_inputs={
            path.name: digest(path) for path in sorted(context.iterdir())
        })
        iid = Path(scratch) / "iid"
        result = command(evidence, "build", [
            "docker", "build", "--iidfile", str(iid), "--tag", tag, str(context),
        ], limits.build_timeout)
        report["build"] = result
        if result["status"] == Status.PASS:
            # The daemon's local image ID is the immutable config digest.
            inspect = command(evidence, "image", [
                "docker", "image", "inspect", "--format", "{{.Id}}", iid.read_text().strip(),
            ], 30)
            report["image_inspect"] = inspect
            image = (evidence / inspect["log"]).read_text().strip()
            if inspect["status"] == Status.PASS and re.fullmatch(r"sha256:[a-f0-9]{64}", image):
                return image
    return None


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def test_run(evidence, name, image, limits, *, mode, patch="", mutation=None):
    container = f"codeforge-phase7-{uuid4().hex}"
    payload = evidence / f"{name}.input.json"
    payload.write_text(json.dumps({
        "patch": patch, "mutation": [mutation.old, mutation.new] if mutation else None,
    }))
    args = [
        "docker", "run", "--rm", "--interactive", "--name", container,
        "--network", "none", "--cpus", str(limits.cpus),
        "--memory", f"{limits.memory_mb}m", "--memory-swap", f"{limits.memory_mb}m",
        "--pids-limit", str(limits.pids), "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges", "--read-only",
        "--tmpfs", "/tmp:rw,exec,nosuid,nodev,size=256m,mode=1777", "--user", "65534:65534",
        "--env", "HOME=/tmp", "--env", "PYTHONDONTWRITEBYTECODE=1",
        "--env", "PYTEST_DISABLE_PLUGIN_AUTOLOAD=1", "--log-driver", "none",
        "--entrypoint", "python", image, "/checks/pytest_probe.py", mode,
    ]
    result = None
    try:
        result = command(evidence, name, args, limits.timeout, payload.read_text())
    finally:
        # Docker can leave the container running when its client is interrupted.
        if result is None or result["exit_code"] not in (0, 1):
            cleanup = command(evidence, f"{name}-cleanup", ["docker", "rm", "-f", container], 30)
            if "No such container" in (evidence / cleanup["log"]).read_text():
                cleanup["status"] = Status.PASS
            if result is not None:
                result["cleanup"] = cleanup
    result["input"] = payload.name
    if result["status"] == Status.TIMEOUT:
        return result, None
    result["status"] = Status.ERROR
    if result["exit_code"] not in (0, 1):
        result["reason"] = "Docker, patch, test discovery, or pytest execution failed"
        return result, None
    with (evidence / result["log"]).open() as stream:
        reports = [line[len(PREFIX):] for line in stream if line.startswith(PREFIX)]
    if len(reports) != 1:
        result["reason"] = "Expected one structured pytest report"
        return result, None
    try:
        probe = json.loads(reports[0])
        reason = check_probe(probe, result["exit_code"], mode)
    except (ValueError, KeyError, TypeError, AttributeError):
        result["reason"] = "Malformed structured pytest report"
        return result, None
    result["counts"] = {
        **Counter(item["result"] for item in probe["outcomes"].values()),
        "selected": len(probe["selected"]), "deselected": probe["deselected"],
        "errors": len(probe["errors"]),
    }
    if reason:
        result["reason"] = reason
        return result, None
    return result, probe


def check_probe(probe, exit_code, mode):
    selected = probe["selected"]
    outcomes = probe["outcomes"]
    if probe["errors"]:
        return "Collection, setup, or teardown errors"
    if not selected or len(set(selected)) != len(selected) or set(selected) != set(outcomes):
        return "Incomplete or empty test discovery/execution"
    if mode == "feature" and (
        len(selected) != len(FEATURE_TESTS)
        or {node.rsplit("::", 1)[-1] for node in selected} != FEATURE_TESTS
    ):
        return "Reviewed feature test inventory changed"
    if bool(exit_code) != any(row["result"] == "failed" for row in outcomes.values()):
        return "Pytest exit code and per-test results disagree"
    return None


def classify_feature(probe, stage, detector=None):
    outcomes = {node.rsplit("::", 1)[-1]: row for node, row in probe["outcomes"].items()}
    failed = {name: row for name, row in outcomes.items() if row["result"] == "failed"}
    if any(row["result"] not in {"passed", "failed"} for row in outcomes.values()):
        return Status.FAIL, "Required feature tests were skipped or marked xfail"
    if stage == "noop":
        missing = {
            name for name, row in failed.items()
            if row.get("exception") == "TypeError"
            and row.get("message") == "Command.__init__() got an unexpected keyword argument 'help_section_order'"
        }
        if failed.keys() - missing:
            return Status.ERROR, "Unrelated failure on the unmodified baseline"
        ok = missing == NOOP_FAILURES
        return (Status.PASS if ok else Status.FAIL), f"{len(missing)} expected missing-feature failures"
    if stage == "mutation":
        for name, row in failed.items():
            if row.get("exception") == "AssertionError":
                continue
            if (name == "test_invalid_order_raises_type_error"
                    and row.get("exception") == "Failed"
                    and row.get("message") == "DID NOT RAISE TypeError"):
                continue
            return Status.ERROR, "Mutation produced a non-behavioral test failure"
        ok = detector in failed
        return (Status.PASS if ok else Status.FAIL), f"Expected behavioral detector: {detector}"
    return (Status.FAIL if failed else Status.PASS), f"{len(failed)} feature test failures"


def compare_regression(baseline, candidate):
    original = baseline["outcomes"]
    actual = candidate["outcomes"]
    missing = sorted(original.keys() - actual.keys())
    added = sorted(actual.keys() - original.keys())
    newly_bad = sorted(
        name for name in original.keys() & actual.keys()
        if actual[name]["result"] != original[name]["result"]
        and actual[name]["result"] != "passed"
    )
    details = {"missing": missing, "added": added, "newly_bad": newly_bad}
    changed = missing or added or newly_bad or baseline["deselected"] != candidate["deselected"]
    return (Status.FAIL if changed else Status.PASS), details


def validate_click(task, evidence, limits=Limits()):
    evidence.mkdir(parents=True, exist_ok=False)
    tag = f"codeforge/phase7:{uuid4().hex}"
    stages = {
        name: {"status": Status.NOT_RUN}
        for name in ("baseline", "noop", "oracle", "regression", "mutation", "repeatability")
    }
    report = {"task": task.name, "stages": stages}
    try:
        image = provision(task, evidence, report, limits, tag)
        if image:
            report["image"] = image
            patch_path = task / "solution" / "feature.patch"
            patch = patch_path.read_text()
            report["reference_patch_sha256"] = digest(patch_path)
            run_stages(evidence, image, limits, stages, patch)
    except (OSError, ValueError, tarfile.TarError) as exc:
        report["error"] = str(exc)
    finally:
        cleanup = command(evidence, "image-cleanup", ["docker", "image", "rm", tag], 30)
        if "No such image" in (evidence / cleanup["log"]).read_text():
            cleanup["status"] = Status.PASS
        report["image_cleanup"] = cleanup
        report["status"] = overall(report)
        (evidence / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


def overall(report):
    statuses = [entry["status"] for entry in report["stages"].values()]
    statuses += [report[key]["status"] for key in ("build", "image_inspect", "image_cleanup")
                 if key in report]
    if report.get("error") or Status.ERROR in statuses:
        return Status.ERROR
    if Status.TIMEOUT in statuses:
        return Status.TIMEOUT
    if Status.FAIL in statuses:
        return Status.FAIL
    return Status.NOT_RUN if Status.NOT_RUN in statuses else Status.PASS


def run_stages(evidence, image, limits, stages, patch):
    def run(name, mode, solution="", mutation=None):
        return test_run(evidence, name, image, limits, mode=mode, patch=solution, mutation=mutation)

    baseline_run, baseline = run("baseline", "original")
    stages["baseline"] = baseline_run
    if baseline:
        baseline_run["status"] = Status.FAIL if baseline_run["exit_code"] else Status.PASS

    for stage, solution in (("noop", ""), ("oracle", patch)):
        result, probe = run(stage, "feature", solution)
        stages[stage] = result
        if probe:
            result["status"], result["reason"] = classify_feature(probe, stage)

    regression = None
    if baseline:
        result, regression = run("regression", "original", patch)
        stages["regression"] = result
        if regression:
            result["status"], result["comparison"] = compare_regression(baseline, regression)

    if stages["oracle"]["status"] != Status.PASS:
        return

    mutants = {}
    for mutation in MUTATIONS:
        result, probe = run(f"mutation-{mutation.category}", "feature", patch, mutation)
        mutants[mutation.category] = result
        if probe:
            result["status"], result["reason"] = classify_feature(probe, "mutation", mutation.detector)
    stages["mutation"] = {"status": aggregate(mutants), "runs": mutants}

    if stages["regression"]["status"] == Status.PASS:
        runs = {}
        for index in range(1, limits.repeats + 1):
            for mode in ("feature", "original"):
                name = f"repeat-{index}-{mode}"
                result, probe = run(name, mode, patch)
                runs[name] = result
                if probe and mode == "feature":
                    result["status"], result["reason"] = classify_feature(probe, "oracle")
                elif probe:
                    result["status"], result["comparison"] = compare_regression(regression, probe)
                    if result["status"] == Status.PASS and regression != probe:
                        result["status"] = Status.FAIL
                        result["reason"] = "Per-test outcomes differ from the initial patched run"
        stages["repeatability"] = {"status": aggregate(runs), "runs": runs}


def aggregate(runs):
    for status in (Status.ERROR, Status.TIMEOUT, Status.FAIL, Status.NOT_RUN):
        if any(run["status"] == status for run in runs.values()):
            return status
    return Status.PASS


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path, help="New directory for validation evidence")
    args = parser.parse_args()
    report = validate_click(TASK, args.evidence)
    for name, stage in report["stages"].items():
        print(f"{name}: {stage['status']}")
    print(f"Overall: {report['status']} ({args.evidence / 'report.json'})")
    return 0 if report["status"] == Status.PASS else 1


if __name__ == "__main__":
    raise SystemExit(main())
