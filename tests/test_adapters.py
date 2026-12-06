"""Phase 6 adapter contracts and generated execution configurations."""

import subprocess
import tarfile
import tomllib

import pytest

from codeforge.adapters import (
    BaseAdapter, CppAdapter, GenericAdapter, PythonAdapter, TestSummary as Summary,
    TypeScriptAdapter, get_adapter, register_adapter, select_adapter,
)
from codeforge.analyzer.repository import RepositoryAnalyzer
from codeforge.discovery.features import Feature
from codeforge.models import GeneratedSolution, GeneratedTests, PipelineTask, RequirementSpec
from codeforge.packaging.harbor import check_package, write_task
from codeforge.settings import get_settings, repositories


@pytest.mark.parametrize(
    ("name", "adapter_type", "commit", "docker_parts", "regression"),
    [
        ("click", PythonAdapter, "08b803cf32ceb2ae6a772c62d5da42757a897d44",
         ("python:3.12-slim", "less", "pytest==9.2.0", "--no-build-isolation -e ."),
         "python -m pytest -q tests"),
        ("zod", TypeScriptAdapter, "9758cb66f47e82328f80ca59974dad0707f9ed48",
         ("node:24-bookworm", "@nubjs/nub@0.8.3", "nub install --frozen-lockfile"),
         "nub run build && nub exec --node vitest run"),
        ("jsoncpp", CppAdapter, "93acc7b155048f1a66c43235cc205519f1e7a6ea",
         ("ubuntu:24.04", "build-essential", "cmake", "python3"),
         "ctest --test-dir build --output-on-failure --no-tests=error"),
    ],
)
def test_generated_repository_package(name, adapter_type, commit, docker_parts, regression,
                                      tmp_path, monkeypatch):
    analyzer = RepositoryAnalyzer(name)
    adapter = analyzer.adapter
    assert isinstance(adapter, adapter_type)
    assert analyzer.commit == commit
    spec = adapter.spec(analyzer.config)
    assert regression in spec.regression_command
    assert spec.discovery_command
    if name == "jsoncpp":
        assert "-DJSONCPP_WITH_TESTS=ON" in spec.regression_command
        assert "src/lib_json/json_writer.cpp" in spec.feature_command
    if name == "zod":
        assert "packages/zod/src/" in spec.feature_command
        assert "vitest list" in spec.feature_discovery_command
        assert "bundle-size" in spec.regression_command

    feature = Feature(
        title="Adapter fixture", description="Describe feature behavior.", difficulty="easy",
        category="test", motivation="Exercise packaging.", target_files=["source"],
        acceptance_criteria=["Accept valid input", "Reject invalid input"], edge_cases=["Empty input"],
    )
    task = PipelineTask(
        repository=name, commit=commit, slug="adapter-fixture", difficulty="easy", feature=feature,
        requirements=RequirementSpec(
            title=feature.title, problem_statement=feature.description, background=feature.motivation,
            public_api=["public entry point"], acceptance_criteria=feature.acceptance_criteria,
            edge_cases=feature.edge_cases, backward_compatibility="Preserve existing callers",
            files_in_scope=feature.target_files,
        ),
        tests=GeneratedTests(language=adapter.language, filename=spec.filename,
                             source="placeholder feature content"),
        solution=GeneratedSolution(summary="Fixture", edits=[], patch="fixture patch"),
    )
    image = docker_parts[0] + "@sha256:" + "a" * 64
    monkeypatch.setattr("codeforge.packaging.harbor.pin_image",
                        lambda configured_image: image if configured_image == docker_parts[0] else None)
    package = write_task(task, analyzer=analyzer, destination=tmp_path / "task")
    dockerfile = (package / "environment/Dockerfile").read_text()
    assert dockerfile.startswith(f"FROM {image}\n")
    assert all(text in dockerfile for text in docker_parts)
    manifest = tomllib.loads((package / "task.toml").read_text())
    assert manifest["metadata"]["commit"] == commit
    assert manifest["environment"]["build_timeout_sec"] == (900 if name == "click" else 1800)
    assert (package / "tests" / spec.filename).is_file()
    for script in (package / "tests/test.sh", package / "solution/solve.sh"):
        subprocess.run(["bash", "-n", script], check=True)
    subprocess.run(["bash", "-n"], input=spec.regression_command, text=True, check=True)
    with tarfile.open(package / "environment/repo.tar") as snapshot:
        tracked = next(name for name in snapshot.getnames() if name in analyzer.files)
        expected = subprocess.check_output(
            ["git", "-C", analyzer.repo_path, "show", f"{commit}:{tracked}"]
        )
        with snapshot.extractfile(tracked) as archived:
            assert archived.read() == expected
    check_package(package)
    (package / "instruction.md").write_text("Changed after packaging")
    with pytest.raises(ValueError, match="checksums do not match"):
        check_package(package)


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        (["pyproject.toml", "tools/setup.ts"], PythonAdapter),
        (["tsconfig.json", "src/index.ts"], TypeScriptAdapter),
        (["CMakeLists.txt", "src/thing.cpp"], CppAdapter),
        (["src/cli.py"], PythonAdapter),
        (["README.md"], GenericAdapter),
        (["pyproject.toml", "tsconfig.json"], GenericAdapter),
    ],
)
def test_adapter_detection(files, expected):
    assert isinstance(select_adapter({}, iter(files)), expected)


def test_registration_and_override(monkeypatch):
    monkeypatch.setattr("codeforge.adapters._registry", {"generic": GenericAdapter})

    class CustomAdapter(GenericAdapter):
        language = "custom"
        markers = frozenset({"custom.lock"})

    register_adapter(CustomAdapter)
    assert isinstance(select_adapter({}, ["custom.lock"]), CustomAdapter)
    assert isinstance(select_adapter({"language": "custom"}), CustomAdapter)
    assert isinstance(select_adapter({"adapter": "generic", "language": "custom"}), GenericAdapter)
    with pytest.raises(ValueError, match="already registered"):
        register_adapter(CustomAdapter)
    with pytest.raises(ValueError, match="Unknown adapter"):
        select_adapter({"adapter": "typo"}, ["custom.lock"])


@pytest.mark.parametrize(
    ("adapter", "discovered", "empty", "output", "expected"),
    [
        (PythonAdapter(), "tests/test_cli.py::test_help\n1 test collected", "no tests collected",
         "2 passed, 1 failed, 1 error, 3 skipped in 0.25s", Summary(2, 2, 3)),
        (TypeScriptAdapter(), "[workspace] lib/help.test.ts", "",
         "\x1b[1m Tests \x1b[0m 1 failed | 8 passed | 2 skipped (11)", Summary(8, 1, 2)),
        (CppAdapter(), "Test #1: native\nTotal Tests: 1", "Total Tests: 0",
         "2/3 Test #2: fixture ...***Skipped 0.00 sec\n0 tests failed out of 3", Summary(2, 0, 1)),
        (GenericAdapter(), "", "",
         "TAP version 13\n1..3\nok 1 - ready\nnot ok 2 - broken\nok 3 # SKIP later\n", Summary(1, 1, 1)),
    ],
)
def test_discovery_and_output_parsing(adapter, discovered, empty, output, expected):
    assert adapter.verify_discovery(discovered, 0)
    assert not adapter.verify_discovery(discovered, 1)
    if not isinstance(adapter, GenericAdapter):
        assert not adapter.verify_discovery(empty, 0)
    assert adapter.parse_test_output(output) == expected
    assert adapter.parse_test_output("runner did not produce a summary") == Summary(None, None)


def test_zod_regression_failure_remains_blocking(tmp_path):
    config = repositories()["zod"]
    recorder = tmp_path / "nub"
    recorder.write_text('#!/bin/bash\nprintf "%s\\n" "$*" >> calls\n[[ "$*" == "run build" ]]\n')
    recorder.chmod(0o755)
    command = get_adapter("typescript").regression_command(config)
    result = subprocess.run(
        ["bash", "-c", 'export PATH="$PWD:$PATH"\n' + command],
        cwd=tmp_path, capture_output=True, text=True,
    )
    assert result.returncode == 1
    assert "3074" in result.stderr and "3062" in result.stderr
    assert (tmp_path / "calls").read_text().splitlines() == [
        "run build", "exec --node vitest run",
    ]


def test_generic_plan_and_execution_timeout_overrides():
    adapter = get_adapter("generic")
    assert isinstance(adapter, BaseAdapter)
    config = {"test_command": "make check", "discovery_command": "make list-tests",
              "install_command": "make init", "timeouts": {"validation": 90, "verifier": 135}}
    plan = adapter.spec(config)
    assert plan.regression_command == "make check"
    assert plan.discovery_command == "make list-tests"
    assert "bash -n /tests/test_feature.sh" in plan.feature_discovery_command
    assert "RUN make init" in adapter.dockerfile(config=config)
    settings = get_settings()
    limits = adapter.execution_timeouts(config, settings)
    assert limits.validation == 90 and limits.verifier == 135
    assert limits.build == settings.harbor.build_timeout_sec
    with pytest.raises(ValueError, match="positive integer"):
        adapter.execution_timeouts({"timeouts": {"build": -1}}, settings)
