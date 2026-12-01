"""Checkpoint before every session, `slon undo` restores the whole working tree.

Git repos: a snapshot commit of the working tree (tracked + untracked, not ignored) is built with a
temporary index — HEAD, branches and the user's index are untouched — and kept under
refs/slon/<session>. The user's staged state is saved as a tree too. Undo deletes files the
session created, rewrites every snapshotted file and restores the index.

Non-git dirs: a plain copy under .slon/checkpoints/<session>/.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from slon.tools.ignore import ALWAYS_IGNORED_DIRS

STATE_DIR = ".slon"


@dataclass
class CheckpointInfo:
    session: str
    kind: str  # "git" | "copy"
    created: str
    snapshot: str  # commit sha or copy dir
    index_tree: str = ""
    task: str = ""
    undone: bool = False


def _git(root: Path, *args: str, env: dict[str, str] | None = None) -> str:
    r = subprocess.run(
        ["git", *args], cwd=root, capture_output=True, text=True, env={**os.environ, **(env or {})}, check=False
    )
    if r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {r.stderr.strip()}")
    return r.stdout.strip()


def is_git_repo(root: Path) -> bool:
    return (root / ".git").exists()


def _sessions_file(root: Path) -> Path:
    return root / STATE_DIR / "sessions.json"


def load_sessions(root: Path) -> list[CheckpointInfo]:
    f = _sessions_file(root)
    if not f.exists():
        return []
    return [CheckpointInfo(**d) for d in json.loads(f.read_text())]


def _save_sessions(root: Path, sessions: list[CheckpointInfo]) -> None:
    f = _sessions_file(root)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps([asdict(s) for s in sessions], indent=2))


def ensure_state_dir_ignored(root: Path) -> None:
    (root / STATE_DIR).mkdir(exist_ok=True)
    if is_git_repo(root):
        exclude = root / ".git" / "info" / "exclude"
        exclude.parent.mkdir(parents=True, exist_ok=True)
        text = exclude.read_text() if exclude.exists() else ""
        if f"/{STATE_DIR}/" not in text.splitlines():
            exclude.write_text(text + ("" if text.endswith("\n") or not text else "\n") + f"/{STATE_DIR}/\n")


def create_checkpoint(root: Path, session: str, task: str = "") -> CheckpointInfo:
    root = root.resolve()
    ensure_state_dir_ignored(root)
    created = time.strftime("%Y-%m-%dT%H:%M:%S")
    if is_git_repo(root):
        with tempfile.TemporaryDirectory() as td:
            env = {"GIT_INDEX_FILE": str(Path(td) / "index")}
            _git(root, "add", "-A", ".", env=env)
            tree = _git(root, "write-tree", env=env)
        index_tree = _git(root, "write-tree")
        parent = _git(root, "rev-parse", "--verify", "-q", "HEAD") if _has_head(root) else ""
        args = ["commit-tree", tree, "-m", f"slon checkpoint {session}"]
        if parent:
            args += ["-p", parent]
        sha = _git(
            root,
            *args,
            env={
                "GIT_AUTHOR_NAME": "slon",
                "GIT_AUTHOR_EMAIL": "slon@localhost",
                "GIT_COMMITTER_NAME": "slon",
                "GIT_COMMITTER_EMAIL": "slon@localhost",
            },
        )
        _git(root, "update-ref", f"refs/slon/{session}", sha)
        info = CheckpointInfo(session, "git", created, sha, index_tree, task)
    else:
        dest = root / STATE_DIR / "checkpoints" / session
        shutil.copytree(root, dest, ignore=_copy_ignore(root), symlinks=True)
        info = CheckpointInfo(session, "copy", created, str(dest.relative_to(root)), task=task)
    sessions = load_sessions(root)
    sessions.append(info)
    _save_sessions(root, sessions)
    return info


def _has_head(root: Path) -> bool:
    return subprocess.run(["git", "rev-parse", "--verify", "-q", "HEAD"], cwd=root, capture_output=True).returncode == 0


def _copy_ignore(root: Path):  # type: ignore[no-untyped-def]
    def ignore(d: str, names: list[str]) -> set[str]:
        return {n for n in names if (n in ALWAYS_IGNORED_DIRS and n != ".git") or (Path(d) == root and n == STATE_DIR)}

    return ignore


def _worktree_files_git(root: Path) -> set[str]:
    out = _git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    return {f for f in out.split("\0") if (f and (root / f).exists()) or (f and (root / f).is_symlink())}


def undo(root: Path, session: str | None = None) -> CheckpointInfo:
    root = root.resolve()
    sessions = load_sessions(root)
    candidates = [s for s in sessions if not s.undone and (session is None or s.session == session)]
    if not candidates:
        raise RuntimeError("no session to undo" if session is None else f"no undoable session {session}")
    info = candidates[-1]
    if info.kind == "git":
        snap_files = set(filter(None, _git(root, "ls-tree", "-r", "-z", "--name-only", info.snapshot).split("\0")))
        for rel in sorted(_worktree_files_git(root) - snap_files, reverse=True):
            p = root / rel
            if p.is_file() or p.is_symlink():
                p.unlink()
            _prune_empty_dirs(root, p.parent)
        with tempfile.TemporaryDirectory() as td:
            env = {"GIT_INDEX_FILE": str(Path(td) / "index")}
            _git(root, "read-tree", info.snapshot, env=env)
            _git(root, "checkout-index", "-a", "-f", env=env)
        _git(root, "read-tree", info.index_tree)
    else:
        snap = (root / info.snapshot).resolve()
        if not snap.is_relative_to((root / STATE_DIR / "checkpoints").resolve()):
            raise RuntimeError(f"refusing to restore from {info.snapshot}: not under {STATE_DIR}/checkpoints")
        ignore = _copy_ignore(root)
        for p in sorted(root.iterdir()):
            if p.name in ignore(str(root), [p.name]) or p.name == STATE_DIR:
                continue
            if p.is_dir() and not p.is_symlink():
                shutil.rmtree(p)
            else:
                p.unlink()
        shutil.copytree(snap, root, dirs_exist_ok=True, symlinks=True)
    info.undone = True
    _save_sessions(root, sessions)
    return info


def _prune_empty_dirs(root: Path, d: Path) -> None:
    while d != root and d.is_dir() and not any(d.iterdir()):
        d.rmdir()
        d = d.parent
