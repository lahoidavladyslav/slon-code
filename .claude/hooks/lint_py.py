#!/usr/bin/env python3
"""PostToolUse hook: ruff + mypy on the .py file Claude Code just edited.

Exit code 2 feeds the errors back to Claude so it fixes them in the same turn.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

PROJECT = Path(os.environ.get("CLAUDE_PROJECT_DIR", Path(__file__).resolve().parents[2])).resolve()
VENV = PROJECT / ".venv" / "bin"


def main() -> None:
    data = json.load(sys.stdin)
    path = (data.get("tool_input") or {}).get("file_path", "")
    if not path.endswith(".py"):
        return
    p = Path(path).resolve()
    if not p.is_relative_to(PROJECT) or p.is_relative_to(PROJECT / "bench"):
        return
    problems: list[str] = []
    ruff = subprocess.run(
        [str(VENV / "ruff"), "check", "--fix", str(p)], capture_output=True, text=True, cwd=PROJECT
    )
    if ruff.returncode != 0:
        problems.append(ruff.stdout + ruff.stderr)
    if p.is_relative_to(PROJECT / "src"):
        mypy = subprocess.run(
            [str(VENV / "mypy"), "--no-error-summary", str(p)],
            capture_output=True,
            text=True,
            cwd=PROJECT,
        )
        if mypy.returncode != 0:
            problems.append(mypy.stdout + mypy.stderr)
    if problems:
        print("lint_py hook found problems:\n" + "\n".join(problems), file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
