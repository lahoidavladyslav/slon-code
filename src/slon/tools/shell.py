"""run and run_tests — both go through the session Sandbox."""

from __future__ import annotations

import re

from pydantic import BaseModel, Field

from slon.tools.base import Tool, ToolContext, ToolError, truncate_output
from slon.tools.sandbox import SandboxError

MAX_TIMEOUT = 300


class RunArgs(BaseModel):
    command: str = Field(description="Command to run in the project root, e.g. 'python -m pytest -x tests/test_a.py'.")
    timeout: int = Field(60, ge=1, le=MAX_TIMEOUT, description="Seconds before the process is killed.")


class Run(Tool):
    name = "run"
    description = (
        "Run a command in the project root inside the sandbox (no network). Output is truncated; "
        "long-running commands are killed after `timeout` seconds. Prefer run_tests for pytest."
    )
    Args = RunArgs
    mutates = True
    executes = True

    def run(self, args: RunArgs, ctx: ToolContext) -> str:
        try:
            res = ctx.sandbox.run_shell(args.command, timeout=args.timeout)
        except SandboxError as e:
            raise ToolError(f"command refused: {e}") from e
        return truncate_output(res.render(), max_lines=200, hint="the command printed too much; narrow it")


class RunTestsArgs(BaseModel):
    target: str = Field(
        "",
        description="Optional pytest target: file, directory or node id (tests/test_a.py::test_x). Empty = all tests.",
    )
    keyword: str = Field("", description="Optional pytest -k expression.")


FAIL_HEADER = re.compile(r"^_{3,} (.+?) _{3,}$")
LOCATION = re.compile(r"^(\S+?\.py):(\d+): ")
SUMMARY = re.compile(
    r"^=*\s*(\d+ (?:passed|failed|errors?|deselected|skipped|xfailed)\b[^=]*?|no tests ran[^=]*?)\s*=*$"
)


TIMING = re.compile(r" in [\d.]+s(?: \([\d:]+\))?")


def summarize_pytest(output: str, exit_code: int | None) -> str:
    # durations are noise for the model and would make recorded cassettes non-deterministic
    lines = [TIMING.sub("", ln) for ln in output.splitlines()]
    summary = next((m.group(1) for ln in reversed(lines) if (m := SUMMARY.match(ln))), None)
    failed = [ln for ln in lines if ln.startswith(("FAILED ", "ERROR "))]
    sections: list[tuple[str, list[str]]] = []
    current: tuple[str, list[str]] | None = None
    for ln in lines:
        m = FAIL_HEADER.match(ln)
        if m and not ln.startswith("="):
            current = (m.group(1), [])
            sections.append(current)
            continue
        if ln.startswith("=") and current is not None:
            current = None
            continue
        if current is not None:
            current[1].append(ln)
    if exit_code == 0:
        return f"All tests passed ({summary or 'ok'})."
    if summary is None and not sections:
        tail = "\n".join(lines[-60:])
        return f"pytest exit code {exit_code}. Output tail:\n{tail}"
    out = [f"pytest: {summary or f'exit code {exit_code}'}"]
    if failed:
        out.append("Failing:")
        out.extend("  " + ln for ln in failed[:30])
        if len(failed) > 30:
            out.append(f"  …{len(failed) - 30} more")
    for name, body in sections[:8]:
        locs = [i for i, ln in enumerate(body) if LOCATION.match(ln)]
        if locs:
            first = body[locs[0]]
            last_frame = body[locs[-1] :]
            frame = ([first, "  …"] if len(locs) > 1 else []) + last_frame
        else:
            frame = [ln for ln in body if ln.startswith("E ")] or body[-15:]
        frame = [ln for ln in frame if ln.strip()][:25]
        out.append(f"--- {name}")
        out.extend(frame)
    if len(sections) > 8:
        out.append(f"…{len(sections) - 8} more failure sections; run a single test for details")
    return "\n".join(out)


class RunTests(Tool):
    name = "run_tests"
    description = (
        "Run pytest and get a compact report: failing test names plus the last traceback frame and "
        "error message of each failure. Use target/keyword to run a subset."
    )
    Args = RunTestsArgs
    executes = True

    def run(self, args: RunTestsArgs, ctx: ToolContext) -> str:
        argv = [
            *ctx.test_command,
            "-q",
            "-rfE",
            "--tb=short",
            "-p",
            "no:cacheprovider",
            "--color=no",
        ]
        if args.target.startswith("-") or args.keyword.startswith("-"):
            raise ToolError("target and keyword must not start with '-' (pytest options are not accepted here)")
        if args.target:
            ctx.jail.resolve(args.target.split("::", 1)[0])
            argv.append(args.target)
        if args.keyword:
            argv += ["-k", args.keyword]
        try:
            res = ctx.sandbox.run_argv(argv, timeout=180)
        except SandboxError as e:
            raise ToolError(f"cannot run tests: {e}") from e
        if res.timed_out:
            return "pytest TIMED OUT after 180s (killed). A test probably hangs; run a subset."
        return truncate_output(summarize_pytest(res.output, res.exit_code), max_lines=150)
