"""Package a validated task in Harbor 0.25.0 layout and run official checks."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import tomllib
from pathlib import Path, PurePosixPath

from codeforge.adapters import GenericAdapter
from codeforge.analyzer.repository import ROOT, RepositoryAnalyzer
from codeforge.generators.instruction import render_instruction_md
from codeforge.models import PipelineTask
from codeforge.settings import get_settings
from codeforge.validation.docker import DockerUnavailable, pin_image


INTEGRITY_FILE = "SHA256SUMS.json"


def slugify(title: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    return slug[:60] or "task"


def instruction_markdown(task: PipelineTask) -> str:
    spec = task.requirements
    if spec is None:
        raise ValueError("Requirements are required to package a Harbor task")
    return render_instruction_md(spec)


def task_toml(task: PipelineTask, *, timeouts=None) -> str:
    settings = get_settings()
    harbor = settings.harbor
    timeouts = timeouts or GenericAdapter().execution_timeouts({}, settings)
    name = f"codeforge/{task.repository}-{task.slug}"
    description = (task.requirements.problem_statement[:240] if task.requirements else task.feature.description)
    description = json.dumps(" ".join(description.split()), ensure_ascii=False)
    paths = task.requirements.files_in_scope if task.requirements else []
    artifacts = []
    for path in sorted(set(paths)):
        relative = PurePosixPath(path)
        if relative.is_absolute() or ".." in relative.parts or not relative.parts or (
            relative.as_posix() != path or any(ord(char) < 32 or ord(char) == 127 for char in path)
        ):
            raise ValueError(f"Invalid source artifact path: {path}")
        artifacts.append(f"/app/{path}")
    return f"""schema_version = "{harbor.schema_version}"
artifacts = {json.dumps(artifacts, ensure_ascii=False)}

[task]
name = "{name}"
description = {description}
keywords = ["{task.repository}", "{task.difficulty}", "codeforge"]

[metadata]
difficulty = "{task.difficulty}"
category = "feature-development"
repository = "{task.repository}"
commit = "{task.commit}"
harbor_version = "{settings.harbor_version}"
author_name = "CodeForgeAI"

[verifier]
timeout_sec = {timeouts.verifier}
environment_mode = "{harbor.verifier_environment_mode}"

[agent]
timeout_sec = {timeouts.agent}
user = "codeforge"

[environment]
build_timeout_sec = {timeouts.build}
cpus = {settings.validation.cpus}
memory_mb = {settings.validation.memory_mb}
network_mode = "no-network"
"""


def write_task(task: PipelineTask, *, analyzer=None, destination=None, instruction=None) -> Path:
    if task.tests is None or task.solution is None or task.requirements is None:
        raise ValueError("Task is incomplete")
    analyzer = analyzer or RepositoryAnalyzer(task.repository, commit=task.commit)
    adapter = analyzer.adapter
    spec = adapter.spec(analyzer.config)
    if task.commit != analyzer.commit or task.tests.filename != spec.filename:
        raise ValueError("Task baseline or verifier filename does not match its adapter")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", task.repository) or not re.fullmatch(
        r"[a-z0-9][a-z0-9-]*", task.slug
    ):
        raise ValueError("Invalid task identity")
    dest = Path(destination) if destination else ROOT / "tasks" / task.repository / task.slug
    if dest.exists():
        raise FileExistsError(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".package-") as scratch:
        staged = Path(scratch) / dest.name
        _write_package(task, analyzer, spec, staged,
                       instruction_markdown(task) if instruction is None else instruction)
        (staged / INTEGRITY_FILE).write_text(
            json.dumps(_package_hashes(staged), indent=2) + "\n", encoding="utf-8",
        )
        check_package(staged)
        validate_task_schema(staged)
        staged.rename(dest)
    task.task_dir = str(dest.relative_to(ROOT)) if dest.is_relative_to(ROOT) else str(dest)
    return dest


def _write_package(task, analyzer, spec, dest, instruction):
    adapter = analyzer.adapter
    env_dir = dest / "environment"
    tests_dir = dest / "tests"
    solution_dir = dest / "solution"
    for directory in (env_dir, tests_dir, solution_dir):
        directory.mkdir(parents=True)

    with (env_dir / "repo.tar").open("wb") as archive:
        subprocess.run(
            ["git", "-C", str(analyzer.repo_path), "archive", "--format=tar", analyzer.commit],
            stdout=archive, check=True, timeout=180,
        )

    image = adapter.docker_image(analyzer.config)
    if not re.search(r"@sha256:[0-9a-f]{64}$", image):
        try:
            image = pin_image(image)
        except DockerUnavailable:
            subprocess.run(["docker", "pull", image], check=True, timeout=300)
            image = pin_image(image)
    dockerfile = adapter.dockerfile(base_image=image, extra_packages=[], config=analyzer.config)
    dockerfile += "RUN useradd --create-home --uid 2000 codeforge && chown -R codeforge:codeforge /app\n"
    (env_dir / "Dockerfile").write_text(dockerfile, encoding="utf-8")
    (dest / "instruction.md").write_text(instruction, encoding="utf-8")
    timeouts = adapter.execution_timeouts(analyzer.config, get_settings())
    (dest / "task.toml").write_text(task_toml(task, timeouts=timeouts), encoding="utf-8")
    (tests_dir / task.tests.filename).write_text(task.tests.source, encoding="utf-8")
    test_sh = adapter.test_sh(spec)
    (tests_dir / "test.sh").write_text(test_sh, encoding="utf-8")
    os.chmod(tests_dir / "test.sh", os.stat(tests_dir / "test.sh").st_mode | stat.S_IEXEC)
    (solution_dir / "feature.patch").write_text(task.solution.patch, encoding="utf-8")
    (solution_dir / "solve.sh").write_text(adapter.solve_sh(), encoding="utf-8")
    os.chmod(solution_dir / "solve.sh", os.stat(solution_dir / "solve.sh").st_mode | stat.S_IEXEC)
    (dest / "SOURCE.md").write_text(
        f"Pinned {task.repository} commit {task.commit}. Snapshot via git archive; "
        "the original clone is not modified.\n",
        encoding="utf-8",
    )


def _package_hashes(task_dir: Path) -> dict[str, str]:
    if task_dir.is_symlink() or not task_dir.is_dir():
        raise ValueError(f"Expected a regular task directory: {task_dir}")
    hashes = {}
    for path in sorted(task_dir.rglob("*")):
        relative = path.relative_to(task_dir).as_posix()
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError(f"Unsupported package entry: {relative}")
        if path.is_file() and relative != INTEGRITY_FILE:
            with path.open("rb") as file:
                hashes[relative] = hashlib.file_digest(file, "sha256").hexdigest()
    return hashes


def check_package(task_dir: Path) -> None:
    hashes = _package_hashes(task_dir)
    required = {
        "task.toml", "instruction.md", "environment/Dockerfile", "environment/repo.tar",
        "solution/solve.sh", "solution/feature.patch", "tests/test.sh", "SOURCE.md",
    }
    feature = set(hashes) - required
    if not required <= hashes.keys() or len(feature) != 1 or not next(iter(feature)).startswith("tests/"):
        raise ValueError(f"Unexpected package layout: {task_dir}")
    if any((task_dir / name).stat().st_size == 0 for name in hashes):
        raise ValueError(f"Empty package file: {task_dir}")
    if json.loads((task_dir / INTEGRITY_FILE).read_text()) != hashes:
        raise ValueError(f"Package checksums do not match: {task_dir}")
    config = tomllib.loads((task_dir / "task.toml").read_text())
    if config.get("verifier", {}).get("environment_mode") != "separate":
        raise ValueError("CodeForge tasks require a separate verifier")
    with (task_dir / "environment/repo.tar").open("rb") as archive:
        commit = subprocess.run(
            ["git", "get-tar-commit-id"], stdin=archive, capture_output=True,
            text=True, check=True, timeout=30,
        ).stdout.strip()
    if commit != config.get("metadata", {}).get("commit"):
        raise ValueError("Repository snapshot does not match the task commit")
    dockerfile = (task_dir / "environment/Dockerfile").read_text()
    if not re.match(r"FROM [^\s]+@sha256:[0-9a-f]{64}\n", dockerfile):
        raise ValueError("The environment must start from a digest-pinned image")
    for script in ("tests/test.sh", "solution/solve.sh"):
        path = task_dir / script
        if not path.stat().st_mode & stat.S_IXUSR:
            raise ValueError(f"Script must be executable: {script}")
        subprocess.run(["bash", "-n", str(path)], check=True, timeout=30)


def validate_task_schema(task_dir: Path) -> dict:
    version = harbor_cmd("--version")
    expected = get_settings().harbor_version
    if version["returncode"] or version["stdout"].strip() != expected:
        raise RuntimeError(f"Harbor {expected} is required for task schema validation")
    result = harbor_cmd(
        "lint", "--json", "--select", "invalid-task-config",
        "--select", "unknown-config-field", "--select", "invalid-task-files", str(task_dir),
    )
    if result["returncode"] or json.loads(result["stdout"]) != []:
        raise ValueError(f"Harbor rejected the task: {result['stdout']} {result['stderr']}")
    return result


def harbor_cmd(*args: str, timeout: int = 120) -> dict:
    executable = shutil.which("harbor") or str(Path.home() / ".local/bin/harbor")
    # Oracle and Nop need Docker, but do not need model or cloud credentials.
    allowed = {"PATH", "HOME", "USER", "TMPDIR", "DOCKER_HOST", "DOCKER_CONTEXT",
               "DOCKER_CONFIG", "TERM", "LANG", "LC_ALL"}
    proc = subprocess.run(
        [executable, *args], env={key: value for key, value in os.environ.items() if key in allowed},
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    return {
        "args": list(args),
        "returncode": proc.returncode,
        "stdout": proc.stdout,
        "stderr": proc.stderr,
    }


def lint_task(task_dir: Path) -> dict:
    return harbor_cmd("lint", "--json", str(task_dir))


def run_agent(task_dir: Path, agent: str, jobs_dir: Path, timeout: int) -> dict:
    expected = {"oracle": 1, "nop": 0}[agent]
    jobs_dir.mkdir(parents=True, exist_ok=True)
    name = f"{agent}-{os.urandom(8).hex()}"
    result = harbor_cmd(
        "run",
        "-p", str(task_dir),
        "-a", agent,
        "-o", str(jobs_dir),
        "--job-name", name,
        "-n", "1",
        "-y",
        timeout=timeout,
    )
    result["jobs_dir"] = str(jobs_dir / name)
    for stream in ("stdout", "stderr"):
        (jobs_dir / f"{name}.{stream}.log").write_text(result[stream], encoding="utf-8")
    trials = list((jobs_dir / name).glob("*/result.json"))
    result["passed"] = False
    if result["returncode"] == 0 and len(trials) == 1:
        trial = json.loads(trials[0].read_text())
        reward = (trial.get("verifier_result") or {}).get("rewards", {}).get("reward")
        result["reward"] = reward
        result["trial"] = str(trials[0])
        verifier = trials[0].parent / "verifier"
        reward_file = verifier / "reward.txt"
        result["passed"] = (
            trial.get("exception_info") is None
            and (trial.get("agent_info") or {}).get("name") == agent
            and reward == expected
            and reward_file.is_file()
            and reward_file.read_text().strip() == str(expected)
            and not (verifier / "reward.json").exists()
        )
    return result


def task_fingerprint(task_dir: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(task_dir.rglob("*")):
        if path.is_file():
            digest.update(path.relative_to(task_dir).as_posix().encode() + b"\0")
            with path.open("rb") as handle:
                digest.update(hashlib.file_digest(handle, "sha256").digest())
    return digest.hexdigest()


def zip_task(task_dir: Path, destination: Path | None = None) -> Path:
    """Export the complete operator package, including private grading inputs."""
    check_package(task_dir)
    validate_task_schema(task_dir)
    destination = destination or task_dir.with_suffix(".zip")
    if destination.resolve().is_relative_to(task_dir.resolve()):
        raise ValueError("The export must be outside the task directory")
    with tempfile.TemporaryDirectory(dir=destination.parent) as scratch:
        archive = shutil.make_archive(
            str(Path(scratch) / task_dir.name), "zip",
            root_dir=task_dir.parent, base_dir=task_dir.name,
        )
        return Path(archive).replace(destination)
