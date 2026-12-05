"""Shared build, test, and packaging contract for repository adapters."""

import re
from dataclasses import dataclass
from shlex import join, quote


def clean_output(output: str) -> str:
    return re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", output)


@dataclass(frozen=True)
class TestSummary:
    passed: int | None
    failed: int | None
    skipped: int = 0


@dataclass(frozen=True)
class ExecutionTimeouts:
    validation: int
    build: int
    verifier: int
    agent: int


@dataclass(frozen=True)
class LanguageSpec:
    filename: str
    feature_command: str
    regression_command: str
    discovery_command: str = ""
    feature_discovery_command: str = ""


class BaseAdapter:
    """Define runner defaults and allow repository-level overrides in YAML."""

    language: str
    filename: str
    image: str
    packages: tuple[str, ...] = ()
    markers: frozenset[str] = frozenset()
    extensions: frozenset[str] = frozenset()
    test_authoring: str
    baseline_rule: str = ""

    def detection_score(self, files) -> tuple[int, int]:
        """Prefer root build manifests, using source extensions as secondary evidence."""
        return (len(self.markers.intersection(files)),
                len(self.extensions.intersection(path.rpartition(".")[2] for path in files)))

    def dependency_command(self, config) -> str | None:
        return config.get("install_command")

    def build_command(self, config) -> str | None:
        return config.get("build_command")

    def native_test_command(self, config) -> str | None:
        return config.get("test_command")

    def feature_filename(self, config) -> str:
        filename = config.get("feature_filename", self.filename)
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", filename):
            raise ValueError(f"Invalid feature test filename: {filename}")
        return filename

    def feature_command(self, config) -> str:
        return config["feature_command"]

    def discovery_command(self, config) -> str:
        return config["discovery_command"]

    def feature_discovery_command(self, config) -> str:
        return config.get("feature_discovery_command", "")

    def verify_discovery(self, output: str, returncode: int) -> bool:
        """Check output from the adapter's discovery command."""
        return returncode == 0 and bool(clean_output(output).strip())

    def parse_test_output(self, output: str) -> TestSummary:
        """Unknown counts remain unknown when a runner provides no summary."""
        return TestSummary(None, None)

    def regression_command(self, config) -> str:
        native_test = self.native_test_command(config)
        if not native_test:
            raise ValueError(f"Configure test_command for the {self.language} adapter")
        notice = config.get("regression_notice")
        report = "printf '%s\\n' " + quote(notice) + " >&2" if notice else None
        return " && ".join(filter(None, (report, self.build_command(config),
                                         native_test)))

    def spec(self, config) -> LanguageSpec:
        return LanguageSpec(
            self.feature_filename(config), self.feature_command(config),
            self.regression_command(config), self.discovery_command(config),
            self.feature_discovery_command(config),
        )

    def execution_timeouts(self, config, settings) -> ExecutionTimeouts:
        overrides = config.get("timeouts", {})
        defaults = {
            "validation": settings.validation.timeout_sec,
            "build": settings.harbor.build_timeout_sec,
            "verifier": settings.harbor.verifier_timeout_sec,
            "agent": settings.harbor.agent_timeout_sec,
        }
        values = {key: overrides.get(key, default) for key, default in defaults.items()}
        for key, value in values.items():
            if type(value) is not int or value <= 0:
                raise ValueError(f"Adapter timeout {key} must be a positive integer")
        return ExecutionTimeouts(**values)

    def docker_image(self, config) -> str:
        return config.get("docker_image", self.image)

    def dockerfile(self, *, base_image=None, extra_packages=(), config=None) -> str:
        config = config or {}
        image = base_image or self.docker_image(config)
        packages = dict.fromkeys(("patch", "bash", *self.packages,
                                  *config.get("linux_packages", ()), *extra_packages))
        versions = config.get("linux_package_versions", {})
        package_args = join([f"{name}={versions[name]}" if name in versions else name
                             for name in packages])
        lines = [
            f"FROM {image}",
            f"RUN apt-get update && apt-get install -y --no-install-recommends {package_args}"
            " && rm -rf /var/lib/apt/lists/*",
            "WORKDIR /app",
            "COPY repo.tar /tmp/repo.tar",
            "RUN tar -xf /tmp/repo.tar -C /app && rm /tmp/repo.tar",
        ]
        install = self.dependency_command(config)
        if install:
            lines.append("RUN " + install)
        return "\n".join(lines) + "\n"

    def test_sh(self, spec: LanguageSpec) -> str:
        discovery = ""
        if spec.feature_discovery_command:
            discovery = f"(\n{spec.feature_discovery_command}\n) || exit 70\n"
        return f"""#!/bin/bash
set -uo pipefail
mkdir -p /logs/verifier || exit 70
rm -f /logs/verifier/reward.txt /logs/verifier/reward.json || exit 70
cd /app || exit 70
{discovery}(
{spec.feature_command}
)
status=$?
case "$status" in
  0) printf '1\\n' > /logs/verifier/reward.txt;;
  1) printf '0\\n' > /logs/verifier/reward.txt;;
  *) exit "$status";;
esac
"""

    def solve_sh(self) -> str:
        return """#!/bin/bash
set -euo pipefail
cd /app
patch -p1 --batch --forward < /solution/feature.patch
"""

    def mutate_source(self, source: str) -> str:
        # Compatibility helper. Factory mutation gates use a source patch.
        return source.replace("assert ", "assert not ", 1)
