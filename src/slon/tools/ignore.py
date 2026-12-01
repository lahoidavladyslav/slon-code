"""Minimal .gitignore support (root .gitignore + built-in noise dirs)."""

from __future__ import annotations

import fnmatch
from dataclasses import dataclass
from pathlib import Path

ALWAYS_IGNORED_DIRS = {
    ".git",
    ".hg",
    ".svn",
    ".slon",
    "node_modules",
    ".venv",
    "venv",
    "env",
    "__pycache__",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".tox",
    ".nox",
    "dist",
    "build",
    ".idea",
    ".vscode",
    ".eggs",
    "site-packages",
    ".cache",
    ".next",
    "target",
}
ALWAYS_IGNORED_SUFFIXES = (".pyc", ".pyo", ".so", ".dylib", ".egg-info")


@dataclass(frozen=True)
class Rule:
    pattern: str
    negate: bool
    dir_only: bool
    anchored: bool

    def matches(self, rel: str, is_dir: bool) -> bool:
        if self.dir_only and not is_dir:
            return False
        if self.anchored:
            return fnmatch.fnmatchcase(rel, self.pattern)
        name = rel.rsplit("/", 1)[-1]
        return fnmatch.fnmatchcase(name, self.pattern) or fnmatch.fnmatchcase(rel, "*/" + self.pattern)


class IgnoreRules:
    def __init__(self, rules: list[Rule]) -> None:
        self.rules = rules

    @classmethod
    def load(cls, root: Path) -> IgnoreRules:
        rules: list[Rule] = []
        gi = root / ".gitignore"
        if gi.is_file() and not gi.is_symlink():
            for line in gi.read_text(errors="replace").splitlines():
                line = line.rstrip()
                if not line or line.startswith("#"):
                    continue
                negate = line.startswith("!")
                if negate:
                    line = line[1:]
                dir_only = line.endswith("/")
                line = line.rstrip("/")
                anchored = "/" in line
                line = line.lstrip("/")
                if line.startswith("**/"):
                    line, anchored = line[3:], "/" in line[3:]
                if line:
                    rules.append(Rule(line, negate, dir_only, anchored))
        return cls(rules)

    def ignored(self, rel: str, is_dir: bool) -> bool:
        name = rel.rsplit("/", 1)[-1]
        if is_dir and name in ALWAYS_IGNORED_DIRS:
            return True
        if name.endswith(ALWAYS_IGNORED_SUFFIXES):
            return True
        result = False
        for r in self.rules:
            if r.matches(rel, is_dir):
                result = not r.negate
        return result
