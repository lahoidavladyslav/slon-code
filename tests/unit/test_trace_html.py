from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from slon.cli import main
from slon.trace.html import render_html

XSS = "<script>alert(1)</script>"


def events() -> list[dict[str, Any]]:
    return [
        {
            "kind": "session_start",
            "session": "s1",
            "task": "fix test_discount",
            "model": "qwen2.5",
            "prompt_version": "v2",
            "mode": "auto",
            "sandbox": "docker",
            "repo_map": "pkg/price.py\n  def discount()",
        },
        {
            "kind": "llm",
            "step": 1,
            "content": "I will read " + XSS,
            "tool_calls": [],
            "usage": {"prompt_tokens": 100, "completion_tokens": 10},
            "duration": 1.2,
            "prompt_messages": 2,
        },
        {
            "kind": "tool",
            "step": 1,
            "name": "read_file",
            "arguments": {"path": "pkg/price.py"},
            "ok": True,
            "result": "1| " + XSS,
            "duration": 0.01,
        },
        {
            "kind": "tool",
            "step": 2,
            "name": "edit_file",
            "arguments": {"path": "a.py"},
            "ok": False,
            "result": "ERROR: old_string occurs 2 times",
            "duration": 0.01,
        },
        {
            "kind": "tool",
            "step": 3,
            "name": "read_file",
            "arguments": {"path": "pkg/price.py"},
            "ok": True,
            "result": "same",
            "duration": 0.01,
        },
        {"kind": "compression", "step": 4, "messages": 9, "ledger": "Edits ALREADY APPLIED: pkg/price.py"},
        {"kind": "approval", "step": 4, "tool": "run", "approved": False, "feedback": "no network"},
        {"kind": "llm_error", "step": 5, "error": "connection refused"},
        {
            "kind": "session_end",
            "status": "llm_error",
            "final": "",
            "steps": 5,
            "usage": {"prompt_tokens": 300, "completion_tokens": 30},
            "edits": [{"path": "pkg/price.py"}],
            "duration": 12.5,
            "tool_calls": 3,
            "tool_errors": 1,
        },
    ]


def test_renders_all_event_kinds() -> None:
    out = render_html(events())
    assert out.startswith("<!doctype html>")
    for needle in (
        "fix test_discount",
        "qwen2.5",
        "docker",
        "300 / 30",
        "12.5s",
        "Repository map",
        "Context compressed",
        "Edits ALREADY APPLIED",
        "User rejected",
        "no network",
        "LLM error",
        "connection refused",
        "Step 1",
        "Step 5",
        "pkg/price.py",
    ):
        assert needle in out, needle


def test_escapes_script_everywhere() -> None:
    out = render_html(events())
    assert XSS not in out
    assert out.count("&lt;script&gt;alert(1)&lt;/script&gt;") == 2
    assert out.count("<script>") == 1  # only our own inline filter script


def test_error_and_loop_badges() -> None:
    out = render_html(events())
    assert "class='badge error'>error<" in out
    assert out.count("class='badge loop'") == 1  # the repeated read_file in step 3
    assert "<details open><summary>result</summary><pre>ERROR: old_string" in out


def test_partial_and_empty_trace() -> None:
    partial = events()[:3]
    out = render_html(partial)
    assert "incomplete (no session_end)" in out and "Step 1" in out
    assert "No steps recorded" in render_html([])


def test_cli_trace_html(tmp_path: Path) -> None:
    traces = tmp_path / ".slon" / "traces"
    traces.mkdir(parents=True)
    (traces / "s1.jsonl").write_text("\n".join(json.dumps(e) for e in events()) + "\n")
    assert main(["trace", "s1", "-C", str(tmp_path), "--html"]) == 0
    html_file = traces / "s1.html"
    assert html_file.exists() and "fix test_discount" in html_file.read_text()
