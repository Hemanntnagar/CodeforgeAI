"""Build the public dashboard from fingerprint-verified task records."""

import argparse
import json
from pathlib import Path
from shutil import copyfile

from codeforge.pipeline import collect_status
from codeforge.settings import ROOT


def build(destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    if any(destination.iterdir()):
        raise ValueError(f"Dashboard output directory must be empty: {destination}")

    dashboard = ROOT / "dashboard"
    page = (dashboard / "index.html").read_text(encoding="utf-8")
    (destination / "index.html").write_text(
        page.replace("<body>", '<body data-mode="published">', 1), encoding="utf-8",
    )
    for filename in ("app.js", "styles.css"):
        copyfile(dashboard / filename, destination / filename)

    status = collect_status()
    status["tasks"] = [task for task in status["tasks"] if task["status"] == "validated"]
    status["task_count"] = status["validated_count"]
    for counts in status["repositories"].values():
        counts["total"] = counts["validated"]
    for task in status["tasks"]:
        relative = Path(task["repository"]) / task["slug"] / "instruction.md"
        public_path = destination / "instructions" / relative
        public_path.parent.mkdir(parents=True, exist_ok=True)
        copyfile(ROOT / "tasks" / relative, public_path)
    # Gate expectations and observations can contain raw tool output.
    for task in status["tasks"]:
        for gate in task["validation"]["gates"]:
            gate.pop("expected", None)
            gate.pop("observed", None)
    (destination / "status.json").write_text(json.dumps(status, indent=2) + "\n", encoding="utf-8")
    copyfile(dashboard / "vercel.json", destination / "vercel.json")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    try:
        build(args.destination)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
