"""Atomic JSON checkpoints so a pipeline run can resume."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from codeforge.analyzer.repository import ROOT


def checkpoint_path(repository: str, name: str = "pipeline") -> Path:
    directory = ROOT / "reports" / repository
    directory.mkdir(parents=True, exist_ok=True)
    return directory / f"{name}.checkpoint.json"


def load_checkpoint(repository: str, name: str = "pipeline") -> dict | None:
    path = checkpoint_path(repository, name)
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def save_checkpoint(repository: str, payload: dict, name: str = "pipeline") -> Path:
    path = checkpoint_path(repository, name)
    encoded = json.dumps(payload, indent=2) + "\n"
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False, encoding="utf-8") as handle:
        handle.write(encoded)
        tmp = Path(handle.name)
    tmp.replace(path)
    return path
