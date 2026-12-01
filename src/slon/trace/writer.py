"""JSONL session trace: one event per line, written as the session runs."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

MAX_FIELD = 4000


def _clip(value: Any) -> Any:
    if isinstance(value, str) and len(value) > MAX_FIELD:
        return value[:MAX_FIELD] + f"…[{len(value) - MAX_FIELD} chars clipped]"
    if isinstance(value, dict):
        return {k: _clip(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_clip(v) for v in value]
    return value


class TraceWriter:
    def __init__(self, path: Path | None, session_id: str) -> None:
        self.path = path
        self.session_id = session_id
        self.events: list[dict[str, Any]] = []
        self.t0 = time.monotonic()
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("")

    def event(self, kind: str, **data: Any) -> None:
        ev = {
            "session": self.session_id,
            "kind": kind,
            "t": round(time.monotonic() - self.t0, 3),
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            **_clip(data),
        }
        self.events.append(ev)
        if self.path:
            with self.path.open("a") as f:
                f.write(json.dumps(ev, ensure_ascii=False) + "\n")


def load_trace(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
