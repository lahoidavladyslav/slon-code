"""Context compression that never forgets edits.

When the estimated prompt size crosses `threshold * context_window`:
  * old tool results become one-line stubs: "[compressed] read_file(pkg/a.py) → 40 lines";
  * old assistant tool-call arguments are shortened (big old_string/new_string/content);
  * a "Progress notes" message, rebuilt from the edits ledger (the ground truth kept by the tools),
    is pinned right after the task. It lists every edit already applied, so the model never redoes
    or reverts its own work after compression.
The system prompt, the task and the most recent turns are kept verbatim.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from slon.llm.types import Message, ToolCall, messages_tokens
from slon.tools.base import EditRecord

LEDGER_TAG = "ledger"
STUB_PREFIX = "[compressed]"


def ledger_text(edits: list[EditRecord], read_files: list[str]) -> str:
    lines = ["Progress notes (context was compressed; these facts are authoritative):"]
    if edits:
        lines.append("Edits ALREADY APPLIED to the files (do not redo or revert them unless they were wrong):")
        lines.extend(f"- {e.path}: {e.action} — {e.summary}" for e in edits)
    else:
        lines.append("No files have been modified yet.")
    if read_files:
        lines.append("Files already read: " + ", ".join(sorted(read_files)[:40]))
    return "\n".join(lines)


def _short_args(tc: ToolCall, limit: int = 160) -> ToolCall:
    args = {}
    for k, v in tc.arguments.items():
        s = v if isinstance(v, str) else json.dumps(v)
        args[k] = s if len(s) <= limit else s[:limit] + f"…[{len(s) - limit} chars]"
    return tc.model_copy(update={"arguments": args})


def _stub(m: Message, call: ToolCall | None) -> Message:
    if m.content.startswith(STUB_PREFIX):
        return m
    first = next((ln for ln in m.content.splitlines() if ln.strip()), "")[:160]
    n = len(m.content.splitlines())
    target = ""
    if call:
        target = str(call.arguments.get("path") or call.arguments.get("command") or call.arguments.get("pattern") or "")
    return m.model_copy(update={"content": f"{STUB_PREFIX} {m.name}({target[:80]}) → {n} lines; first: {first}"})


@dataclass
class ContextManager:
    context_window: int
    threshold: float = 0.7
    keep_recent: int = 6  # messages at the tail kept verbatim
    compressions: int = 0

    @property
    def budget(self) -> int:
        return int(self.context_window * self.threshold)

    def needs_compression(self, messages: list[Message], last_prompt_tokens: int = 0) -> bool:
        return max(messages_tokens(messages), last_prompt_tokens) > self.budget

    def compress(
        self, messages: list[Message], edits: list[EditRecord], read_files: list[str], keep_recent: int | None = None
    ) -> list[Message]:
        keep = self.keep_recent if keep_recent is None else keep_recent
        head = [m for m in messages[:2]]  # system + task
        body = [m for m in messages[2:] if m.tag != LEDGER_TAG]
        cut = max(0, len(body) - keep)
        # never split an assistant tool_call from its tool results: move the cut back to an assistant msg
        while 0 < cut < len(body) and body[cut].role == "tool":
            cut -= 1
        old, recent = body[:cut], body[cut:]
        calls: dict[str, ToolCall] = {}
        squeezed: list[Message] = []
        for m in old:
            if m.role == "assistant":
                for tc in m.tool_calls:
                    calls[tc.id] = tc
                content = m.content if len(m.content) <= 300 else m.content[:300] + "…"
                squeezed.append(
                    m.model_copy(update={"content": content, "tool_calls": [_short_args(tc) for tc in m.tool_calls]})
                )
            elif m.role == "tool":
                squeezed.append(_stub(m, calls.get(m.tool_call_id or "")))
            else:
                squeezed.append(m)
        ledger = Message(role="user", content=ledger_text(edits, read_files), tag=LEDGER_TAG)
        self.compressions += 1
        return [*head, ledger, *squeezed, *recent]

    def fit(
        self, messages: list[Message], edits: list[EditRecord], read_files: list[str], last_prompt_tokens: int = 0
    ) -> tuple[list[Message], bool]:
        if not self.needs_compression(messages, last_prompt_tokens):
            return messages, False
        out = self.compress(messages, edits, read_files)
        if messages_tokens(out) > self.budget:
            out = self.compress(out, edits, read_files, keep_recent=2)
        return out, True
