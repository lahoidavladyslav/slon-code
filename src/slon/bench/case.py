"""SlonBench case format.

bench/<split>/<NNN_slug>/
  meta.json       {"id", "difficulty": easy|medium|hard, "split": dev|test, "summary"}
  task.md         issue text for the agent
  repo/           what the agent sees (package + visible tests in repo/tests/)
  hidden_tests/   test_*.py, never visible to the agent
  solution/       changed files only; overlaid over repo/ = fixed version
"""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from pathlib import Path

DIFFICULTIES = ("easy", "medium", "hard")
SPLITS = ("dev", "test")


class CaseError(ValueError):
    pass


@dataclass(frozen=True)
class Case:
    id: str
    difficulty: str
    split: str
    summary: str
    path: Path

    @property
    def task(self) -> str:
        return (self.path / "task.md").read_text(encoding="utf-8").strip()

    @property
    def repo(self) -> Path:
        return self.path / "repo"

    @property
    def hidden_tests(self) -> Path:
        return self.path / "hidden_tests"

    @property
    def solution(self) -> Path:
        return self.path / "solution"

    def copy_repo(self, dest: Path, *, with_solution: bool = False) -> Path:
        noise = shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache")
        shutil.copytree(self.repo, dest, ignore=noise)
        if with_solution:
            shutil.copytree(self.solution, dest, dirs_exist_ok=True, ignore=noise)
        return dest


def load_case(path: Path) -> Case:
    path = Path(path)
    problems: list[str] = []
    meta_file = path / "meta.json"
    meta: dict[str, object] = {}
    if not meta_file.is_file():
        problems.append("missing meta.json")
    else:
        try:
            meta = json.loads(meta_file.read_text())
        except json.JSONDecodeError as e:
            problems.append(f"meta.json is not valid JSON: {e}")
    for name, is_file in (("task.md", True), ("repo", False), ("hidden_tests", False), ("solution", False)):
        p = path / name
        if not (p.is_file() if is_file else p.is_dir()):
            problems.append(f"missing {name}{'' if is_file else '/'}")
    if (path / "hidden_tests").is_dir() and not list((path / "hidden_tests").glob("test_*.py")):
        problems.append("hidden_tests/ has no test_*.py")
    if meta:
        if meta.get("id") != path.name:
            problems.append(f"meta.json id {meta.get('id')!r} != directory name {path.name!r}")
        if meta.get("difficulty") not in DIFFICULTIES:
            problems.append(f"difficulty must be one of {DIFFICULTIES}, got {meta.get('difficulty')!r}")
        if meta.get("split") not in SPLITS:
            problems.append(f"split must be one of {SPLITS}, got {meta.get('split')!r}")
    if problems:
        raise CaseError(f"invalid case {path}: " + "; ".join(problems))
    return Case(
        id=str(meta["id"]),
        difficulty=str(meta["difficulty"]),
        split=str(meta["split"]),
        summary=str(meta.get("summary", "")),
        path=path,
    )


def load_cases(split_dir: Path, only: list[str] | None = None) -> list[Case]:
    split_dir = Path(split_dir)
    if not split_dir.is_dir():
        raise CaseError(f"{split_dir} does not exist")
    dirs = [p for p in sorted(split_dir.iterdir()) if p.is_dir() and not p.name.startswith((".", "_"))]
    if only:
        dirs = [p for p in dirs if any(p.name == o or p.name.startswith(o) for o in only)]
    return [load_case(p) for p in dirs]
