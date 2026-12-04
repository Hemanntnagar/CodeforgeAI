"""Package a validated task in Harbor 0.25.0 layout and run official checks."""

from __future__ import annotations

import json
import hashlib
import os
import re
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path

from codeforge.adapters import GenericAdapter
from codeforge.analyzer.repository import ROOT, RepositoryAnalyzer
from codeforge.generators.instruction import render_instruction_md
from codeforge.models import PipelineTask
from codeforge.settings import get_settings
from codeforge.validation.docker import DockerUnavailable, pin_image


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
    return f"""schema_version = "{harbor.schema_version}"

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

[metadata.harbor.lint]
ignore = ["shared-verifier"]

[verifier]
timeout_sec = {timeouts.verifier}
environment_mode = "{harbor.verifier_environment_mode}"

[agent]
timeout_sec = {timeouts.agent}

[environment]
build_timeout_sec = {timeouts.build}
cpus = {settings.validation.cpus}
memory_mb = {settings.validation.memory_mb}
network_mode = "no-network"
"""


def write_task(task: PipelineTask, *, analyzer=None, destination=None) -> Path:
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
    try:
        image = pin_image(image)
    except DockerUnavailable:
        pass
    (env_dir / "Dockerfile").write_text(
        adapter.dockerfile(base_image=image, extra_packages=[], config=analyzer.config),
        encoding="utf-8",
    )
    (dest / "instruction.md").write_text(instruction_markdown(task), encoding="utf-8")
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
    task.task_dir = str(dest.relative_to(ROOT)) if dest.is_relative_to(ROOT) else str(dest)
    return dest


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
        "stdout": proc.stdout[-8000:],
        "stderr": proc.stderr[-8000:],
    }


def lint_task(task_dir: Path) -> dict:
    return harbor_cmd("lint", "--json", str(task_dir))


def run_agent(task_dir: Path, agent: str, jobs_dir: Path, timeout: int) -> dict:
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
    trials = list((jobs_dir / name).glob("*/result.json"))
    result["passed"] = False
    if result["returncode"] == 0 and len(trials) == 1:
        trial = json.loads(trials[0].read_text())
        reward = (trial.get("verifier_result") or {}).get("rewards", {}).get("reward")
        result["reward"] = reward
        result["trial"] = str(trials[0])
        result["passed"] = (
            trial.get("exception_info") is None
            and (trial.get("agent_info") or {}).get("name") == agent
            and reward == {"oracle": 1, "nop": 0}[agent]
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


def zip_task(task_dir: Path) -> Path:
    with tempfile.TemporaryDirectory(dir=task_dir.parent) as scratch:
        archive = shutil.make_archive(
            str(Path(scratch) / task_dir.name), "zip",
            root_dir=task_dir.parent, base_dir=task_dir.name,
        )
        return Path(archive).replace(task_dir.with_suffix(".zip"))
