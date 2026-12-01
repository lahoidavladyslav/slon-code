from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from slon.safety.checkpoint import create_checkpoint, load_sessions, undo


def status(root: Path) -> str:
    return subprocess.run(["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True).stdout


def break_five_files(root: Path) -> None:
    (root / "pkg" / "price.py").write_text("BROKEN\n")
    (root / "tests" / "test_price.py").write_text("BROKEN\n")
    (root / "pkg" / "__init__.py").unlink()
    (root / "pkg" / "new_module.py").write_text("x = 1\n")
    (root / "newdir" / "deep").mkdir(parents=True)
    (root / "newdir" / "deep" / "f.py").write_text("y = 2\n")


def test_undo_restores_clean_git_tree(git_project: Path) -> None:
    assert status(git_project) == ""
    create_checkpoint(git_project, "s1", "task")
    break_five_files(git_project)
    assert status(git_project) != ""
    undo(git_project)
    assert status(git_project) == ""
    assert "percent / 100" in (git_project / "pkg" / "price.py").read_text()
    assert not (git_project / "newdir").exists()
    assert load_sessions(git_project)[0].undone


def test_undo_preserves_preexisting_uncommitted_and_staged_work(git_project: Path) -> None:
    (git_project / "notes.txt").write_text("my notes\n")  # untracked
    (git_project / "pkg" / "price.py").write_text("# wip\n")  # modified, staged
    subprocess.run(["git", "add", "pkg/price.py"], cwd=git_project, check=True)
    before = status(git_project)
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=git_project, capture_output=True, text=True).stdout
    create_checkpoint(git_project, "s1")
    break_five_files(git_project)
    (git_project / "notes.txt").write_text("agent overwrote\n")
    undo(git_project)
    assert status(git_project) == before
    assert (git_project / "notes.txt").read_text() == "my notes\n"
    assert (git_project / "pkg" / "price.py").read_text() == "# wip\n"
    assert subprocess.run(["git", "rev-parse", "HEAD"], cwd=git_project, capture_output=True, text=True).stdout == head


def test_slon_dir_is_git_ignored(git_project: Path) -> None:
    create_checkpoint(git_project, "s1")
    assert (git_project / ".slon" / "sessions.json").exists()
    assert status(git_project) == ""


def test_undo_twice_targets_previous_session(git_project: Path) -> None:
    create_checkpoint(git_project, "s1")
    (git_project / "a.txt").write_text("1")
    create_checkpoint(git_project, "s2")
    (git_project / "b.txt").write_text("2")
    assert undo(git_project).session == "s2"
    assert (git_project / "a.txt").exists() and not (git_project / "b.txt").exists()
    assert undo(git_project).session == "s1"
    assert not (git_project / "a.txt").exists()
    with pytest.raises(RuntimeError, match="no session"):
        undo(git_project)


def test_undo_without_git_uses_copy(project: Path) -> None:
    create_checkpoint(project, "s1")
    break_five_files(project)
    undo(project)
    assert "percent / 100" in (project / "pkg" / "price.py").read_text()
    assert (project / "pkg" / "__init__.py").exists()
    assert not (project / "newdir").exists() and not (project / "pkg" / "new_module.py").exists()
