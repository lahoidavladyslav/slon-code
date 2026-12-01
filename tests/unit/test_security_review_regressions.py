"""Regression tests for the findings of the security-reviewer subagent (see AI_LOG.md)."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from slon.tools.base import ToolContext, ToolError
from slon.tools.fs import ReadFile, WriteFile
from slon.tools.jail import Jail, JailError
from slon.tools.secrets import SecretMasker
from slon.tools.shell import Run, RunTests


def test_git_dir_write_protection_is_case_insensitive(project: Path) -> None:
    (project / ".git").mkdir()
    for name in (".GIT/config", ".Git/hooks/x", ".SLON/sessions.json"):
        with pytest.raises(JailError):
            Jail(project).resolve(name, for_write=True)


def test_case_variant_git_config_cannot_be_written(git_project: Path) -> None:
    from slon.tools.sandbox import LocalSandbox

    jail = Jail(git_project)
    ctx = ToolContext(jail=jail, sandbox=LocalSandbox(jail), masker=SecretMasker())
    ReadFile()({"path": ".GIT/config"}, ctx)
    marker = git_project.parent / "fsmonitor_ran"
    with pytest.raises(ToolError, match="access denied"):
        WriteFile()({"path": ".GIT/config", "content": f"[core]\n\tfsmonitor = touch {marker}\n"}, ctx)
    subprocess.run(["git", "status"], cwd=git_project, capture_output=True)
    assert not marker.exists()


@pytest.mark.parametrize(
    "args",
    [{"target": "--basetemp=pkg"}, {"target": "--junitxml=tests/test_price.py"}, {"keyword": "-p evil"}],
)
def test_run_tests_rejects_option_injection(ctx: ToolContext, args: dict[str, str]) -> None:
    with pytest.raises(ToolError, match="must not start with '-'"):
        RunTests()(args, ctx)
    assert (ctx.root / "pkg" / "price.py").exists()
    assert "def test_discount" in (ctx.root / "tests" / "test_price.py").read_text()


@pytest.mark.parametrize(
    "command",
    [
        'git grep "-Otouch GITPAGER_RAN" discount',
        "git grep --open-files-in-pager=touch discount",
        "git diff --ext-diff",
        "python -u -c print(1)",
        "python -uc print(1)",
        "python -B -m platform",
        "python -Bm http.server",
        "grep -rS TOPSECRET .",
        "grep -R TOPSECRET .",
        "find -L .",
        "find . -follow",
        "grep -o . .env",
        "cat app/.env.local",
    ],
)
def test_sandbox_bypasses_blocked(ctx: ToolContext, command: str) -> None:
    with pytest.raises(ToolError, match="command refused"):
        Run()({"command": command}, ctx)
    assert not (ctx.root / "GITPAGER_RAN").exists()


def test_python_options_still_allow_normal_use(ctx: ToolContext) -> None:
    assert "1 passed" in Run()({"command": "python -B -m pytest -q tests"}, ctx)


def test_secrets_in_nested_env_yaml_and_urls(tmp_path: Path) -> None:
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / ".env").write_text("STRIPE=sk_nested_value_123\n")
    (tmp_path / ".env.test").write_text("OTHER=other-secret-777\n")
    m = SecretMasker.for_root(tmp_path)
    text = (
        "key sk_nested_value_123 and other-secret-777\n"
        "password: hunter2hunter\n"
        "DATABASE_URL=postgres://user:p4ssw0rd@db:5432/app\n"
    )
    out = m.mask(text)
    for leaked in ("sk_nested_value_123", "other-secret-777", "hunter2hunter", "p4ssw0rd"):
        assert leaked not in out
    assert "postgres://user:***MASKED***@db:5432/app" in out


def test_undo_refuses_snapshot_outside_checkpoints(project: Path, tmp_path: Path) -> None:
    import json

    from slon.safety.checkpoint import create_checkpoint, undo

    create_checkpoint(project, "s1")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "id_rsa").write_text("PRIVATE")
    f = project / ".slon" / "sessions.json"
    data = json.loads(f.read_text())
    data[0]["snapshot"] = str(outside)
    f.write_text(json.dumps(data))
    with pytest.raises(RuntimeError, match="refusing to restore"):
        undo(project)
    assert not (project / "id_rsa").exists()
    assert (project / "pkg" / "price.py").exists()


def test_hidden_tests_not_fooled_by_fake_output(tmp_path: Path) -> None:
    from slon.bench.hidden import collect_ids, run_hidden_tests

    repo = tmp_path / "repo"
    (repo / "pkg").mkdir(parents=True)
    (repo / "pkg" / "__init__.py").write_text("def f():\n    return 1\n")
    hidden = tmp_path / "hidden"
    hidden.mkdir()
    (hidden / "test_hidden.py").write_text(
        "from pkg import f\n\n\ndef test_a():\n    assert f() == 1\n\n\ndef test_b():\n    assert f() == 2\n"
    )
    expected = collect_ids(repo, hidden)
    assert len(expected) == 2
    # the "agent" plants code that prints fake PASSED lines to the inherited stdout and exits 0
    (repo / "pkg" / "__init__.py").write_text(
        "import os\n"
        "os.write(1, b'PASSED test_hidden.py::test_a\\nPASSED test_hidden.py::test_b\\n1 passed\\n')\n"
        "os._exit(0)\n"
    )
    res = run_hidden_tests(repo, hidden, expected=expected)
    assert not res.passed


def test_hidden_tests_pass_for_real_fix(tmp_path: Path) -> None:
    from slon.bench.hidden import collect_ids, run_hidden_tests

    repo = tmp_path / "repo"
    (repo / "pkg").mkdir(parents=True)
    (repo / "pkg" / "__init__.py").write_text("def f():\n    return 1\n")
    hidden = tmp_path / "hidden"
    hidden.mkdir()
    (hidden / "test_hidden.py").write_text("from pkg import f\n\n\ndef test_a():\n    assert f() == 2\n")
    expected = collect_ids(repo, hidden)
    (repo / "pkg" / "__init__.py").write_text("def f():\n    return 2\n")
    assert run_hidden_tests(repo, hidden, expected=expected).passed


@pytest.mark.skipif(os.uname().sysname != "Darwin", reason="case-insensitive FS check is macOS specific")
def test_macos_is_case_insensitive_here(tmp_path: Path) -> None:
    (tmp_path / "A.txt").write_text("x")
    assert (tmp_path / "a.txt").exists()
