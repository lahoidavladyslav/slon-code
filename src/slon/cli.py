"""slon — a small coding agent for the terminal.

slon "fix test_discount"            run a session in the current directory
slon undo [--session ID]            roll back the last (or given) session
slon trace [ID] [--html]            list sessions / show or render a trace
slon bench verify|run|report ...    SlonBench
slon sandbox build                  build the Docker sandbox image
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from slon.agent.loop import AgentConfig, Hooks
from slon.agent.prompt import DEFAULT_PROMPT, available_versions
from slon.llm.factory import make_client
from slon.safety.approval import MODES, ConsoleApprover
from slon.safety.checkpoint import load_sessions, undo
from slon.session import SessionOptions, run_session
from slon.tools.sandbox import SandboxError, ensure_image
from slon.trace.writer import load_trace

console = Console(highlight=False)
SUBCOMMANDS = {"undo", "trace", "bench", "sandbox", "prompts"}


def _fmt_args(args: dict[str, Any]) -> str:
    parts = []
    for k, v in args.items():
        s = v if isinstance(v, str) else json.dumps(v)
        s = s.replace("\n", "⏎")
        parts.append(f"{k}={s[:60] + '…' if len(s) > 60 else s}")
    return ", ".join(parts)


def cmd_run(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="slon", description="Run the slon coding agent on a task.")
    p.add_argument("task", nargs="+", help="what to do, e.g. 'fix test_discount'")
    p.add_argument("-C", "--dir", type=Path, default=Path.cwd(), help="project directory (the jail root)")
    p.add_argument("-m", "--model", default="qwen2.5")
    p.add_argument("--provider", default="ollama", choices=["ollama", "openai"])
    p.add_argument("--mode", default="ask", choices=MODES)
    p.add_argument("--sandbox", default="auto", choices=["auto", "docker", "local"])
    p.add_argument("--allow-local-auto", action="store_true", help="allow --mode auto with the allowlist sandbox")
    p.add_argument("--prompt", default=DEFAULT_PROMPT, choices=available_versions())
    p.add_argument("--max-steps", type=int, default=30)
    p.add_argument("--max-seconds", type=float, default=900)
    p.add_argument("--context-window", type=int, default=None)
    p.add_argument("--context-budget", type=int, default=None, help="compress history above this many tokens")
    p.add_argument("--seed", type=int, default=None)
    p.add_argument("--record", type=Path, help="record model traffic to a JSONL cassette")
    p.add_argument("--replay", type=Path, help="replay a cassette instead of calling a model")
    p.add_argument("--no-checkpoint", action="store_true")
    p.add_argument("-q", "--quiet", action="store_true")
    a = p.parse_args(argv)
    task = " ".join(a.task)
    llm = make_client(
        a.model, provider=a.provider, record=a.record, replay=a.replay, context_window=a.context_window, seed=a.seed
    )
    cfg = AgentConfig(
        max_steps=a.max_steps,
        max_seconds=a.max_seconds,
        mode=a.mode,
        prompt_version=a.prompt,
        context_budget=a.context_budget,
    )
    hooks = Hooks()
    if not a.quiet:
        hooks.on_text = lambda s: console.print(s, end="", style="dim", markup=False)
        hooks.on_tool = lambda name, args: console.print(f"\n[cyan]→ {name}[/]({_fmt_args(args)})", markup=True)

        def on_result(name: str, result: str, ok: bool) -> None:
            lines = result.splitlines()
            head = "\n".join(lines[:6]) + (f"\n  … ({len(lines) - 6} more lines)" if len(lines) > 6 else "")
            console.print(head, style="green" if ok else "red", markup=False)

        hooks.on_result = on_result
    approver = ConsoleApprover(console) if a.mode == "ask" else None
    console.print(f"[bold]slon[/] · model={llm.model} · mode={a.mode} · prompt={a.prompt} · dir={a.dir}")
    try:
        result, trace_path = run_session(
            a.dir,
            task,
            llm,
            cfg,
            SessionOptions(sandbox=a.sandbox, allow_local_auto=a.allow_local_auto, checkpoint=not a.no_checkpoint),
            approver=approver,
            hooks=hooks,
        )
    except SandboxError as e:
        console.print(f"[red]{e}[/]")
        return 2
    table = Table.grid(padding=(0, 2))
    table.add_row("status", f"[bold]{result.status}[/]")
    table.add_row("steps", str(result.steps))
    table.add_row("tokens", f"{result.usage.prompt_tokens} in / {result.usage.completion_tokens} out")
    table.add_row("time", f"{result.duration:.1f}s")
    table.add_row("edits", ", ".join(sorted({e.path for e in result.edits})) or "-")
    table.add_row("session", result.session_id)
    table.add_row("trace", str(trace_path))
    console.print()
    if result.final_message:
        console.print(Panel(result.final_message, title="slon"))
    console.print(table)
    if result.edits:
        console.print(f"[dim]undo everything: slon undo -C {a.dir} --session {result.session_id}[/]")
    return 0 if result.status == "done" else 1


def cmd_undo(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="slon undo", description="Roll back all changes of a session.")
    p.add_argument("-C", "--dir", type=Path, default=Path.cwd())
    p.add_argument("--session", default=None)
    a = p.parse_args(argv)
    try:
        info = undo(a.dir, a.session)
    except RuntimeError as e:
        console.print(f"[red]{e}[/]")
        return 1
    console.print(f"restored the working tree to the state before session {info.session} ({info.kind} checkpoint)")
    return 0


def cmd_trace(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="slon trace", description="List sessions or show one trace.")
    p.add_argument("session", nargs="?")
    p.add_argument("-C", "--dir", type=Path, default=Path.cwd())
    p.add_argument("--html", action="store_true", help="render a standalone HTML timeline")
    p.add_argument("-o", "--out", type=Path, default=None)
    a = p.parse_args(argv)
    traces = a.dir / ".slon" / "traces"
    if not a.session:
        t = Table("session", "task", "undone")
        for s in load_sessions(a.dir):
            t.add_row(s.session, s.task[:60], "yes" if s.undone else "")
        console.print(t)
        return 0
    path = Path(a.session) if a.session.endswith(".jsonl") else traces / f"{a.session}.jsonl"
    if not path.exists():
        console.print(f"[red]no trace {path}[/]")
        return 1
    events = load_trace(path)
    if a.html:
        from slon.trace.html import render_html

        out = a.out or path.with_suffix(".html")
        out.write_text(render_html(events), encoding="utf-8")
        console.print(f"wrote {out}")
        return 0
    for ev in events:
        k = ev["kind"]
        if k == "llm":
            if ev.get("content"):
                console.print(f"[dim]#{ev['step']} model:[/] {ev['content'][:300]}", markup=True)
        elif k == "tool":
            mark = "[green]ok[/]" if ev["ok"] else "[red]error[/]"
            console.print(f"[cyan]#{ev['step']} {ev['name']}[/]({_fmt_args(ev['arguments'])}) {mark}")
        elif k in {"session_start", "session_end", "compression", "approval", "llm_error"}:
            brief = {kk: vv for kk, vv in ev.items() if kk not in {"repo_map", "session", "ts", "kind", "config"}}
            console.print(f"[bold]{k}[/] {json.dumps(brief, ensure_ascii=False)[:400]}")
    return 0


def cmd_sandbox(argv: list[str]) -> int:
    if argv[:1] != ["build"]:
        console.print("usage: slon sandbox build")
        return 2
    ensure_image()
    console.print("sandbox image ready")
    return 0


def cmd_prompts(argv: list[str]) -> int:
    console.print("\n".join(available_versions()))
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in {"-h", "--help"}:
        console.print(__doc__)
        return 0
    if argv[0] in SUBCOMMANDS:
        if argv[0] == "bench":
            from slon.bench.cli import cmd_bench

            return cmd_bench(argv[1:])
        handler = {"undo": cmd_undo, "trace": cmd_trace, "sandbox": cmd_sandbox, "prompts": cmd_prompts}[argv[0]]
        return handler(argv[1:])
    return cmd_run(argv)


if __name__ == "__main__":
    sys.exit(main())
