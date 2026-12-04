"""Append-only pipeline events for the dashboard and CLI."""

from __future__ import annotations

import json
import time
from collections import deque
from pathlib import Path
from threading import Lock

from codeforge.analyzer.repository import ROOT

_LOCK = Lock()
_LIVE: deque[dict] = deque(maxlen=500)


def events_path() -> Path:
    path = ROOT / "logs" / "pipeline-events.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def emit(stage: str, message: str, **fields) -> dict:
    event = {
        "ts": time.time(),
        "stage": stage,
        "message": message,
        **fields,
    }
    line = json.dumps(event, default=str)
    with _LOCK:
        _LIVE.append(event)
        with events_path().open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    return event


def recent(limit: int = 200) -> list[dict]:
    with _LOCK:
        items = list(_LIVE)
    if items:
        return items[-limit:]
    path = events_path()
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()[-limit:]
    return [json.loads(line) for line in lines if line.strip()]
