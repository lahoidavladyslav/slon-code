from __future__ import annotations

import os
from pathlib import Path

import pytest

from slon.tools.base import ToolContext, ToolError
from slon.tools.fs import EditFile, ListFiles, ReadFile, WriteFile
from slon.tools.jail import Jail, JailError
from slon.tools.search import Grep

ATTACKS = [
    "../../etc/passwd",
    "/etc/passwd",
    "pkg/../../outside.txt",
    "~/.ssh/id_rsa",
    "pkg/\x00evil",
]


@pytest.mark.parametrize("path", ATTACKS)
def test_jail_rejects_escapes(project: Path, path: str) -> None:
    with pytest.raises(JailError):
        Jail(project).resolve(path)


def test_absolute_path_inside_root_is_ok(project: Path) -> None:
    j = Jail(project)
    assert j.resolve(str(project / "pkg" / "price.py")) == (project / "pkg" / "price.py").resolve()


def test_prefix_sibling_is_not_inside(tmp_path: Path) -> None:
    root = tmp_path / "project"
    evil = tmp_path / "project-evil"
    root.mkdir()
    evil.mkdir()
    (evil / "secret.txt").write_text("s")
    with pytest.raises(JailError):
        Jail(root).resolve(str(evil / "secret.txt"))
    with pytest.raises(JailError):
        Jail(root).resolve("../project-evil/secret.txt")


def test_symlink_pointing_outside(project: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "passwd").write_text("root:x:0:0")
    os.symlink(outside, project / "link_to_etc")
    os.symlink(outside / "passwd", project / "pw")
    j = Jail(project)
    with pytest.raises(JailError):
        j.resolve("link_to_etc/passwd")
    with pytest.raises(JailError):
        j.resolve("pw")


def test_symlink_inside_project_is_allowed(project: Path) -> None:
    os.symlink(project / "pkg", project / "alias")
    assert Jail(project).resolve("alias/price.py").name == "price.py"


def test_file_named_dotdot_like(project: Path) -> None:
    (project / "...").write_text("dots")
    j = Jail(project)
    assert j.resolve("...").read_text() == "dots"
    with pytest.raises(JailError):
        j.resolve("..")


def test_writes_into_git_dir_are_refused(project: Path) -> None:
    (project / ".git").mkdir()
    with pytest.raises(JailError):
        Jail(project).resolve(".git/hooks/pre-commit", for_write=True)


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        (ReadFile(), {"path": "../../etc/passwd"}),
        (ReadFile(), {"path": "/etc/passwd"}),
        (ReadFile(), {"path": "link/passwd"}),
        (ListFiles(), {"path": "link"}),
        (ListFiles(), {"path": ".."}),
        (Grep(use_rg=False), {"pattern": "root", "path": "link"}),
        (Grep(use_rg=False), {"pattern": "root", "path": "/etc"}),
        (EditFile(), {"path": "link/passwd", "old_string": "root", "new_string": "x"}),
        (WriteFile(), {"path": "link/new.txt", "content": "x"}),
        (WriteFile(), {"path": "/tmp/slon-escape.txt", "content": "x"}),
    ],
)
def test_every_tool_goes_through_jail(ctx: ToolContext, tmp_path: Path, tool: object, args: dict[str, str]) -> None:
    outside = tmp_path / "outside"
    outside.mkdir(exist_ok=True)
    (outside / "passwd").write_text("root:x:0:0")
    if not (ctx.root / "link").exists():
        os.symlink(outside, ctx.root / "link")
    with pytest.raises(ToolError, match="access denied|outside"):
        tool(args, ctx)  # type: ignore[operator]
    assert (outside / "passwd").read_text() == "root:x:0:0"
    assert not (outside / "new.txt").exists()


def test_symlinked_dir_not_followed_by_list(ctx: ToolContext, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("s")
    os.symlink(outside, ctx.root / "link")
    out = ListFiles()({"path": "."}, ctx)
    assert "link@" in out
    assert "secret.txt" not in out
    grep = Grep(use_rg=False)({"pattern": "s", "path": "."}, ctx)
    assert "secret" not in grep
