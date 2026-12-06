"""Run independently provisioned validation gates against a Harbor package."""

import hashlib
import subprocess
import tempfile
import time
from pathlib import Path
from uuid import uuid4


class DockerUnavailable(RuntimeError):
    pass


def pin_image(image: str) -> str:
    result = subprocess.run(
        ["docker", "image", "inspect", "--format", "{{index .RepoDigests 0}}", image],
        capture_output=True, text=True, timeout=30,
    )
    if result.returncode or "@sha256:" not in result.stdout:
        raise DockerUnavailable(f"Docker image digest unavailable for {image}")
    return result.stdout.strip()


def validate_package(task, evidence, regression, mutation, *, timeout=600, repeats=2,
                     cpus=2, memory_mb=2048, build_timeout=900, on_gate=None):
    from codeforge.models import GateResult, ValidationReport

    task, evidence = Path(task).resolve(), Path(evidence).resolve()
    evidence.mkdir(parents=True, exist_ok=True)
    if repeats < 2:
        raise ValueError("Repeatability requires at least two oracle repeats")
    gates = []

    def execute(name, command, expected, limit):
        start = time.monotonic()
        with (evidence / f"{name}.log").open("w") as log:
            try:
                code = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT,
                                      timeout=limit).returncode
            except subprocess.TimeoutExpired:
                log.write("\nCommand timed out.\n")
                code = 124
            except OSError as exc:
                log.write(f"\n{exc}\n")
                code = 125
        path = evidence / f"{name}.log"
        with path.open("rb") as log:
            log.seek(max(0, path.stat().st_size - 8192))
            output = log.read().decode(errors="replace")
        gate = GateResult(name=name, expected=str(expected), observed=str(code),
                          passed=code == expected, duration_sec=time.monotonic() - start,
                          log_excerpt=output, log_path=str(path))
        gates.append(gate)
        if on_gate:
            on_gate(gate)
        return gate

    build_key = hashlib.sha256()
    for path in ("Dockerfile", "repo.tar"):
        with (task / "environment" / path).open("rb") as file:
            build_key.update(hashlib.file_digest(file, "sha256").digest())
    image = f"codeforge/validation:{build_key.hexdigest()}"
    built = execute("build", ["docker", "build", "-t", image, str(task / "environment")],
                    0, build_timeout)
    if not built.passed:
        return ValidationReport(passed=False, gates=gates)

    verify = (
        'rm -f /logs/verifier/reward.txt; bash /tests/test.sh || exit 70; '
        'reward=$(cat /logs/verifier/reward.txt) || exit 71; '
        'case "$reward" in 1) exit 0;; 0) exit 10;; *) exit 72;; esac'
    )
    solve = "bash /solution/solve.sh || exit 73; "
    stages = [
        ("baseline", regression, 0, False),
        ("noop", verify, 10, False),
        ("oracle", solve + verify, 0, True),
        ("regression", solve + regression, 0, True),
        ("mutation", solve + "patch -p1 < /mutant.patch || exit 74; " + verify, 10, True),
        *((f"repeat-{index}", solve + verify, 0, True) for index in range(1, repeats + 1)),
    ]
    for name, script, expected, use_solution in stages:
        container = f"codeforge-{uuid4().hex}"
        with tempfile.TemporaryDirectory(prefix="codeforge-gate-") as scratch:
            data = Path(scratch)
            # Copy material into fresh containers through Docker, with no host bind mounts.
            import shutil

            shutil.copytree(task / "tests", data / "tests")
            if use_solution:
                shutil.copytree(task / "solution", data / "solution")
            if name == "mutation":
                shutil.copyfile(mutation, data / "mutant.patch")
            setup = [
                "docker", "create", "--name", container, "--network", "none",
                "--memory", f"{memory_mb}m", "--cpus", str(cpus), "--pids-limit", "512",
                "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                "--user", "codeforge", "--env", "HOME=/home/codeforge",
                "--tmpfs", "/logs:rw,noexec,nosuid,nodev,size=16m,mode=1777",
                "--entrypoint", "bash", image, "-c", script,
            ]
            try:
                for operation in (setup, ["docker", "cp", f"{scratch}/.", f"{container}:/"]):
                    execute(f"{name}-setup-{operation[1]}", operation, 0, 60)
                    if not gates[-1].passed:
                        break
                else:
                    execute(name, ["docker", "start", "-a", container], expected, timeout)
            finally:
                subprocess.run(["docker", "rm", "-f", container], capture_output=True,
                               timeout=30, check=False)
        if name == "baseline" and not gates[-1].passed:
            break
    return ValidationReport(passed=all(gate.passed for gate in gates), gates=gates)
