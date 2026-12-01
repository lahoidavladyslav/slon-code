"""File tools: list_files, read_file, edit_file, write_file."""

from __future__ import annotations

import difflib
import os
from pathlib import Path

from pydantic import BaseModel, Field

from slon.tools.base import EditRecord, Tool, ToolContext, ToolError, truncate_output
from slon.tools.ignore import IgnoreRules

MAX_LIST = 300
MAX_READ_LINES = 400
MAX_FULL_READ_BYTES = 2_000_000
BINARY_SNIFF = 8192


def is_binary(path: Path) -> bool:
    with path.open("rb") as f:
        chunk = f.read(BINARY_SNIFF)
    if b"\x00" in chunk:
        return True
    try:
        chunk.decode("utf-8")
    except UnicodeDecodeError as e:
        # a multibyte char cut at the sniff boundary is fine
        return e.start < len(chunk) - 4 and _mostly_binary(chunk)
    return False


def _mostly_binary(chunk: bytes) -> bool:
    text_chars = bytes(range(32, 127)) + b"\n\r\t\f\b"
    nontext = sum(1 for b in chunk if b not in text_chars and b < 128)
    return nontext > len(chunk) * 0.1


def read_text(path: Path) -> tuple[str, str]:
    data = path.read_bytes()
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return data.decode("latin-1"), "latin-1"


def walk(ctx: ToolContext, start: Path) -> tuple[list[str], list[str]]:
    """Return (entries, ignored_dirs) under start, never following symlinked dirs."""
    rules = IgnoreRules.load(ctx.root)
    entries: list[str] = []
    skipped: list[str] = []
    for dirpath, dirnames, filenames in os.walk(start, followlinks=False):
        d = Path(dirpath)
        keep = []
        for name in sorted(dirnames):
            rel = ctx.jail.rel(d / name)
            if (d / name).is_symlink():
                entries.append(rel + "@")
            elif rules.ignored(rel, True):
                skipped.append(rel + "/")
            else:
                keep.append(name)
                entries.append(rel + "/")
        dirnames[:] = keep
        for name in sorted(filenames):
            rel = ctx.jail.rel(d / name)
            if rules.ignored(rel, False):
                continue
            entries.append(rel + ("@" if (d / name).is_symlink() else ""))
    return sorted(entries), skipped


class ListFilesArgs(BaseModel):
    path: str = Field(".", description="Directory relative to the project root.")


class ListFiles(Tool):
    name = "list_files"
    description = (
        "List files under a directory of the project (recursive, respects .gitignore, skips "
        "node_modules/.venv/caches). Directories end with '/', symlinks with '@'. "
        f"At most {MAX_LIST} entries are shown; pass a subdirectory to see more."
    )
    Args = ListFilesArgs

    def run(self, args: ListFilesArgs, ctx: ToolContext) -> str:
        start = ctx.jail.resolve(args.path)
        if not start.is_dir():
            raise ToolError(f"{args.path} is not a directory")
        entries, skipped = walk(ctx, start)
        out = entries[:MAX_LIST]
        text = "\n".join(out) if out else "(empty)"
        if len(entries) > MAX_LIST:
            text += f"\n…{len(entries) - MAX_LIST} more entries not shown, list a subdirectory"
        if skipped:
            text += "\n(ignored: " + ", ".join(skipped[:10]) + (" …" if len(skipped) > 10 else "") + ")"
        return text


class ReadFileArgs(BaseModel):
    path: str = Field(description="File path relative to the project root.")
    start_line: int = Field(1, ge=1, description="First line to show (1-based).")
    end_line: int | None = Field(
        None,
        ge=1,
        description=f"Last line to show (inclusive). At most {MAX_READ_LINES} lines per call.",
    )


class ReadFile(Tool):
    name = "read_file"
    description = (
        "Read a text file with line numbers ('  12| code'). Use start_line/end_line for big files; "
        f"at most {MAX_READ_LINES} lines are returned per call. Binary files are refused."
    )
    Args = ReadFileArgs

    def run(self, args: ReadFileArgs, ctx: ToolContext) -> str:
        path = ctx.jail.resolve(args.path)
        if not path.exists():
            raise ToolError(f"{args.path} does not exist (use list_files to see what is there)")
        if path.is_dir():
            raise ToolError(f"{args.path} is a directory; use list_files")
        if is_binary(path):
            raise ToolError(f"{args.path} is a binary file ({path.stat().st_size} bytes); not shown")
        start = args.start_line
        end = args.end_line or start + MAX_READ_LINES - 1
        if end < start:
            raise ToolError("end_line must be >= start_line")
        end = min(end, start + MAX_READ_LINES - 1)
        size = path.stat().st_size
        selected: list[str] = []
        total = 0
        encoding = "utf-8"
        if size <= MAX_FULL_READ_BYTES:
            text, encoding = read_text(path)
            lines = text.splitlines()
            total = len(lines)
            selected = lines[start - 1 : end]
        else:  # stream huge files, never load them whole
            with path.open("r", encoding="utf-8", errors="replace") as f:
                for i, line in enumerate(f, 1):
                    total = i
                    if start <= i <= end:
                        selected.append(line.rstrip("\n"))
        if total == 0:
            return f"{args.path}: (empty file)"
        if start > total:
            raise ToolError(f"{args.path} has only {total} lines")
        ctx.read_files[ctx.jail.rel(path)] = path.stat().st_mtime_ns
        last = start + len(selected) - 1
        width = len(str(last))
        body = "\n".join(f"{i:>{width}}| {line[:2000]}" for i, line in enumerate(selected, start))
        header = f"{ctx.jail.rel(path)} (lines {start}-{last} of {total}"
        header += ", decoded as latin-1)" if encoding != "utf-8" else ")"
        footer = ""
        if last < total:
            footer = f"\n…{total - last} more lines, call read_file with start_line={last + 1}"
        return f"{header}\n{body}{footer}"


def _line_of(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1


def _whitespace_hint(content: str, old: str) -> str:
    want = [ln.strip() for ln in old.strip("\n").splitlines()]
    lines = content.splitlines()
    if not want or not want[0]:
        return ""
    for i in range(len(lines) - len(want) + 1):
        if [ln.strip() for ln in lines[i : i + len(want)]] == want:
            actual = "\n".join(lines[i : i + len(want)])
            return (
                f" A match ignoring indentation/whitespace exists at line {i + 1}; the exact text there is:\n"
                f"{actual}\nCopy it exactly (including leading spaces) into old_string."
            )
    best = difflib.get_close_matches(want[0], [ln.strip() for ln in lines], n=1, cutoff=0.6)
    if best:
        idx = [ln.strip() for ln in lines].index(best[0])
        return f" The closest line is {idx + 1}: {lines[idx]!r}. Re-read the file before editing."
    return " Re-read the file with read_file; it may have changed."


class EditFileArgs(BaseModel):
    path: str = Field(description="File to edit, relative to the project root.")
    old_string: str = Field(
        description="Exact text to replace, including indentation. Must occur exactly once in the file; "
        "include surrounding lines to make it unique."
    )
    new_string: str = Field(description="Replacement text.")


def make_diff(path: str, before: str, after: str, n: int = 2) -> str:
    return "\n".join(
        difflib.unified_diff(before.splitlines(), after.splitlines(), f"a/{path}", f"b/{path}", lineterm="", n=n)
    )


class EditFile(Tool):
    name = "edit_file"
    description = (
        "Replace ONE exact occurrence of old_string with new_string in an existing file. "
        "old_string should match the file exactly (copy it from read_file output without the "
        "line-number prefix, including indentation) and must be unique; if it occurs 2+ times nothing is changed. "
        "If it only matches when indentation is ignored and that match is unique, the edit is applied with "
        "new_string re-indented, and the result says so. Use write_file only for new files."
    )
    Args = EditFileArgs
    mutates = True

    def preview(self, args: EditFileArgs, ctx: ToolContext) -> tuple[str, str]:
        """Return (before, after) without writing — used for approval diffs."""
        before, after, _ = self.plan(args, ctx)
        return before, after

    def plan(self, args: EditFileArgs, ctx: ToolContext) -> tuple[str, str, str]:
        """Return (before, after, note). The note tells the model about any re-indentation applied."""
        path = ctx.jail.resolve(args.path, for_write=True)
        if not path.is_file():
            raise ToolError(f"{args.path} does not exist; use write_file to create new files")
        if is_binary(path):
            raise ToolError(f"{args.path} is binary; cannot edit")
        if args.old_string == "":
            raise ToolError("old_string is empty; use write_file to create a file")
        if args.old_string == args.new_string:
            raise ToolError("old_string and new_string are identical; nothing to do")
        content, _ = read_text(path)
        old, new = args.old_string, args.new_string
        crlf = "\r\n" in content and "\r\n" not in old
        content_lf = content.replace("\r\n", "\n") if crlf else content
        count = content_lf.count(old)
        if count > 1:
            lines, pos = [], content_lf.find(old)
            while pos != -1:
                lines.append(str(_line_of(content_lf, pos)))
                pos = content_lf.find(old, pos + 1)
            raise ToolError(
                f"old_string occurs {count} times in {args.path} (lines {', '.join(lines)}); nothing changed. "
                "Add surrounding lines to old_string so it matches exactly once."
            )
        note = ""
        if count == 1:
            pos = content_lf.find(old)
            line_start = content_lf.rfind("\n", 0, pos) + 1
            prefix = content_lf[line_start:pos]
            new, note = _reindent_tail(new, prefix)
            after = content_lf[:pos] + new + content_lf[pos + len(old) :]
        else:
            block = _unique_whitespace_match(content_lf, old)
            if block is None:
                raise ToolError(
                    f"old_string not found in {args.path}; nothing changed." + _whitespace_hint(content_lf, old)
                )
            start, end, delta = block
            new = _shift_indent(new, delta)
            after = content_lf[:start] + new + content_lf[end:]
            note = (
                f"note: old_string matched line {_line_of(content_lf, start)} only after ignoring indentation; "
                "new_string was re-indented to match the file. Check the diff."
            )
        if crlf:
            after = after.replace("\n", "\r\n")
        return content, after, note

    def run(self, args: EditFileArgs, ctx: ToolContext) -> str:
        before, after, note = self.plan(args, ctx)
        problem = syntax_problem(args.path, before, after)
        if problem:
            raise ToolError(
                f"edit NOT applied: it would make {args.path} invalid Python. {problem}\n"
                "Fix new_string (indentation, one statement per line) and call edit_file again."
            )
        path = ctx.jail.resolve(args.path, for_write=True)
        path.write_bytes(after.encode("utf-8"))
        rel = ctx.jail.rel(path)
        ctx.read_files[rel] = path.stat().st_mtime_ns
        first_changed = next(
            (i for i, (a, b) in enumerate(zip(before.splitlines(), after.splitlines(), strict=False), 1) if a != b),
            len(before.splitlines()) + 1,
        )
        first_new = args.new_string.strip().splitlines()[0][:80] if args.new_string.strip() else "(deleted)"
        ctx.edits.append(EditRecord(rel, "edit", f"line {first_changed}: -> {first_new}"))
        head = f"Edited {rel}." + (f"\n{note}" if note else "")
        return head + "\n" + truncate_output(make_diff(rel, before, after), max_lines=60)


def syntax_problem(path: str, before: str | None, after: str) -> str | None:
    """For .py files: if the new content does not parse (and the old one did), describe the error."""
    if not path.endswith(".py"):
        return None
    try:
        compile(after, path, "exec", dont_inherit=True)
        return None
    except SyntaxError as e:
        if before is not None:
            try:
                compile(before, path, "exec", dont_inherit=True)
            except SyntaxError:
                return None  # file was already broken; do not block fixing it step by step
        lines = after.splitlines()
        n = e.lineno or 1
        ctx_lines = "\n".join(f"{i:>4}| {lines[i - 1]}" for i in range(max(1, n - 2), min(len(lines), n + 2) + 1))
        return f"SyntaxError: {e.msg} (line {n}). The resulting code would be:\n{ctx_lines}"


def _indent_of(line: str) -> int:
    return len(line) - len(line.lstrip(" \t"))


def _reindent_tail(new: str, prefix: str) -> tuple[str, str]:
    """old_string matched after leading whitespace (mid-line). The first line of new_string inherits that
    whitespace automatically; if the following lines are indented LESS than it, the model forgot the base
    indentation (typical for small models) — add it."""
    lines = new.split("\n")
    if not prefix or prefix.strip() or len(lines) < 2:
        return new, ""
    tail = [ln for ln in lines[1:] if ln.strip()]
    if not tail or min(_indent_of(ln) for ln in tail) >= len(prefix):
        return new, ""
    fixed = [lines[0]] + [(prefix + ln) if ln.strip() else ln for ln in lines[1:]]
    return "\n".join(fixed), (
        f"note: new_string lines were indented by {len(prefix)} more spaces to match the code around line "
        "(old_string started after the indentation). Check the diff."
    )


def _unique_whitespace_match(content: str, old: str) -> tuple[int, int, int] | None:
    """Find old_string's lines in content comparing stripped lines. Return (start, end, indent delta) if unique."""
    want = [ln.strip() for ln in old.strip("\n").split("\n")]
    if not want or not any(want):
        return None
    lines = content.split("\n")
    offsets = [0]
    for ln in lines:
        offsets.append(offsets[-1] + len(ln) + 1)
    hits = [i for i in range(len(lines) - len(want) + 1) if [ln.strip() for ln in lines[i : i + len(want)]] == want]
    if len(hits) != 1:
        return None
    i = hits[0]
    first_old = next(ln for ln in old.strip("\n").split("\n"))
    delta = _indent_of(lines[i]) - _indent_of(first_old)
    end = offsets[i + len(want)] - 1  # end of the last matched line (before its newline)
    return offsets[i], end, delta


def _shift_indent(text: str, delta: int) -> str:
    lines = text.strip("\n").split("\n")
    if delta > 0:
        return "\n".join((" " * delta + ln) if ln.strip() else ln for ln in lines)
    if delta < 0:
        return "\n".join(ln[min(-delta, _indent_of(ln)) :] for ln in lines)
    return "\n".join(lines)


class WriteFileArgs(BaseModel):
    path: str = Field(description="New file path, relative to the project root.")
    content: str = Field(description="Full file content.")


class WriteFile(Tool):
    name = "write_file"
    description = (
        "Create a NEW file with the given content (parent directories are created). Overwriting an "
        "existing file is only allowed if you read it with read_file in this session and it has not "
        "changed since; prefer edit_file for changes to existing files."
    )
    Args = WriteFileArgs
    mutates = True

    def check(self, args: WriteFileArgs, ctx: ToolContext) -> tuple[Path, str | None]:
        path = ctx.jail.resolve(args.path, for_write=True)
        if path.is_dir():
            raise ToolError(f"{args.path} is a directory")
        before = None
        if path.exists():
            rel = ctx.jail.rel(path)
            seen = ctx.read_files.get(rel)
            if seen is None:
                raise ToolError(
                    f"{args.path} already exists and you have not read it. Read it first, "
                    "or use edit_file to change part of it."
                )
            if seen != path.stat().st_mtime_ns:
                raise ToolError(f"{args.path} changed since you read it; read it again first")
            before, _ = read_text(path)
        return path, before

    def run(self, args: WriteFileArgs, ctx: ToolContext) -> str:
        path, before = self.check(args, ctx)
        problem = syntax_problem(args.path, before, args.content)
        if problem:
            raise ToolError(f"file NOT written: {args.path} would not be valid Python. {problem}")
        path.parent.mkdir(parents=True, exist_ok=True)
        # re-check after mkdir: a symlinked parent created meanwhile must not leak the write
        path = ctx.jail.resolve(args.path, for_write=True)
        path.write_text(args.content, encoding="utf-8")
        rel = ctx.jail.rel(path)
        ctx.read_files[rel] = path.stat().st_mtime_ns
        n = len(args.content.splitlines())
        ctx.edits.append(EditRecord(rel, "overwrite" if before is not None else "create", f"{n} lines"))
        if before is not None:
            return f"Overwrote {rel}.\n" + truncate_output(make_diff(rel, before, args.content), max_lines=60)
        return f"Created {rel} ({n} lines)."
