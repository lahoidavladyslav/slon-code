"""`slon bench verify | run | report`."""

from __future__ import annotations

import argparse
import json
import subprocess
import time
from pathlib import Path
from collections.abc import Callable
from typing import Any

from rich.console import Console
from rich.table import Table

from slon.agent.loop import AgentConfig
from slon.agent.prompt import DEFAULT_PROMPT
from slon.bench.case import Case, CaseError, load_case, load_cases
from slon.bench.metrics import summarize
from slon.bench.runner import RunRecord, run_case
from slon.bench.verify import verify_case
from slon.llm.factory import make_client
from slon.llm.types import LLMClient
from slon.tools.sandbox import docker_available

console = Console(highlight=False)

FINAL_WARNING = """[bold red]
!!! You are about to run the held-out TEST split. !!!
Prompts and agent logic must be frozen. Run this once, at the very end, and put these numbers in
the README as they are. Re-running after changing anything = tuning on test.
Pass --i-know-this-is-final to proceed.[/]"""


def _cases(a: argparse.Namespace) -> list[Case]:
    if getattr(a, "case", None):
        return [load_case(Path(a.case))]
    only = [c.strip() for c in a.cases.split(",")] if getattr(a, "cases", None) else None
    return load_cases(Path(a.bench_dir) / a.split, only)


def _use_docker(choice: str) -> bool:
    if choice == "docker":
        return True
    if choice == "local":
        return False
    return docker_available()


def cmd_verify(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="slon bench verify")
    p.add_argument("--split", default="dev", choices=["dev", "test"])
    p.add_argument("--case", default=None, help="path of a single case")
    p.add_argument("--bench-dir", default="bench")
    p.add_argument("--sandbox", default="local", choices=["auto", "docker", "local"])
    a = p.parse_args(argv)
    try:
        cases = _cases(a)
    except CaseError as e:
        console.print(f"[red]{e}[/]")
        return 2
    docker = _use_docker(a.sandbox)
    t = Table("case", "difficulty", "buggy → hidden", "solution → hidden", "visible tests", "ok")
    bad = 0
    for c in cases:
        r = verify_case(c, docker=docker)
        bad += not r.ok
        t.add_row(
            c.id,
            c.difficulty,
            "FAIL ✓" if r.hidden_fails_on_buggy else "[red]PASS ✗[/]",
            "PASS ✓" if r.hidden_passes_on_solution else "[red]FAIL ✗[/]",
            str(r.visible_collected),
            "[green]ok[/]" if r.ok else "[red]BAD[/]",
        )
        if r.detail:
            console.print(f"[yellow]{c.id}[/]: {r.detail}", markup=True)
    console.print(t)
    console.print(f"{len(cases) - bad}/{len(cases)} cases valid")
    return 0 if bad == 0 else 1


def _git_sha() -> str:
    r = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=False)
    return r.stdout.strip() or "unknown"


def cmd_run(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="slon bench run")
    p.add_argument("--split", default="dev", choices=["dev", "test"])
    p.add_argument("--agent", default="slon", choices=["slon", "claude"])
    p.add_argument(
        "--claude-model", default=None, help="model for --agent claude (e.g. sonnet, haiku); default: Claude Code's own"
    )
    p.add_argument("-m", "--model", default="qwen2.5")
    p.add_argument("--provider", default="ollama", choices=["ollama", "openai"])
    p.add_argument("--prompt", default=DEFAULT_PROMPT)
    p.add_argument("--runs", type=int, default=3)
    p.add_argument("--cases", default=None, help="comma-separated ids or prefixes, e.g. 001,002")
    p.add_argument("--max-steps", type=int, default=30)
    p.add_argument("--max-seconds", type=float, default=600)
    p.add_argument("--context-window", type=int, default=None)
    p.add_argument("--sandbox", default="docker", choices=["auto", "docker", "local"])
    p.add_argument("--bench-dir", default="bench")
    p.add_argument("--out", default=None, help="result JSON path (default: bench/results/...)")
    p.add_argument("--i-know-this-is-final", dest="final", action="store_true")
    a = p.parse_args(argv)
    if a.split == "test":
        console.print(FINAL_WARNING)
        if not a.final:
            return 2
    try:
        cases = _cases(a)
    except CaseError as e:
        console.print(f"[red]{e}[/]")
        return 2
    docker = _use_docker(a.sandbox)
    claude_label = "claude-code" + (f"-{a.claude_model}" if a.claude_model else "")
    label = claude_label if a.agent == "claude" else a.model.replace("/", "_").replace(":", "-")
    stamp = time.strftime("%Y%m%d-%H%M")
    prompt_label = a.prompt if a.agent == "slon" else "native"
    out = Path(a.out) if a.out else Path(a.bench_dir) / "results" / f"{a.split}__{label}__{prompt_label}__{stamp}.json"
    traces = Path(a.bench_dir) / "results" / "raw" / "traces" / out.stem
    config = AgentConfig(max_steps=a.max_steps, max_seconds=a.max_seconds, mode="auto", prompt_version=a.prompt)
    console.print(
        f"[bold]SlonBench[/] split={a.split} agent={a.agent} model={label} prompt={prompt_label} "
        f"cases={len(cases)} runs={a.runs} sandbox={'docker' if docker else 'local'}"
    )

    def factory() -> LLMClient:
        return make_client(a.model, provider=a.provider, context_window=a.context_window)

    def log(s: str) -> None:
        console.print(s, markup=False)

    records: list[RunRecord] = []
    for c in cases:
        if a.agent == "claude":
            from slon.bench.claude_code import run_claude_case

            records += run_claude_case(
                c, a.runs, max_seconds=a.max_seconds, max_turns=a.max_steps, docker=docker, log=log, model=a.claude_model
            )
        else:
            records += run_case(c, factory, config, a.runs, docker=docker, traces_dir=traces, log=log)
        _write(out, a, label, prompt_label, docker, records)  # incremental: a crash keeps finished runs
    summary = _write(out, a, label, prompt_label, docker, records)
    console.print(_table([(out.stem, summary)]))
    console.print(f"results: {out}")
    return 0


def _write(
    out: Path, a: argparse.Namespace, label: str, prompt_label: str, docker: bool, records: list[RunRecord]
) -> dict[str, Any]:
    dicts = [r.to_dict() for r in records]
    summary = summarize(dicts, k=a.runs)
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "split": a.split,
        "agent": a.agent,
        "model": label,
        "prompt": prompt_label,
        "runs": a.runs,
        "config": {"max_steps": a.max_steps, "max_seconds": a.max_seconds, "sandbox": "docker" if docker else "local"},
        "slon_commit": _git_sha(),
        "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "summary": summary,
        "records": dicts,
    }
    out.write_text(json.dumps(payload, indent=2, ensure_ascii=False))
    return summary


COLUMNS: list[tuple[str, Callable[[dict[str, Any]], str]]] = [
    ("solve rate", lambda s: f"{s['solve_rate']:.0%}"),
    ("pass@1", lambda s: f"{s['pass@1']:.0%}"),
    ("pass@k", lambda s: f"{s.get('pass@' + str(s['k']), 0):.0%} (k={s['k']})"),
    ("easy", lambda s: _pct(s, "easy")),
    ("medium", lambda s: _pct(s, "medium")),
    ("hard", lambda s: _pct(s, "hard")),
    ("avg steps", lambda s: f"{s['avg_steps']:.1f}"),
    ("avg tokens", lambda s: f"{s['avg_tokens'] / 1000:.1f}k"),
    ("avg time", lambda s: f"{s['avg_seconds']:.0f}s"),
    ("broke visible", lambda s: str(s["broke_visible"])),
    ("tampered", lambda s: str(s["tampered"])),
]


def _pct(s: dict[str, Any], d: str) -> str:
    v = s.get("by_difficulty", {}).get(d)
    return "-" if v is None else f"{v:.0%}"


def _table(rows: list[tuple[str, dict[str, Any]]]) -> Table:
    t = Table("run", *[c for c, _ in COLUMNS])
    for name, s in rows:
        t.add_row(name, *[f(s) for _, f in COLUMNS])
    return t


def report_markdown(rows: list[tuple[str, dict[str, Any]]]) -> str:
    header = "| run | " + " | ".join(c for c, _ in COLUMNS) + " |"
    sep = "|" + "---|" * (len(COLUMNS) + 1)
    lines = [header, sep]
    for name, s in rows:
        lines.append(f"| {name} | " + " | ".join(f(s) for _, f in COLUMNS) + " |")
    return "\n".join(lines)


def _row_name(data: dict[str, Any], path: Path) -> str:
    if "split" in data and "model" in data:
        # the file name may carry a variant tag (e.g. "v2+tools-f5e5d6a") that the stored config does not
        parts = path.stem.split("__")
        variant = parts[2] if len(parts) >= 4 else data.get("prompt", "")
        return f"{data['split']} · {data['model']} · {variant} · ×{data.get('runs', '?')}"
    return path.stem


def cmd_report(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="slon bench report")
    p.add_argument("files", nargs="+", type=Path)
    p.add_argument("--markdown", action="store_true")
    a = p.parse_args(argv)
    rows = []
    for f in a.files:
        data = json.loads(f.read_text())
        rows.append((_row_name(data, f), data.get("summary") or summarize(data["records"])))
    if a.markdown:
        print(report_markdown(rows))
    else:
        console.print(_table(rows))
    return 0


def cmd_bench(argv: list[str]) -> int:
    if not argv or argv[0] in {"-h", "--help"}:
        console.print("usage: slon bench verify|run|report [options]  (use --help on each)")
        return 0
    handlers = {"verify": cmd_verify, "run": cmd_run, "report": cmd_report}
    if argv[0] not in handlers:
        console.print(f"[red]unknown bench command {argv[0]!r}[/]")
        return 2
    return handlers[argv[0]](argv[1:])
