"""Render a JSONL session trace as ONE standalone HTML file (inline CSS/JS, no frameworks).

Every value coming from the trace is passed through `html.escape` — traces contain model output and
file contents, so a `<script>` in a tool result must render as text, never execute.
"""

from __future__ import annotations

import json
from html import escape
from typing import Any

CSS = """
:root{--bg:#fbfaf7;--fg:#1d1d1f;--muted:#6b6b70;--card:#fff;--line:#e3e1db;--accent:#2f6fde;
--err:#c62828;--errbg:#fdecea;--ok:#2e7d32;--warn:#b26a00;--warnbg:#fff4e0;--code:#f3f2ee}
@media (prefers-color-scheme: dark){:root{--bg:#141416;--fg:#e8e8ea;--muted:#9a9aa1;--card:#1d1d20;
--line:#333338;--accent:#7aa7ff;--err:#ff7b72;--errbg:#3a1d1d;--ok:#7ee787;--warn:#f0b860;--warnbg:#3a2d14;
--code:#26262a}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);
font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}
main{max-width:980px;margin:0 auto;padding:24px 16px 64px}
h1{font-size:20px;margin:0 0 4px}.task{white-space:pre-wrap;margin:0 0 12px}
.meta{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:8px;margin:12px 0}
.meta div{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:6px 10px}
.meta b{display:block;font-size:11px;color:var(--muted);font-weight:600;text-transform:uppercase}
.filters{margin:16px 0;display:flex;gap:8px}.filters button{border:1px solid var(--line);
background:var(--card);color:var(--fg);border-radius:6px;padding:4px 12px;cursor:pointer}
.filters button.active{border-color:var(--accent);color:var(--accent)}
.timeline{border-left:2px solid var(--line);margin-left:8px;padding-left:16px}
.step{margin:0 0 18px}.step>h2{font-size:13px;color:var(--muted);margin:0 0 6px}
.ev{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:8px 12px;margin:6px 0}
.ev.error{border-color:var(--err);background:var(--errbg)}.ev.note{background:var(--warnbg)}
.thought{white-space:pre-wrap}.label{font-weight:600}
pre{background:var(--code);border-radius:6px;padding:8px;overflow-x:auto;white-space:pre-wrap;
word-break:break-word;margin:6px 0 0;font:12px/1.45 ui-monospace,SFMono-Regular,Menlo,monospace}
.badge{display:inline-block;font-size:11px;font-weight:600;border-radius:10px;padding:0 8px;margin-left:6px}
.badge.error{background:var(--err);color:#fff}.badge.loop{background:var(--warn);color:#fff}
.badge.ok{color:var(--ok);border:1px solid var(--ok)}.muted{color:var(--muted);font-size:12px}
summary{cursor:pointer}.hidden{display:none}
"""

JS = """
document.querySelectorAll('.filters button').forEach(function(b){b.addEventListener('click',function(){
document.querySelectorAll('.filters button').forEach(function(x){x.classList.remove('active')});
b.classList.add('active');var only=b.dataset.filter==='errors';
document.querySelectorAll('.step').forEach(function(s){
s.classList.toggle('hidden',only&&!s.querySelector('.ev.error,.badge.loop'))});});});
"""


def _e(value: Any) -> str:
    return escape("" if value is None else str(value), quote=True)


def _pretty(obj: Any) -> str:
    try:
        return json.dumps(obj, indent=2, ensure_ascii=False, sort_keys=True)
    except (TypeError, ValueError):
        return str(obj)


def _meta(label: str, value: Any) -> str:
    return f"<div><b>{_e(label)}</b>{_e(value)}</div>"


def _header(start: dict[str, Any], end: dict[str, Any] | None) -> str:
    usage = (end or {}).get("usage") or {}
    edits = (end or {}).get("edits") or []
    edit_paths = sorted({str(e.get("path", "")) for e in edits if isinstance(e, dict)})
    status = (end or {}).get("status", "incomplete (no session_end)")
    parts = [
        f"<h1>slon session {_e(start.get('session', ''))}</h1>",
        f"<p class='task'>{_e(start.get('task', ''))}</p>",
        "<div class='meta'>",
        _meta("status", status),
        _meta("model", start.get("model", "?")),
        _meta("prompt", start.get("prompt_version", "?")),
        _meta("mode", start.get("mode", "?")),
        _meta("sandbox", start.get("sandbox", "?")),
        _meta("steps", (end or {}).get("steps", "?")),
        _meta("tokens in / out", f"{usage.get('prompt_tokens', '?')} / {usage.get('completion_tokens', '?')}"),
        _meta("duration", f"{(end or {}).get('duration', '?')}s"),
        _meta("tool calls", f"{(end or {}).get('tool_calls', '?')} ({(end or {}).get('tool_errors', '?')} errors)"),
        _meta("edits", ", ".join(edit_paths) or "-"),
        "</div>",
    ]
    if end and end.get("final"):
        parts.append(f"<div class='ev'><span class='label'>Final answer</span><pre>{_e(end['final'])}</pre></div>")
    if start.get("repo_map"):
        parts.append(f"<details><summary>Repository map</summary><pre>{_e(start['repo_map'])}</pre></details>")
    return "\n".join(parts)


def _render_event(ev: dict[str, Any], seen_calls: set[str]) -> str:
    kind = ev.get("kind")
    if kind == "llm":
        out = []
        if ev.get("content"):
            out.append(
                f"<div class='ev'><span class='label'>Model</span><div class='thought'>{_e(ev['content'])}</div></div>"
            )
        usage = ev.get("usage") or {}
        rec = " · tool calls recovered from text" if ev.get("recovered_from_text") else ""
        out.append(
            f"<div class='muted'>{_e(usage.get('prompt_tokens', 0))} in / {_e(usage.get('completion_tokens', 0))} out"
            f" · {_e(ev.get('duration', ''))}s · {_e(ev.get('prompt_messages', ''))} messages{_e(rec)}</div>"
        )
        return "\n".join(out)
    if kind == "tool":
        ok = bool(ev.get("ok"))
        key = _pretty([ev.get("name"), ev.get("arguments")])
        badges = "<span class='badge ok'>ok</span>" if ok else "<span class='badge error'>error</span>"
        if key in seen_calls:
            badges += "<span class='badge loop' title='identical call already made earlier'>loop</span>"
        seen_calls.add(key)
        cls = "ev" if ok else "ev error"
        return (
            f"<div class='{cls}'><span class='label'>{_e(ev.get('name'))}</span>{badges}"
            f"<span class='muted'> {_e(ev.get('duration', ''))}s</span>"
            f"<pre>{_e(_pretty(ev.get('arguments', {})))}</pre>"
            f"<details{'' if ok else ' open'}><summary>result</summary>"
            f"<pre>{_e(ev.get('result', ''))}</pre></details></div>"
        )
    if kind == "compression":
        return (
            f"<div class='ev note'><span class='label'>Context compressed</span>"
            f"<span class='muted'> → {_e(ev.get('messages', ''))} messages</span>"
            f"<pre>{_e(ev.get('ledger', ''))}</pre></div>"
        )
    if kind == "approval":
        verdict = "approved" if ev.get("approved") else "rejected"
        cls = "ev note" if ev.get("approved") else "ev error"
        fb = f": {_e(ev.get('feedback'))}" if ev.get("feedback") else ""
        return f"<div class='{cls}'><span class='label'>User {verdict}</span> {_e(ev.get('tool'))}{fb}</div>"
    if kind == "llm_error":
        return f"<div class='ev error'><span class='label'>LLM error</span><pre>{_e(ev.get('error', ''))}</pre></div>"
    return f"<div class='ev'><span class='label'>{_e(kind)}</span><pre>{_e(_pretty(ev))}</pre></div>"


def render_html(events: list[dict[str, Any]]) -> str:
    start = next((e for e in events if e.get("kind") == "session_start"), {})
    end = next((e for e in reversed(events) if e.get("kind") == "session_end"), None)
    steps: dict[int, list[dict[str, Any]]] = {}
    for ev in events:
        if ev.get("kind") in {"session_start", "session_end"}:
            continue
        steps.setdefault(int(ev.get("step") or 0), []).append(ev)
    seen: set[str] = set()
    body = []
    for step in sorted(steps):
        inner = "\n".join(_render_event(ev, seen) for ev in steps[step])
        body.append(f"<section class='step'><h2>Step {step}</h2>{inner}</section>")
    if not body:
        body.append("<p class='muted'>No steps recorded.</p>")
    title = f"slon trace {start.get('session', '')}".strip()
    return (
        "<!doctype html>\n<html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{_e(title)}</title><style>{CSS}</style></head><body><main>"
        f"{_header(start, end)}"
        "<div class='filters'><button class='active' data-filter='all'>All steps</button>"
        "<button data-filter='errors'>Errors &amp; loops only</button></div>"
        f"<div class='timeline'>{''.join(body)}</div>"
        f"</main><script>{JS}</script></body></html>\n"
    )
