"""Record / replay of model traffic as JSONL — the base of every deterministic agent test.

Each line: {"request": {...canonical request...}, "response": {...LLMResponse...}}.
Replay serves responses in order and fails loudly with a unified diff when the agent sends
a different request than the one recorded.
"""

from __future__ import annotations

import difflib
import json
from pathlib import Path
from typing import Any

from slon.llm.types import LLMClient, LLMResponse, Message, TextCallback, ToolSpec


class CassetteMismatch(AssertionError):
    pass


class CassetteExhausted(AssertionError):
    pass


def canonical_request(model: str, messages: list[Message], tools: list[ToolSpec]) -> dict[str, Any]:
    return {
        "model": model,
        "messages": [m.model_dump(exclude_defaults=True, exclude={"tag"}) for m in messages],
        "tools": sorted(t.name for t in tools),
    }


def _pretty(obj: Any) -> list[str]:
    return json.dumps(obj, indent=2, ensure_ascii=False, sort_keys=True).splitlines()


class RecordingLLM:
    """Wraps a real client and appends every exchange to a JSONL cassette."""

    def __init__(self, inner: LLMClient, path: Path) -> None:
        self.inner = inner
        self.model = inner.model
        self.context_window = inner.context_window
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("")

    def chat(
        self,
        messages: list[Message],
        tools: list[ToolSpec],
        *,
        on_text: TextCallback | None = None,
    ) -> LLMResponse:
        resp = self.inner.chat(messages, tools, on_text=on_text)
        line = {
            "request": canonical_request(self.model, messages, tools),
            "response": resp.model_dump(),
        }
        with self.path.open("a") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
        return resp


class ReplayLLM:
    """Serves recorded responses without any network access."""

    def __init__(
        self,
        path: Path,
        *,
        model: str | None = None,
        context_window: int = 16384,
        strict: bool = True,
    ) -> None:
        self.path = path
        self.entries = [json.loads(x) for x in path.read_text().splitlines() if x.strip()]
        self.model = model or (self.entries[0]["request"]["model"] if self.entries else "replay")
        self.context_window = context_window
        self.strict = strict
        self.index = 0

    def chat(
        self,
        messages: list[Message],
        tools: list[ToolSpec],
        *,
        on_text: TextCallback | None = None,
    ) -> LLMResponse:
        if self.index >= len(self.entries):
            raise CassetteExhausted(
                f"{self.path.name}: agent made request #{self.index + 1}, cassette has only {len(self.entries)}"
            )
        entry = self.entries[self.index]
        self.index += 1
        if self.strict:
            got = canonical_request(self.model, messages, tools)
            want = entry["request"]
            if got != want:
                diff = "\n".join(
                    difflib.unified_diff(_pretty(want), _pretty(got), "recorded", "actual", lineterm="", n=2)
                )
                raise CassetteMismatch(
                    f"{self.path.name}: request #{self.index} differs from the recording "
                    f"(re-record with `slon ... --record {self.path}` if this change is intended):\n"
                    f"{diff}"
                )
        resp = LLMResponse.model_validate(entry["response"])
        if on_text and resp.content:
            on_text(resp.content)
        return resp
