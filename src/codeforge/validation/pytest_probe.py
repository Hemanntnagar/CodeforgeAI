"""Pytest entry point copied into the isolated validation image."""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


REPORT_PREFIX = "CODEFORGE_PYTEST_REPORT "


class Probe:
    def __init__(self):
        self.selected = []
        self.deselected = 0
        self.outcomes = {}
        self.errors = []

    def pytest_collection_finish(self, session):
        self.selected = [item.nodeid for item in session.items]

    def pytest_deselected(self, items):
        self.deselected += len(items)

    def pytest_collectreport(self, report):
        if report.failed:
            self.errors.append(report.nodeid)

    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_makereport(self, call):
        report = (yield).get_result()
        if report.failed and report.when != "call":
            self.errors.append(f"{report.nodeid} ({report.when})")
        if report.when == "call" or (report.when == "setup" and report.skipped):
            result = report.outcome
            if hasattr(report, "wasxfail"):
                result = "xfailed" if report.skipped else "xpassed"
            outcome = {"result": result}
            if report.failed and call.excinfo:
                outcome.update(exception=call.excinfo.type.__name__,
                               message=str(call.excinfo.value))
            self.outcomes[report.nodeid] = outcome


def main():
    mode = sys.argv[1]
    stage = json.load(sys.stdin)
    os.chdir("/tmp")
    subprocess.run(["cp", "-R", "/app", "/tmp/work"], check=True)
    os.chdir("/tmp/work")
    sys.path.insert(0, "/tmp/work/src")
    if stage["patch"]:
        subprocess.run(
            ["patch", "--batch", "--forward", "-p1"],
            input=stage["patch"], text=True, check=True,
        )
    if stage["mutation"]:
        path = Path("src/click/core.py")
        original = path.read_text()
        old, new = stage["mutation"]
        if original.count(old) != 1:
            raise ValueError("Mutation must match exactly one source fragment")
        modified = original.replace(old, new, 1)
        compile(modified, str(path), "exec")
        path.write_text(modified)
    probe = Probe()
    target = "/checks/test_feature.py" if mode == "feature" else "tests"
    code = pytest.main(["-q", "-p", "no:cacheprovider", "--tb=short", target],
                       plugins=[probe])
    print(REPORT_PREFIX + json.dumps(vars(probe), sort_keys=True), flush=True)
    return int(code)


if __name__ == "__main__":
    raise SystemExit(main())
