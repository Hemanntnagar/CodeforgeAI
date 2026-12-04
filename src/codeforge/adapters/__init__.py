"""Language-specific build plans and verifier conventions."""

from dataclasses import dataclass


@dataclass(frozen=True)
class LanguageSpec:
    filename: str
    feature_command: str
    regression_command: str


class Adapter:
    def __init__(self, language, filename, packages):
        self.language, self.filename, self.packages = language, filename, packages

    def spec(self, config):
        build = config.get("build_command")
        regression = " && ".join(filter(None, (build, config["test_command"])))
        command = {
            "python": "python -m pytest -q -p no:cacheprovider /tests/test_feature.py",
            "typescript": "cp /tests/codeforge.feature.test.ts packages/zod/src/codeforge.feature.test.ts"
                          " || exit 70; nub exec --node vitest run packages/zod/src/codeforge.feature.test.ts",
            "cpp": "c++ -std=c++17 -Iinclude /tests/test_feature.cpp "
                   "src/lib_json/json_reader.cpp src/lib_json/json_value.cpp "
                   "src/lib_json/json_writer.cpp -o /tmp/codeforge-test || exit 70; /tmp/codeforge-test",
        }[self.language]
        return LanguageSpec(self.filename, command, regression)

    def dockerfile(self, *, base_image, extra_packages, config=None):
        config = config or {}
        packages = " ".join(["patch", "bash", *self.packages, *extra_packages])
        lines = [
            f"FROM {base_image}",
            f"RUN apt-get update && apt-get install -y --no-install-recommends {packages}"
            " && rm -rf /var/lib/apt/lists/*",
            "WORKDIR /app",
            "COPY repo.tar /tmp/repo.tar",
            "RUN tar -xf /tmp/repo.tar -C /app && rm /tmp/repo.tar",
        ]
        install = config.get("install_command")
        if self.language == "python":
            install = "python -m pip install --no-cache-dir -e . pytest==9.2.0"
        if install:
            lines.append("RUN " + install)
        return "\n".join(lines) + "\n"

    def test_sh(self, spec):
        return f"""#!/bin/bash
set -uo pipefail
mkdir -p /logs/verifier || exit 70
cd /app || exit 70
{spec.feature_command}
status=$?
case "$status" in
  0) printf '1\\n' > /logs/verifier/reward.txt;;
  1) printf '0\\n' > /logs/verifier/reward.txt;;
  *) exit "$status";;
esac
"""

    def solve_sh(self):
        return """#!/bin/bash
set -euo pipefail
cd /app
patch -p1 --batch --forward < /solution/feature.patch
"""

    def mutate_source(self, source):
        # Compatibility helper for verifier tests. Factory mutation gates use a source patch.
        return source.replace("assert ", "assert not ", 1)


def get_adapter(language):
    return {
        "python": Adapter("python", "test_feature.py", ["less"]),
        "typescript": Adapter("typescript", "codeforge.feature.test.ts", []),
        "cpp": Adapter("cpp", "test_feature.cpp", ["build-essential", "cmake"]),
    }[language]
