"""Repo map: files + class/function signatures extracted with `ast` (no bodies), ranked by relevance.

Ranking heuristic (deterministic):
  * file path literally mentioned in the task (e.g. a traceback)       +10
  * task words in the path components                                 +3 each
  * task words in symbol names                                        +2 each (max 10)
  * imported by a high-scoring file                                   +40% of the importer's score
  * changed in the last 20 git commits                                +1
  * test files get -0.5 unless the task mentions tests explicitly
Highest score first, ties by path; output is cut at max_chars and the rest listed by name only.
"""

from __future__ import annotations

import ast
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from slon.tools.ignore import IgnoreRules

STOP = {
    "the",
    "and",
    "for",
    "that",
    "this",
    "with",
    "from",
    "when",
    "should",
    "does",
    "not",
    "but",
    "are",
    "was",
    "fix",
    "bug",
    "error",
    "test",
    "tests",
    "issue",
    "please",
    "into",
    "have",
    "has",
    "def",
    "class",
    "return",
    "none",
    "true",
    "false",
    "self",
    "line",
    "file",
    "traceback",
    "most",
    "recent",
    "call",
    "last",
    "expected",
    "got",
    "get",
    "set",
    "assert",
    "assertionerror",
    "why",
    "how",
    "what",
    "it's",
    "can",
    "will",
}
WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def words(text: str) -> set[str]:
    out: set[str] = set()
    for w in WORD.findall(text):
        for part in re.split(r"_|(?<=[a-z])(?=[A-Z])", w):
            p = part.lower()
            if len(p) >= 3 and p not in STOP:
                out.add(p)
    return out


@dataclass
class FileInfo:
    rel: str
    lines: list[str] = field(default_factory=list)
    symbols: set[str] = field(default_factory=set)
    imports: set[str] = field(default_factory=set)
    score: float = 0.0


def _sig(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    prefix = "async def" if isinstance(fn, ast.AsyncFunctionDef) else "def"
    ret = f" -> {ast.unparse(fn.returns)}" if fn.returns else ""
    args = ast.unparse(fn.args)
    if len(args) > 120:
        args = args[:117] + "..."
    return f"{prefix} {fn.name}({args}){ret}"


def summarize_python(source: str, rel: str) -> FileInfo:
    info = FileInfo(rel)
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        info.lines.append("  (syntax error — could not parse)")
        return info
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            info.lines.append("  " + _sig(node))
            info.symbols.add(node.name)
        elif isinstance(node, ast.ClassDef):
            bases = ", ".join(ast.unparse(b) for b in node.bases)
            info.lines.append(f"  class {node.name}" + (f"({bases})" if bases else "") + ":")
            info.symbols.add(node.name)
            for sub in node.body:
                if isinstance(sub, ast.FunctionDef | ast.AsyncFunctionDef):
                    info.lines.append("    " + _sig(sub))
                    info.symbols.add(sub.name)
        elif isinstance(node, ast.Assign | ast.AnnAssign):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for t in targets:
                if isinstance(t, ast.Name) and t.id.isupper():
                    info.lines.append(f"  {t.id} = ...")
                    info.symbols.add(t.id)
        elif isinstance(node, ast.Import):
            info.imports.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            info.imports.add(("." * node.level) + node.module)
    return info


def _module_to_file(mod: str, importer: str, files: dict[str, FileInfo]) -> str | None:
    if mod.startswith("."):
        level = len(mod) - len(mod.lstrip("."))
        base = importer.split("/")[:-level]
        parts = base + [p for p in mod.lstrip(".").split(".") if p]
    else:
        parts = mod.split(".")
    for cand in ("/".join(parts) + ".py", "/".join(parts) + "/__init__.py"):
        for rel in files:
            if rel == cand or rel.endswith("/" + cand):
                return rel
    return None


def _recent_files(root: Path) -> set[str]:
    if not (root / ".git").exists():
        return set()
    try:
        r = subprocess.run(
            ["git", "log", "-n", "20", "--name-only", "--format="],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return set()
    return {ln.strip() for ln in r.stdout.splitlines() if ln.strip()}


def collect_files(root: Path) -> list[str]:
    rules = IgnoreRules.load(root)
    out: list[str] = []
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        if any(rules.ignored("/".join(rel.split("/")[: i + 1]), True) for i in range(rel.count("/"))):
            continue
        if p.is_symlink() or not p.is_file() or rules.ignored(rel, False):
            continue
        out.append(rel)
    return out


def build_repo_map(root: Path, task: str, *, max_chars: int = 6000) -> str:
    rels = collect_files(root)
    task_words = words(task)
    mentions_tests = bool(re.search(r"\btests?\b|pytest", task, re.I))
    recent = _recent_files(root)
    infos: dict[str, FileInfo] = {}
    others: list[str] = []
    for rel in rels:
        if not rel.endswith(".py"):
            others.append(rel)
            continue
        path = root / rel
        if path.stat().st_size > 500_000:
            infos[rel] = FileInfo(rel, ["  (large file, not summarized)"])
            continue
        infos[rel] = summarize_python(path.read_text(errors="replace"), rel)
    for rel, info in infos.items():
        s = 0.0
        if rel in task or rel.rsplit("/", 1)[-1] in task:
            s += 10
        path_words = words(rel.replace("/", " ").removesuffix(".py"))
        s += 3 * len(task_words & path_words)
        sym_words: set[str] = set()
        for sym in info.symbols:
            sym_words |= words(sym)
        s += min(10, 2 * len(task_words & sym_words))
        if rel in recent:
            s += 1
        is_test = "/test" in "/" + rel or rel.startswith("test")
        if is_test and not mentions_tests:
            s -= 0.5
        info.score = s
    # propagate relevance along imports
    for rel, info in sorted(infos.items(), key=lambda kv: -kv[1].score):
        if info.score <= 0:
            continue
        for mod in info.imports:
            target = _module_to_file(mod, rel, infos)
            if target and target != rel:
                infos[target].score += 0.4 * info.score
    ranked = sorted(infos.values(), key=lambda i: (-i.score, i.rel))
    out: list[str] = []
    used = 0
    omitted: list[str] = []
    for info in ranked:
        block = "\n".join([info.rel, *info.lines]) + "\n"
        if used + len(block) > max_chars:
            omitted.append(info.rel)
            continue
        out.append(block)
        used += len(block)
    text = "".join(out)
    if others:
        line = "other files: " + ", ".join(others[:40]) + (f" (+{len(others) - 40} more)" if len(others) > 40 else "")
        text += line[: max(200, max_chars - used)] + "\n"
    if omitted:
        text += (
            f"(+{len(omitted)} python files not shown: "
            + ", ".join(omitted[:20])
            + (" …" if len(omitted) > 20 else "")
            + ")\n"
        )
    return text.strip() or "(empty repository)"
