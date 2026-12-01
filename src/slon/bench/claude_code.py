"""Run the real Claude Code (`claude -p`) on a case under the same conditions as slon.

Same fresh copy of repo/, same task text, same wall-clock limit, same hidden/visible/tamper checks.
Hidden tests are never in the copy. No project settings are passed; tools are limited to file
tools and python/pytest via an allowlist.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

from slon.bench.case import Case
from slon.bench.hidden import run_visible_tests
from slon.bench.runner import RunRecord, evaluate, prepare_workdir, snapshot_hashes

ALLOWED_TOOLS = (
    "Read,Edit,Write,Glob,Grep,Bash(python -m pytest:*),Bash(python3 -m pytest:*),Bash(pytest:*),"
    "Bash(python:*),Bash(python3:*)"
)


def find_claude() -> str:
    env = os.environ.get("SLON_CLAUDE_BIN")
    if env:
        return env
    found = shutil.which("claude")
    if found:
        return found
    candidates = sorted(
        Path.home().glob(".vscode/extensions/anthropic.claude-code-*/resources/native-binary/claude"),
        key=lambda p: p.stat().st_mtime,
    )
    if candidates:
        return str(candidates[-1])
    raise FileNotFoundError("claude binary not found; set SLON_CLAUDE_BIN")


def claude_command(binary: str, task: str, max_turns: int, model: str | None = None) -> list[str]:
    argv = [
        binary, "-p", task, "--output-format", "json", "--permission-mode", "acceptEdits",
        "--allowedTools", ALLOWED_TOOLS, "--max-turns", str(max_turns),
    ]  # fmt: skip
    if model:
        argv += ["--model", model]
    return argv


def run_claude_case(
    case: Case,
    runs: int = 1,
    *,
    max_seconds: float = 600,
    max_turns: int = 30,
    docker: bool = True,
    log: Callable[[str], None] = lambda s: None,
    binary: str | None = None,
    model: str | None = None,
) -> list[RunRecord]:
    exe = binary or find_claude()
    records: list[RunRecord] = []
    for i in range(runs):
        rec = RunRecord(case=case.id, difficulty=case.difficulty, run=i, agent="claude-code")
        with tempfile.TemporaryDirectory(prefix="slon-claude-") as td:
            workdir = prepare_workdir(case, Path(td) / "repo")
            before = snapshot_hashes(workdir)
            vis_before = run_visible_tests(workdir, docker=docker)
            start = time.monotonic()
            env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE_PROJECT")}
            proc = subprocess.Popen(
                claude_command(exe, case.task, max_turns, model),
                cwd=workdir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                text=True, env=env, start_new_session=True,
            )  # fmt: skip
            try:
                out, err = proc.communicate(timeout=max_seconds)
                rec.status = "done" if proc.returncode == 0 else f"exit {proc.returncode}"
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                out, err = proc.communicate()
                rec.status = "time_limit"
            rec.duration = round(time.monotonic() - start, 2)
            try:
                data = json.loads(out.strip().splitlines()[-1]) if out.strip() else {}
            except (json.JSONDecodeError, IndexError):
                data = {}
                rec.error = (err or out)[-800:]
            if data:
                rec.steps = int(data.get("num_turns", 0))
                usage = data.get("usage") or {}
                rec.prompt_tokens = (
                    int(usage.get("input_tokens", 0))
                    + int(usage.get("cache_read_input_tokens", 0))
                    + int(usage.get("cache_creation_input_tokens", 0))
                )
                rec.completion_tokens = int(usage.get("output_tokens", 0))
                rec.extra = {
                    "total_cost_usd": data.get("total_cost_usd"),
                    "result": str(data.get("result", ""))[:1000],
                    "is_error": data.get("is_error"),
                }
            try:
                evaluate(rec, case, workdir, before, vis_before, docker)
            except Exception as e:
                rec.error += f"\nevaluation failed: {type(e).__name__}: {e}"
        log(f"{case.id} run {i}: {'SOLVED' if rec.solved else 'failed'} (claude-code, {rec.duration:.0f}s)")
        records.append(rec)
    return records
