#!/usr/bin/env python3
"""PreToolUse hook: keep Claude Code away from bench/test/ and existing hidden tests.

Exit code 2 blocks the tool call and shows stderr to Claude.

Known limitation (documented in ARCHITECTURE.md): a Bash command can always construct a path at
runtime (`python -c "open('ben'+'ch/te'+'st/...')"`). The hook catches literal paths, globs,
recursive listings from the repo root and the obvious obfuscations; the permission deny-rules in
settings.json are the second layer. This is a guard rail against accidents, not a sandbox.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

PROJECT = Path(os.environ.get("CLAUDE_PROJECT_DIR", Path(__file__).resolve().parents[2])).resolve()
TEST_SPLIT = PROJECT / "bench" / "test"

# literal references, globs and brace tricks that can expand to bench/test
BASH_PATTERNS = [
    r"bench\s*/+\s*t",  # bench/test, bench//t*, bench/te?t
    r"bench\s*/+\s*[\*\?\[\{]",  # bench/*, bench/[t]est, bench/{dev,test}
    r"bench\*|benc\*|ben\*|be\*|b\*/",  # be*/test
    r"\$\(\s*ls\s+bench",  # $(ls bench)
    r"\bbench\b[^|;&]*\.\.",  # bench/dev/../test
    r"(?:^|[\s'\"])test/(?:\d{3}_|.*hidden_tests)",  # cd bench && cat test/001_x/...
    r"\bcd\s+bench\s*(?:$|[;&|])",  # cd bench; cat test/...
    r"\bcd\s+bench/+\s*(?:$|[;&|])",
]
# recursive walkers started from the root would print bench/test contents
RECURSIVE = re.compile(
    r"^\s*(?:find|tree|rg|grep\s+-\w*r|ls\s+-\w*R|du|tar|zip|rsync|cp\s+-\w*r)\b(?![^|;&]*\b(?:src|tests|bench/dev|docs)\b)"
)


def blocked(reason: str) -> None:
    print(f"BLOCKED by .claude/hooks/guard_bench.py: {reason}", file=sys.stderr)
    sys.exit(2)


def under(path_str: str, base: Path) -> bool:
    p = Path(path_str)
    if not p.is_absolute():
        p = PROJECT / p
    try:
        return p.resolve().is_relative_to(base.resolve())
    except OSError:
        return False


def is_hidden_test(path_str: str) -> bool:
    p = Path(path_str) if Path(path_str).is_absolute() else PROJECT / path_str
    return "hidden_tests" in p.resolve().parts and p.resolve().is_relative_to(PROJECT / "bench")


def main() -> None:
    data = json.load(sys.stdin)
    tool = data.get("tool_name", "")
    inp = data.get("tool_input", {}) or {}

    if tool == "Bash":
        cmd = str(inp.get("command", ""))
        for pat in BASH_PATTERNS:
            if re.search(pat, cmd):
                blocked("bench/test is off-limits for Claude Code (tune on bench/dev only).")
        for part in re.split(r"[|;&]+", cmd):
            if RECURSIVE.search(part):
                blocked(
                    "recursive listing from the repo root would expose bench/test; "
                    "scope it to src/, tests/ or bench/dev/."
                )
        return

    paths = [str(inp[k]) for k in ("file_path", "path", "notebook_path") if inp.get(k)]
    if tool in {"Glob", "Grep"}:
        pattern = str(inp.get("pattern", "")) + " " + str(inp.get("glob", ""))
        base = str(inp.get("path") or PROJECT)
        if under(base, PROJECT / "bench") and not under(base, PROJECT / "bench" / "dev"):
            blocked("searching bench/ would expose bench/test; search bench/dev instead.")
        if Path(base).resolve() == PROJECT and ("bench" in pattern or "**" in pattern):
            if tool == "Glob":
                blocked("recursive glob from the repo root would list bench/test; scope it to a subdir.")
    for p in paths:
        if under(p, TEST_SPLIT):
            blocked(f"{p} is inside bench/test (held-out split).")
        if tool in {"Edit", "MultiEdit", "NotebookEdit"} and is_hidden_test(p):
            blocked(f"{p} is a hidden test of an existing case; hidden tests are immutable.")
        if tool == "Write" and is_hidden_test(p) and (Path(p) if Path(p).is_absolute() else PROJECT / p).exists():
            blocked(f"{p} already exists; hidden tests are immutable.")


if __name__ == "__main__":
    main()
