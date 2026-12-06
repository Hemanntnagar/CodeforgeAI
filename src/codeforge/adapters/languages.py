"""Build and test conventions for the bundled language adapters."""

import re
from pathlib import PurePosixPath
from shlex import join, quote

from .base import BaseAdapter, TestSummary, clean_output


class PythonAdapter(BaseAdapter):
    language = "python"
    filename = "test_feature.py"
    image = "python:3.12-slim"
    markers = frozenset({"pyproject.toml", "setup.py", "setup.cfg"})
    extensions = frozenset({"py", "pyi"})
    test_authoring = (
        "Use a standalone pytest module with no repository conftest fixtures. "
        "For Click, import CliRunner from click.testing and construct it inside each "
        "test (runner = CliRunner()). Do not take a bare runner fixture parameter."
    )

    def native_test_command(self, config):
        return config.get("test_command", f"python -m pytest -q {quote(config.get('test_dir', '.'))}")

    def discovery_command(self, config):
        target = quote(config.get("test_dir", "."))
        return config.get("discovery_command", f"python -m pytest --collect-only -q {target}")

    def feature_command(self, config):
        target = quote(f"/tests/{self.feature_filename(config)}")
        return config.get("feature_command", f"python -m pytest -q -p no:cacheprovider {target}")

    def verify_discovery(self, output, returncode):
        return returncode == 0 and bool(re.search(r"(?m)^\S.*\.py::\S", clean_output(output)))

    def parse_test_output(self, output):
        counts = {}
        for line in clean_output(output).splitlines():
            line = line.strip(" =")
            if re.search(r"\bin \d+(?:\.\d+)?s$", line):
                counts = {key: int(value) for value, key in re.findall(
                    r"(\d+) (passed|failed|error(?:s)?|skipped)\b", line
                )}
        if not counts:
            return super().parse_test_output(output)
        return TestSummary(counts.get("passed", 0), counts.get("failed", 0) + counts.get("error", 0)
                           + counts.get("errors", 0), counts.get("skipped", 0))


class TypeScriptAdapter(BaseAdapter):
    language = "typescript"
    filename = "codeforge.feature.test.ts"
    image = "node:24-bookworm"
    markers = frozenset({"tsconfig.json"})
    extensions = frozenset({"ts", "tsx", "mts", "cts"})
    test_authoring = "Use Vitest."
    baseline_rule = ("Use runtime checks for a missing API before calling it. Keep the test "
                     "collectable against the baseline and avoid named imports of missing exports.")

    def runner(self, config):
        return config.get("vitest_command", "npx --no-install vitest")

    def native_test_command(self, config):
        return config.get("test_command", f"{self.runner(config)} run")

    def discovery_command(self, config):
        return config.get("discovery_command", f"{self.runner(config)} list --filesOnly")

    def feature_target(self, config):
        return str(PurePosixPath(config.get("feature_test_dir", config.get("source_dir", ".")))
                   / self.feature_filename(config))

    def feature_discovery_command(self, config):
        if "feature_discovery_command" in config or "feature_command" in config:
            return super().feature_discovery_command(config)
        source = quote(f"/tests/{self.feature_filename(config)}")
        target = quote(self.feature_target(config))
        case_prefix = quote(f"{self.feature_filename(config)} > ")
        return (
            f"(cmp -s {source} {target} || (set -o noclobber; cat {source} > {target})) && "
            f"{self.runner(config)} list {target} | grep -F -- {case_prefix}"
        )

    def feature_command(self, config):
        target = quote(self.feature_target(config))
        return config.get("feature_command", f"{self.runner(config)} run {target}")

    def verify_discovery(self, output, returncode):
        return returncode == 0 and bool(re.search(
            r"(?m)\.(?:test|spec)\.[cm]?[jt]sx?\s*$", clean_output(output)
        ))

    def parse_test_output(self, output):
        match = re.search(r"(?m)^\s*Tests\s+(.+)$", clean_output(output))
        if not match:
            return super().parse_test_output(output)
        counts = {key: int(value) for value, key in re.findall(
            r"(\d+) (passed|failed|skipped)\b", match[1]
        )}
        return TestSummary(counts.get("passed", 0), counts.get("failed", 0), counts.get("skipped", 0))


class CppAdapter(BaseAdapter):
    language = "cpp"
    filename = "test_feature.cpp"
    image = "ubuntu:24.04"
    packages = ("build-essential", "cmake")
    markers = frozenset({"CMakeLists.txt", "meson.build"})
    extensions = frozenset({"cpp", "cc", "cxx", "hpp"})
    test_authoring = "Use a standalone main returning 1 on failed checks (without assert/abort)."
    baseline_rule = ("Compile against both revisions. Use C++17 dependent expressions and conditional "
                     "instantiation to test for a missing API, and return 1 when it is unavailable.")

    def build_command(self, config):
        directory = quote(config.get("build_dir", "build"))
        return config.get("build_command",
                          f"cmake -S . -B {directory} && cmake --build {directory}")

    def native_test_command(self, config):
        directory = quote(config.get("build_dir", "build"))
        return config.get("test_command",
                          f"ctest --test-dir {directory} --output-on-failure --no-tests=error")

    def discovery_command(self, config):
        directory = quote(config.get("build_dir", "build"))
        return config.get("discovery_command", f"ctest --test-dir {directory} -N --no-tests=error")

    def feature_command(self, config):
        compile_command = join([
            config.get("cxx", "c++"), *config.get("feature_compile_flags", ("-std=c++17",)),
            f"/tests/{self.feature_filename(config)}", *config.get("feature_sources", ()),
            "-o", "/tmp/codeforge-test",
        ])
        return config.get("feature_command", f"{compile_command} || exit 70\n/tmp/codeforge-test")

    def verify_discovery(self, output, returncode):
        return returncode == 0 and bool(re.search(r"Total Tests:\s+[1-9]\d*", clean_output(output)))

    def parse_test_output(self, output):
        match = re.search(r"(\d+) tests failed out of (\d+)", clean_output(output))
        if not match:
            return super().parse_test_output(output)
        failed, total = map(int, match.groups())
        skipped = len(re.findall(r"(?m)^\s*\d+/\d+ Test\s+#\d+:.*\*\*\*Skipped", output))
        return TestSummary(total - failed - skipped, failed, skipped)


class GenericAdapter(BaseAdapter):
    language = "generic"
    filename = "test_feature.sh"
    image = "ubuntu:24.04"
    test_authoring = "Use the repository's configured runner and feature test format."

    def feature_command(self, config):
        return config.get("feature_command", f"bash {quote('/tests/' + self.feature_filename(config))}")

    def discovery_command(self, config):
        return config["discovery_command"] if "discovery_command" in config else self.native_test_command(config)

    def feature_discovery_command(self, config):
        if "feature_discovery_command" in config or "feature_command" in config:
            return super().feature_discovery_command(config)
        target = quote("/tests/" + self.feature_filename(config))
        return f"test -s {target} && bash -n {target}"

    def verify_discovery(self, output, returncode):
        # Generic discovery is a configured check with an authoritative exit status.
        return returncode == 0

    def parse_test_output(self, output):
        # Generic runners can emit a TAP plan and top-level test points.
        output = clean_output(output)
        plan = re.search(r"(?m)^1\.\.(\d+)(?:\s+#.*)?[ \t]*$", output)
        points = re.findall(r"(?m)^(ok|not ok)\b([^\n]*)$", output)
        if not plan or len(points) != int(plan[1]):
            return super().parse_test_output(output)
        passed = failed = skipped = 0
        for status, detail in points:
            if re.search(r"#\s*(?:SKIP|TODO)\b", detail, re.IGNORECASE):
                skipped += 1
            elif status == "ok":
                passed += 1
            else:
                failed += 1
        return TestSummary(passed, failed, skipped)
