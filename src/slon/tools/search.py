"""grep: regex search over the project (ripgrep when installed, pure Python otherwise)."""

from __future__ import annotations

import fnmatch
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

from pydantic import BaseModel, Field

from slon.tools.base import Tool, ToolContext, ToolError, truncate_output
from slon.tools.fs import MAX_FULL_READ_BYTES, is_binary, walk

MAX_MATCHES = 200
GREP_TIMEOUT = 15
WORKER = Path(__file__).with_name("_grep_worker.py")
MAX_LINE = 300


class GrepArgs(BaseModel):
    pattern: str = Field(description="Regular expression (Python/ripgrep syntax).")
    path: str = Field(".", description="File or directory to search, relative to the project root.")
    glob: str = Field("", description="Optional filename glob, e.g. '*.py'.")
    ignore_case: bool = Field(False, description="Case-insensitive search.")


class Grep(Tool):
    name = "grep"
    description = (
        "Search file contents with a regular expression. Returns 'path:line: text' lines, "
        f"at most {MAX_MATCHES} matches; respects .gitignore and skips binary files."
    )
    Args = GrepArgs

    def __init__(self, use_rg: bool | None = None) -> None:
        self.rg = shutil.which("rg") if use_rg in (None, True) else None

    def run(self, args: GrepArgs, ctx: ToolContext) -> str:
        try:
            rx = re.compile(args.pattern, re.I if args.ignore_case else 0)
        except re.error as e:
            raise ToolError(
                f"invalid regex {args.pattern!r}: {e}. Escape special characters like ( ) [ ] . * + ? with a backslash."
            ) from e
        start = ctx.jail.resolve(args.path)
        if not start.exists():
            raise ToolError(f"{args.path} does not exist")
        lines = self._rg(args, ctx) if self.rg else self._python(rx, args, ctx)
        if not lines and re.escape(args.pattern) != args.pattern:
            # models often pass code like `def f(a, b)` meaning it literally; parentheses become a group
            literal = re.compile(re.escape(args.pattern), re.I if args.ignore_case else 0)
            lit_args = args.model_copy(update={"pattern": re.escape(args.pattern)})
            lines = self._rg(lit_args, ctx) if self.rg else self._python(literal, lit_args, ctx)
            if lines:
                lines.insert(0, f"(no regex matches; these are LITERAL matches of {args.pattern!r})")
        if not lines:
            return f"no matches for {args.pattern!r} in {args.path}"
        total = len(lines)
        shown = lines[:MAX_MATCHES]
        text = "\n".join(shown)
        if total > MAX_MATCHES:
            text += f"\n…{total - MAX_MATCHES} more matches not shown, narrow the pattern, path or glob"
        return truncate_output(text, hint="narrow the pattern, path or glob")

    def _python(self, rx: re.Pattern[str], args: GrepArgs, ctx: ToolContext) -> list[str]:
        start = ctx.jail.resolve(args.path)
        if start.is_file():
            files = [ctx.jail.rel(start)]
        else:
            files = [e for e in walk(ctx, start)[0] if not e.endswith(("/", "@"))]
        todo: list[list[str]] = []
        for rel in files:
            if args.glob and not fnmatch.fnmatch(rel.rsplit("/", 1)[-1], args.glob):
                continue
            path = ctx.jail.resolve(rel)
            if path.stat().st_size > MAX_FULL_READ_BYTES or is_binary(path):
                continue
            todo.append([rel, str(path)])
        request = {
            "pattern": rx.pattern,
            "ignore_case": bool(rx.flags & re.I),
            "files": todo,
            "max_line": MAX_LINE,
            "limit": MAX_MATCHES * 5,
        }
        try:
            r = subprocess.run(
                [sys.executable, "-I", str(WORKER)],
                input=json.dumps(request),
                capture_output=True,
                text=True,
                timeout=GREP_TIMEOUT,
                check=False,
            )
        except subprocess.TimeoutExpired as e:
            raise ToolError(
                f"grep timed out after {GREP_TIMEOUT}s — the pattern probably backtracks catastrophically "
                "(nested quantifiers like (a+)+); simplify it"
            ) from e
        return r.stdout.splitlines()

    def _rg(self, args: GrepArgs, ctx: ToolContext) -> list[str]:
        assert self.rg
        argv = [
            self.rg,
            "-n",
            "--no-heading",
            "--color",
            "never",
            "--max-columns",
            str(MAX_LINE),
            "--max-filesize",
            "2M",
            "--glob",
            "!.slon",
            "--glob",
            "!.git",
        ]
        if args.ignore_case:
            argv.append("-i")
        if args.glob:
            argv += ["--glob", args.glob]
        argv += ["-e", args.pattern, "--", args.path]
        try:
            r = subprocess.run(argv, cwd=ctx.root, capture_output=True, text=True, timeout=30, check=False)
        except subprocess.TimeoutExpired as e:
            raise ToolError("grep timed out after 30s; narrow the path") from e
        if r.returncode == 2 and not r.stdout:
            raise ToolError(f"grep failed: {r.stderr.strip()[:300]}")
        return [ln.removeprefix("./").replace(":", ": ", 2).replace(": ", ":", 1) for ln in r.stdout.splitlines()]
