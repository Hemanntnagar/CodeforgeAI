"""Optional Click validation in a pre-provisioned Docker image."""

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile
from uuid import uuid4


@dataclass(frozen=True)
class Execution:
    status: str
    feedback: str = ""


def docker_command(args, timeout):
    with tempfile.TemporaryFile() as output:
        result = subprocess.run(["docker", *args], stdout=output, stderr=subprocess.STDOUT,
                                timeout=timeout)
        output.seek(max(0, output.tell() - 8000))
        return result.returncode, output.read().decode(errors="replace")


class ClickDockerRunner:
    def __init__(self, spec, manifest, image):
        if spec.repository != "click":
            raise ValueError("The optional Docker executor currently supports Click")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]*@sha256:[a-f0-9]{64}", image):
            raise ValueError("Use a trusted Docker image pinned by repository digest")
        self.image = image
        manifest = Path(manifest)
        artifact = json.loads(manifest.read_text())
        if (artifact["task_id"] != spec.task_id or artifact["baseline_commit"] != spec.baseline_commit
                or artifact["specification_sha256"] != hashlib.sha256(spec.model_dump_json().encode()).hexdigest()
                or artifact["static_validation"]["status"] != "PASSED"):
            raise ValueError("Independent verifier manifest does not match the approved specification")
        self.tests = manifest.with_name("test_independent.py").read_bytes()
        if hashlib.sha256(self.tests).hexdigest() != artifact["file_sha256"]["test_independent.py"]:
            raise ValueError("Independent verifier source digest mismatch")

    def __call__(self, checkout):
        try:
            return self.run(checkout)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return Execution("NOT_RUN", f"Isolated validation infrastructure unavailable ({type(exc).__name__})")

    def run(self, checkout):
        code, output = docker_command(["image", "inspect", self.image], 20)
        if code:
            return Execution("NOT_RUN", "Pinned validation image or Docker daemon unavailable")

        container = f"codeforge-reference-{uuid4().hex}"
        try:
            with tempfile.TemporaryDirectory(prefix="codeforge-reference-input-") as scratch:
                directory = Path(scratch)
                candidate = directory / "candidate"
                verifier = directory / "verifier"
                verifier.mkdir()
                (verifier / "test_independent.py").write_bytes(self.tests)
                checkout.git("checkout-index", "--all", f"--prefix={candidate}/")
                commands = [
                    ["create", "--name", container, "--pull", "never", "--network", "none", "--workdir", "/",
                     "--read-only", "--tmpfs", "/tmp:rw,nosuid,nodev,noexec,size=64m",
                     "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                     "--memory", "1g", "--cpus", "2", "--pids-limit", "128",
                     "--user", "65534:65534", "--log-driver", "none",
                     "--env", "PYTHONPATH=/candidate/src", "--env", "PYTEST_DISABLE_PLUGIN_AUTOLOAD=1",
                     "--env", "PYTHONDONTWRITEBYTECODE=1", "--entrypoint", "python",
                     self.image, "-m", "pytest", "-q", "--tb=no", "-p", "no:cacheprovider",
                     "/verifier/test_independent.py"],
                    ["cp", f"{directory}/.", f"{container}:/"],
                ]
                for command in commands:
                    code, output = docker_command(command, 60)
                    if code:
                        return Execution("NOT_RUN", f"Docker {command[0]} failed: {output}")
            code, output = docker_command(["start", "-a", container], 150)
            state_code, state = docker_command(["inspect", "--format",
                                                "{{.State.Status}} {{.State.ExitCode}} {{.State.OOMKilled}}",
                                                container], 20)
            exit_status = re.fullmatch(r"exited ([0-5]) false", state.strip())
            if state_code or not exit_status or "No module named pytest" in output:
                return Execution("NOT_RUN", f"Verifier did not complete normally: {state.strip()}\n{output}")
            if int(exit_status[1]) != code:
                return Execution("NOT_RUN", f"Docker exit status mismatch: {state.strip()}\n{output}")
            return Execution("PASSED" if code == 0 else "FAILED", output)
        finally:
            # Remove the container on setup failure and timeout as well as success.
            try:
                docker_command(["rm", "-f", container], 20)
            except (OSError, subprocess.TimeoutExpired):
                pass
