"""The .claude/ hooks are code too: make sure the bench guard blocks what it promises (and document what it can't)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
GUARD = ROOT / ".claude" / "hooks" / "guard_bench.py"


def guard(tool: str, **tool_input: str) -> int:
    payload = json.dumps({"tool_name": tool, "tool_input": tool_input})
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(ROOT)}
    return subprocess.run([sys.executable, str(GUARD)], input=payload, text=True, capture_output=True, env=env).returncode


@pytest.mark.parametrize(
    "command",
    [
        "cat bench/test/013_x/task.md",
        "cat bench/te*/x",
        "ls bench/{dev,test}",
        "cat bench/dev/../test/x",
        "cd bench && cat test/013_x/hidden_tests/t.py",
        "find . -name 'test_hidden*'",
        "grep -r hidden .",
        "tree",
    ],
)
def test_bash_reads_of_test_split_blocked(command: str) -> None:
    assert guard("Bash", command=command) == 2


@pytest.mark.parametrize(
    "command",
    [".venv/bin/pytest -q", "ls bench/dev", "slon bench run --split dev", "grep -rn jail src", "find src -name '*.py'"],
)
def test_normal_commands_allowed(command: str) -> None:
    assert guard("Bash", command=command) == 0


def test_file_tools_blocked() -> None:
    assert guard("Read", file_path="bench/test/013_x/task.md") == 2
    assert guard("Read", file_path=str(ROOT / "bench" / "test" / "x")) == 2
    assert guard("Grep", pattern="x", path="bench") == 2
    assert guard("Edit", file_path="bench/dev/001_mean_empty/hidden_tests/test_hidden_mean.py") == 2
    assert guard("Write", file_path="bench/dev/001_mean_empty/hidden_tests/test_hidden_mean.py") == 2
    assert guard("Read", file_path="bench/dev/001_mean_empty/task.md") == 0
    assert guard("Write", file_path="bench/dev/099_new/hidden_tests/test_hidden_new.py") == 0


def test_known_bypass_is_documented() -> None:
    # A string-matching hook cannot see paths built at runtime. This is why ARCHITECTURE.md calls the hook a
    # guard rail, not a sandbox. If someone makes the hook smarter, flip this assertion.
    assert guard("Bash", command="python3 -c \"print(open('ben'+'ch/te'+'st/x').read())\"") == 0
