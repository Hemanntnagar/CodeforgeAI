"""Package a validated task in Harbor 0.25.0 layout and run official checks."""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
from pathlib import Path

from codeforge.adapters import get_adapter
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


def task_toml(task: PipelineTask) -> str:
    settings = get_settings()
    harbor = settings.harbor
    name = f"codeforge/{task.repository}-{task.slug}"
    description = (task.requirements.problem_statement[:240] if task.requirements else task.feature.description)
    description = description.replace("\n", " ").replace('"', '\\"')
    return f"""schema_version = "{harbor.schema_version}"

[task]
name = "{name}"
description = "{description}"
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
timeout_sec = {harbor.verifier_timeout_sec}
environment_mode = "{harbor.verifier_environment_mode}"

[agent]
timeout_sec = {harbor.agent_timeout_sec}

[environment]
build_timeout_sec = {harbor.build_timeout_sec}
cpus = {settings.validation.cpus}
memory_mb = {settings.validation.memory_mb}
network_mode = "no-network"
"""


def write_task(task: PipelineTask) -> Path:
    if task.tests is None or task.solution is None or task.requirements is None:
        raise ValueError("Task is incomplete")
    analyzer = RepositoryAnalyzer(task.repository)
    adapter = get_adapter(analyzer.config["adapter"])
    spec = adapter.spec(analyzer.config)
    dest = ROOT / "tasks" / task.repository / task.slug
    if dest.exists():
        shutil.rmtree(dest)
    env_dir = dest / "environment"
    tests_dir = dest / "tests"
    solution_dir = dest / "solution"
    for directory in (env_dir, tests_dir, solution_dir):
        directory.mkdir(parents=True)

    archive = subprocess.check_output(
        ["git", "-C", str(analyzer.repo_path), "archive", "--format=tar", analyzer.commit]
    )
    (env_dir / "repo.tar").write_bytes(archive)

    image = analyzer.config["docker_image"]
    try:
        image = pin_image(image)
    except DockerUnavailable:
        pass
    (env_dir / "Dockerfile").write_text(
        adapter.dockerfile(base_image=image, extra_packages=[]),
        encoding="utf-8",
    )
    (dest / "instruction.md").write_text(instruction_markdown(task), encoding="utf-8")
    (dest / "task.toml").write_text(task_toml(task), encoding="utf-8")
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
    task.task_dir = str(dest.relative_to(ROOT))
    return dest


def harbor_cmd(*args: str, timeout: int = 120) -> dict:
    executable = shutil.which("harbor") or str(Path.home() / ".local/bin/harbor")
    proc = subprocess.run(
        [executable, *args],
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
    result = harbor_cmd(
        "run",
        "-p", str(task_dir),
        "-a", agent,
        "-o", str(jobs_dir),
        "-n", "1",
        "-y",
        timeout=timeout,
    )
    result["jobs_dir"] = str(jobs_dir)
    return result


def zip_task(task_dir: Path) -> Path:
    archive = shutil.make_archive(str(task_dir), "zip", root_dir=task_dir.parent, base_dir=task_dir.name)
    return Path(archive)
