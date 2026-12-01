"""The jail: every path an agent tool touches is resolved here.

Order matters: join with root FIRST, then `resolve()` (follows symlinks, collapses `..`),
then compare path *components* with `is_relative_to` — never string prefixes.
`Path(root) / "/etc/passwd"` == `/etc/passwd`, which is why absolute input is handled explicitly.
"""

from __future__ import annotations

import os
from pathlib import Path

# paths the agent may read but never write
WRITE_PROTECTED = (".git", ".slon")


class JailError(Exception):
    """Path escapes the working directory (or is otherwise not allowed)."""


class Jail:
    def __init__(self, root: Path) -> None:
        self.root = Path(root).resolve(strict=True)
        if not self.root.is_dir():
            raise JailError(f"jail root {root} is not a directory")

    def resolve(self, user_path: str | os.PathLike[str], *, for_write: bool = False) -> Path:
        raw = os.fspath(user_path)
        if "\x00" in raw:
            raise JailError("path contains a NUL byte")
        if raw.startswith("~"):
            raise JailError(f"{raw!r}: '~' paths are outside the project; use paths relative to the project root")
        p = Path(raw)
        candidate = p if p.is_absolute() else self.root / p
        resolved = candidate.resolve(strict=False)
        if not resolved.is_relative_to(self.root):
            raise JailError(f"{raw!r} resolves outside the project root; only paths inside the project are allowed")
        if for_write:
            rel = resolved.relative_to(self.root)
            # casefold: on case-insensitive filesystems (macOS default) `.GIT/config` IS `.git/config`
            if rel.parts and rel.parts[0].casefold() in WRITE_PROTECTED:
                raise JailError(f"{raw!r}: writing inside {rel.parts[0]}/ is not allowed")
        return resolved

    def rel(self, path: Path) -> str:
        """Display form of a resolved path: relative to root, '.' for the root itself."""
        r = path.relative_to(self.root).as_posix()
        return r or "."

    def contains(self, path: Path) -> bool:
        try:
            return path.resolve().is_relative_to(self.root)
        except OSError:
            return False
