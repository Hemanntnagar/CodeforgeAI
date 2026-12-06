"""Orchestrate discovery through Docker and Harbor validation."""

import fcntl
import json
import os
import re
import subprocess
import tempfile
from collections import Counter
from pathlib import Path

from codeforge.analyzer.repository import RepositoryAnalyzer
from codeforge.checkpoint import load_checkpoint, save_checkpoint
from codeforge.discovery.features import Feature, FeatureDiscovery
from codeforge.discovery.regeneration import execute, save_reports
from codeforge.events import emit
from codeforge.generators.artifacts import generate_mutation, generate_solution, generate_tests
from codeforge.generators.engine import RequirementGenerationEngine
from codeforge.models import PipelineTask, RequirementSpec
from codeforge.packaging.harbor import (
    harbor_cmd, lint_task, run_agent, slugify, task_fingerprint, write_task, zip_task,
)
from codeforge.providers.llm import AIProvider, AIRequestError, AIResponseError
from codeforge.settings import ROOT, get_settings, repositories
from codeforge.validation.docker import validate_package
from codeforge.validation.novelty import NoveltyValidator, RepositoryEvidence

REWARD_CHECKS = ("harbor_lint", "harbor_oracle", "harbor_nop")
KEY_BY_PROVIDER = {
    "gemini": "GEMINI_API_KEY",
    "cursor": "CURSOR_API_KEY",
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
}


def _write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as file:
        json.dump(data, file, indent=2)
        file.write("\n")
    Path(file.name).replace(path)


def _report(task, **extra):
    path = ROOT / "reports" / task.repository / "tasks" / f"{task.slug}.json"
    _write_json(path, {**task.model_dump(), **extra})


def _validated(record, directory):
    validation = record.get("validation") or {}
    gates = {gate["name"]: gate.get("passed") for gate in validation.get("gates") or []}
    required_gates = {"build", "noop", "oracle", "regression", "mutation", "repeat-1", "repeat-2"}
    return (
        record.get("status") == "validated"
        and required_gates <= gates.keys()
        and all(gates.values())
        and validation.get("passed")
        and all((validation.get(check) or {}).get("passed") for check in REWARD_CHECKS)
        and directory.is_dir()
        and record.get("fingerprint") == task_fingerprint(directory)
    )


def collect_status():
    tasks, summaries = [], {name: {"validated": 0, "total": 0} for name in repositories()}
    for file in sorted((ROOT / "reports").glob("*/tasks/*.json")):
        repository, slug = file.parent.parent.name, file.stem
        record = json.loads(file.read_text())
        summary = summaries.setdefault(repository, {"validated": 0, "total": 0})
        summary["total"] += 1
        status = record.get("status", "pending")
        if status == "validated":
            if _validated(record, ROOT / "tasks" / repository / slug):
                summary["validated"] += 1
            else:
                status = "verification_stale"
        # Tests, solutions, and log excerpts are served through explicit detail routes.
        validation = record.get("validation") or {}
        gates = validation.get("gates") or []
        harbor = {check: {key: validation[check].get(key) for key in ("passed", "reward")}
                  for check in REWARD_CHECKS if validation.get(check) is not None}
        tasks.append({
            "repository": repository, "slug": slug, "status": status,
            "feature": {"title": record["feature"]["title"]}, "difficulty": record["difficulty"],
            "validation": {"gates": [{key: gate[key] for key in ("name", "passed", "expected", "observed")}
                                     for gate in gates], "harbor": harbor},
        })
    return {"harbor_version": get_settings().harbor_version, "tasks": tasks,
            "task_count": len(tasks), "validated_count": sum(row["validated"] for row in summaries.values()),
            "repositories": summaries}


def _provider():
    provider = os.getenv("AI_PROVIDER", "gemini").lower()
    variable = KEY_BY_PROVIDER.get(provider)
    if variable is None:
        raise ValueError("Unsupported AI provider")
    if not os.getenv(variable):
        raise ValueError(f"Set {variable} locally to enable automated generation.")
    return AIProvider(**get_settings().ai.model_dump())


def _harbor_checks(directory, jobs, timeouts):
    lint = lint_task(directory)
    lint["passed"] = lint["returncode"] == 0 and json.loads(lint["stdout"]) == []
    if not lint["passed"]:
        return lint, None, None
    timeout = timeouts.build + timeouts.agent + timeouts.verifier + 60
    return lint, run_agent(directory, "oracle", jobs, timeout), run_agent(directory, "nop", jobs, timeout)


def _saved_features(analyzer, get_provider, *, refresh=False):
    name = analyzer.repository
    folder = ROOT / "reports" / name
    accepted = folder / "accepted_features.json"
    if accepted.exists() and not refresh:
        payload = json.loads(accepted.read_text())
        if payload.get("commit") == analyzer.commit and not payload.get("unfilled_slots"):
            return [Feature.model_validate(row["feature"]) for row in payload["features"]]
    ai = get_provider()
    emit("discovery", "Discovering feature candidates", repository=name)
    discovery = FeatureDiscovery(name, analyzer=analyzer, ai=ai)
    failure = "No discovery attempt executed"
    for _ in range(get_settings().novelty.max_regeneration_attempts + 1):
        try:
            features = discovery.discover(feedback=failure)
            break
        except (ValueError, AIResponseError) as exc:
            failure = str(exc)
    else:
        raise ValueError(f"Feature discovery exhausted retries. {failure}")
    emit("novelty", "Checking feasibility, overlap, and existing behavior", repository=name)
    evidence = RepositoryEvidence(analyzer, analyzer.commit)
    results = execute(features, NoveltyValidator(evidence, ai), ai,
                      get_settings().novelty.max_regeneration_attempts)
    save_reports(folder, {"repository": name, "commit": analyzer.commit,
                          "provider": ai.provider, "model": ai.model}, results)
    return [Feature.model_validate(row["feature"]) for row in results[1]]


def _task_stage(task, stage, message):
    task.status = stage
    _report(task)
    emit(stage, message, repository=task.repository, slug=task.slug)


def _requirements(task, feature, analyzer, ai):
    path = ROOT / "reports" / task.repository / "specifications" / task.slug / "specification.json"
    if path.exists():
        payload = json.loads(path.read_text())
        spec = RequirementSpec.model_validate(payload["specification"])
        if spec.baseline_commit == task.commit and payload.get("quality", {}).get("passed"):
            return spec
    spec, quality = RequirementGenerationEngine(task.repository, ai, analyzer=analyzer).generate(feature)
    _write_json(path, {"specification": spec.model_dump(), "quality": quality.model_dump()})
    return spec


def _generate_task(task, analyzer, ai):
    settings = get_settings()
    adapter = analyzer.adapter
    plan = adapter.spec(analyzer.config)
    timeouts = adapter.execution_timeouts(analyzer.config, settings)
    final = ROOT / "tasks" / task.repository / task.slug
    final.parent.mkdir(parents=True, exist_ok=True)
    _task_stage(task, "requirements", "Preparing public requirements")
    task.requirements = _requirements(task, task.feature, analyzer, ai)
    scope = set(task.requirements.files_in_scope)
    sources = set(analyzer.analyze()["source_files"])
    if not scope or not scope <= sources or not scope <= set(task.feature.target_files):
        raise ValueError("Implementation scope must contain committed source paths from the proposal")
    original = {path: analyzer.git_source.read_text(path) for path in sorted(scope)}
    if sum(len(text.encode()) for text in original.values()) > 350_000:
        raise ValueError("Source scope exceeds the generation budget")
    context = analyzer.context_engine().for_query(task.feature.title + " " + task.feature.description)
    test_feedback = solution_feedback = mutation_feedback = ""
    modified = mutation = None
    for attempt in range(settings.generation.heal_retries + 1):
        try:
            if task.tests is None:
                _task_stage(task, "tests", "Generating independent feature tests")
                try:
                    task.tests = generate_tests(ai, task.requirements, context, adapter, plan, test_feedback)
                    save_checkpoint(task.repository, task.model_dump(), task.slug)
                except AIResponseError:
                    test_feedback = "Return a complete test file matching the requested JSON schema."
                    raise
            if task.solution is None or modified is None:
                previous = task.solution
                task.solution = None
                _task_stage(task, "reference", "Generating constrained source edits")
                task.solution, modified = generate_solution(
                    ai, task.requirements, analyzer.git_source, original,
                    solution_feedback, previous=previous,
                )
                mutation = None
                save_checkpoint(task.repository, task.model_dump(), task.slug)
            if mutation is None:
                mutation = generate_mutation(
                    ai, task.requirements, task.solution, original, modified, mutation_feedback,
                )
            _task_stage(task, "validation", "Running isolated validation gates")
            with tempfile.TemporaryDirectory(dir=final.parent, prefix=".trial-") as scratch:
                scratch = Path(scratch)
                directory = write_task(task, analyzer=analyzer, destination=scratch / task.slug)
                task.task_dir = None
                mutation_file = scratch / "mutation.patch"
                mutation_file.write_text(mutation)
                attempt_logs = ROOT / "logs" / task.repository / task.slug / f"attempt-{attempt + 1}-{scratch.name[7:]}"
                task.validation = validate_package(
                    directory, attempt_logs, plan.regression_command, mutation_file,
                    timeout=timeouts.validation, repeats=settings.validation.oracle_repeats,
                    cpus=settings.validation.cpus, memory_mb=settings.validation.memory_mb,
                    build_timeout=timeouts.build,
                    on_gate=lambda gate: emit("gate", f"{gate.name}: {'passed' if gate.passed else 'failed'}",
                                              repository=task.repository, slug=task.slug),
                )
                task.validation.heal_attempts = attempt
                if not task.validation.passed:
                    failed = {gate.name: gate for gate in task.validation.gates if not gate.passed}
                    if any(name == "build" or "-setup-" in name for name in failed):
                        raise RuntimeError("Docker environment setup failed. Inspect the build or setup logs.")
                    if "baseline" in failed:
                        raise RuntimeError("The pinned upstream regression suite failed. Inspect the baseline log.")
                    fixture_issue = any(
                        "fixture '" in (gate.log_excerpt or "")
                        or "ERROR at setup of" in (gate.log_excerpt or "")
                        for name, gate in failed.items()
                        if name == "oracle" or name.startswith("repeat-")
                    )
                    if "noop" in failed or fixture_issue:
                        task.tests = None
                        detail = failed.get("noop") or next(
                            (failed[name] for name in sorted(failed)
                             if name == "oracle" or name.startswith("repeat-")),
                            None,
                        )
                        excerpt = (detail.log_excerpt if detail else "")[-4000:]
                        test_feedback = (
                            f"Baseline verifier returned {failed['noop'].observed}. "
                            "Use executable behavioral checks that reject absence of the feature."
                            if "noop" in failed else
                            "Independent tests must not rely on repository fixtures such as "
                            f"runner. Construct CliRunner() in the test module.\n{excerpt}"
                        )
                    elif any(name != "mutation" for name in failed):
                        solution_feedback = "\n".join(
                            f"{name}\n{gate.log_excerpt}" for name, gate in failed.items()
                            if name not in {"noop", "mutation"}
                        )[-12000:]
                        modified = None
                    elif "mutation" in failed:
                        mutation_feedback = (
                            "The prior mutant did not yield a clean assertion failure. "
                            "Select a different behavioral change. "
                            f"Observed verifier status: {failed['mutation'].observed}."
                        )
                        mutation = None
                    task.error = "Docker validation failed"
                    _report(task)
                    save_checkpoint(task.repository, task.model_dump(), task.slug)
                    if attempt < settings.generation.heal_retries:
                        emit("heal", f"Retry {attempt + 1} scheduled", repository=task.repository, slug=task.slug)
                    continue
                emit("harbor", "Running Harbor lint and reference/no-op trials",
                     repository=task.repository, slug=task.slug)
                lint, oracle, nop = _harbor_checks(directory, attempt_logs / "harbor", timeouts)
                task.validation.harbor_lint = lint
                task.validation.harbor_oracle = oracle
                task.validation.harbor_nop = nop
                if not all(result and result["passed"] for result in (lint, oracle, nop)):
                    raise RuntimeError("Harbor lint or reward verification failed")
                if final.exists():
                    raise FileExistsError(f"Package already exists: {final}")
                archive = zip_task(directory)
                verification = ROOT / "validation" / task.repository / task.slug
                verification.mkdir(parents=True, exist_ok=True)
                mutation_file.replace(verification / "mutation.patch")
                directory.replace(final)
                task.task_dir = str(final.relative_to(ROOT))
                archive.replace(final.with_suffix(".zip"))
                task.status = "validated"
                task.error = None
                _report(task, fingerprint=task_fingerprint(final))
                emit("validated", "Docker gates and Harbor rewards verified",
                     repository=task.repository, slug=task.slug)
                return task
        except (AIResponseError, ValueError) as exc:
            task.error = str(exc)
            if modified is not None and mutation is None:
                mutation_feedback = task.error
            elif task.status == "tests" or task.tests is None:
                task.tests = None
                test_feedback = task.error
            elif modified is None:
                solution_feedback = task.error
        if attempt < settings.generation.heal_retries:
            emit("heal", f"Retry {attempt + 1} scheduled", repository=task.repository, slug=task.slug)
    raise RuntimeError(task.error or "Validation retry limit reached")


def run_pipeline(repository, *, limit=5, analyzer=None, ai=None, refresh=False):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", repository):
        raise ValueError("Invalid repository identity")
    locks = ROOT / ".cache" / "run-locks"
    locks.mkdir(parents=True, exist_ok=True)
    with (locks / f"{repository}.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError(f"A pipeline run for {repository} is already active.") from None
        return _run_pipeline(repository, limit=limit, analyzer=analyzer, ai=ai, refresh=refresh)


def _run_pipeline(repository, *, limit, analyzer, ai, refresh):
    settings = get_settings()
    if not 1 <= limit <= settings.tasks_per_repo:
        raise ValueError(f"Task limit must be between 1 and {settings.tasks_per_repo}")
    analyzer = analyzer or RepositoryAnalyzer(repository)
    if analyzer.repository != repository:
        raise ValueError("Analyzer repository does not match the requested identity")
    emit("analysis", "Analyzing committed source, tests, documentation, and history",
         repository=repository, commit=analyzer.commit)
    analyzer.save_report()

    def get_provider():
        nonlocal ai
        if ai is None:
            ai = _provider()
        return ai

    version = harbor_cmd("--version")
    if version["returncode"] != 0 or version["stdout"].strip() != settings.harbor_version:
        raise RuntimeError(f"Harbor {settings.harbor_version} is required")
    if settings.validation.docker_network != "none":
        raise ValueError("Generated code must be validated with Docker networking disabled")
    features = _saved_features(analyzer, get_provider, refresh=refresh)
    slugs = [slugify(feature.title) for feature in features]
    if len(set(slugs)) != len(slugs):
        raise ValueError("Feature titles collide after filesystem normalization")
    tasks = []
    for feature, slug in zip(features[:limit], slugs[:limit]):
        final = ROOT / "tasks" / repository / slug
        report = ROOT / "reports" / repository / "tasks" / f"{slug}.json"
        if report.exists():
            data = json.loads(report.read_text())
            if data["commit"] == analyzer.commit and _validated(data, final):
                tasks.append(PipelineTask.model_validate(data))
                continue
        if final.exists():
            raise FileExistsError(f"Existing package requires revalidation or archival: {final}")
        provider = get_provider()
        task = PipelineTask(repository=repository, commit=analyzer.commit, slug=slug,
                            difficulty=feature.difficulty, feature=feature)
        checkpoint = load_checkpoint(repository, slug)
        if checkpoint and checkpoint.get("commit") == task.commit and checkpoint.get("feature") == feature.model_dump():
            saved = PipelineTask.model_validate(checkpoint)
            task.tests, task.solution = saved.tests, saved.solution
        try:
            _generate_task(task, analyzer, provider)
        except (AIRequestError, RuntimeError, OSError, ValueError, subprocess.SubprocessError) as exc:
            task.status = "generation_failed"
            task.error = str(exc)
            _report(task)
            emit("failed", task.error, repository=repository, slug=slug)
        save_checkpoint(repository, task.model_dump(), slug)
        tasks.append(task)
        if task.error and task.error.startswith("AI request failed"):
            break
    distribution = Counter(task.difficulty for task in tasks if task.status == "validated")
    complete = len(tasks) == limit and sum(distribution.values()) == limit
    if limit == settings.tasks_per_repo:
        complete = complete and distribution == settings.difficulty_target.model_dump()
    return {"repository": repository, "commit": analyzer.commit, "validated": dict(distribution),
            "requested": limit, "complete": complete}
