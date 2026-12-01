from __future__ import annotations

import pytest

from slon.tools.base import ToolContext, ToolError, truncate_output
from slon.tools.fs import EditFile, ListFiles, ReadFile, WriteFile
from slon.tools.search import Grep


def test_list_files_respects_gitignore_and_noise(ctx: ToolContext) -> None:
    root = ctx.root
    (root / ".gitignore").write_text("*.log\nsecret_dir/\n")
    (root / "app.log").write_text("x")
    (root / "secret_dir").mkdir()
    (root / "secret_dir" / "a.txt").write_text("x")
    (root / "node_modules" / "left-pad").mkdir(parents=True)
    (root / "node_modules" / "left-pad" / "index.js").write_text("x")
    (root / ".venv").mkdir()
    out = ListFiles()({}, ctx)
    assert "pkg/price.py" in out
    assert "app.log" not in out
    assert "secret_dir/a.txt" not in out
    assert "left-pad" not in out
    assert "(ignored:" in out and "node_modules/" in out


def test_list_files_limit(ctx: ToolContext) -> None:
    big = ctx.root / "many"
    big.mkdir()
    for i in range(400):
        (big / f"f{i:03}.txt").write_text("")
    out = ListFiles()({"path": "many"}, ctx)
    assert "more entries not shown" in out
    assert len(out.splitlines()) <= 302


def test_read_file_numbers_and_range(ctx: ToolContext) -> None:
    (ctx.root / "big.py").write_text("\n".join(f"x{i} = {i}" for i in range(1, 1001)))
    out = ReadFile()({"path": "big.py", "start_line": 10, "end_line": 12}, ctx)
    assert out.splitlines()[0] == "big.py (lines 10-12 of 1000)"
    assert "10| x10 = 10" in out and "12| x12 = 12" in out
    assert "start_line=13" in out
    full = ReadFile()({"path": "big.py"}, ctx)
    assert "lines 1-400 of 1000" in full


def test_read_file_binary_refused(ctx: ToolContext) -> None:
    (ctx.root / "img.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00binary")
    with pytest.raises(ToolError, match="binary"):
        ReadFile()({"path": "img.png"}, ctx)


def test_read_file_huge_is_streamed(ctx: ToolContext) -> None:
    line = "a" * 99 + "\n"
    with (ctx.root / "huge.txt").open("w") as f:
        for _ in range(500_000):  # ~50 MB
            f.write(line)
    out = ReadFile()({"path": "huge.txt", "start_line": 250_000, "end_line": 250_001}, ctx)
    assert "of 500000" in out
    assert len(out) < 1000


def test_read_file_latin1_fallback(ctx: ToolContext) -> None:
    (ctx.root / "old.txt").write_bytes("caf\xe9\n".encode("latin-1"))
    out = ReadFile()({"path": "old.txt"}, ctx)
    assert "café" in out and "latin-1" in out


def test_edit_file_unique_match(ctx: ToolContext) -> None:
    out = EditFile()(
        {"path": "pkg/price.py", "old_string": "total * percent / 100", "new_string": "total * percent // 100"}, ctx
    )
    assert "Edited pkg/price.py" in out and "+    return total - total * percent // 100" in out
    assert ctx.edits[-1].path == "pkg/price.py"


def _old_indentation_hint_behaviour(ctx: ToolContext) -> None:
    (ctx.root / "m.py").write_text("def f():\n        return 1\n")
    with pytest.raises(ToolError) as e:
        EditFile()(
            {"path": "m.py", "old_string": "def f():\n    return 1", "new_string": "def f():\n    return 2"}, ctx
        )
    msg = str(e.value)
    assert "not found" in msg and "ignoring indentation" in msg and "line 1" in msg
    assert (ctx.root / "m.py").read_text() == "def f():\n        return 1\n"


def test_edit_file_multiple_matches(ctx: ToolContext) -> None:
    (ctx.root / "m.py").write_text("x = 1\ny = 2\nx = 1\n")
    with pytest.raises(ToolError, match=r"occurs 2 times .*lines 1, 3"):
        EditFile()({"path": "m.py", "old_string": "x = 1", "new_string": "x = 3"}, ctx)
    assert (ctx.root / "m.py").read_text() == "x = 1\ny = 2\nx = 1\n"


def test_edit_file_crlf(ctx: ToolContext) -> None:
    (ctx.root / "w.py").write_bytes(b"a = 1\r\nb = 2\r\n")
    EditFile()({"path": "w.py", "old_string": "a = 1\nb = 2", "new_string": "a = 1\nb = 3"}, ctx)
    assert (ctx.root / "w.py").read_bytes() == b"a = 1\r\nb = 3\r\n"


def test_edit_file_nonexistent(ctx: ToolContext) -> None:
    with pytest.raises(ToolError, match="write_file"):
        EditFile()({"path": "nope.py", "old_string": "a", "new_string": "b"}, ctx)


def test_write_file_create_and_overwrite_rules(ctx: ToolContext) -> None:
    assert "Created" in WriteFile()({"path": "new/mod.py", "content": "x = 1\n"}, ctx)
    with pytest.raises(ToolError, match="have not read it"):
        WriteFile()({"path": "pkg/price.py", "content": "boom"}, ctx)
    ReadFile()({"path": "pkg/price.py"}, ctx)
    assert "Overwrote" in WriteFile()({"path": "pkg/price.py", "content": "ok = 1\n"}, ctx)


def test_write_file_stale_read(ctx: ToolContext) -> None:
    import os
    import time

    ReadFile()({"path": "pkg/price.py"}, ctx)
    p = ctx.root / "pkg/price.py"
    p.write_text("changed\n")
    t = time.time() + 5
    os.utime(p, (t, t))
    with pytest.raises(ToolError, match="changed since"):
        WriteFile()({"path": "pkg/price.py", "content": "x"}, ctx)


def test_invalid_arguments_are_tool_errors(ctx: ToolContext) -> None:
    with pytest.raises(ToolError, match="invalid arguments for read_file: path: Field required"):
        ReadFile()({}, ctx)


def test_grep_python_fallback(ctx: ToolContext) -> None:
    out = Grep(use_rg=False)({"pattern": r"def \w+\(", "glob": "*.py"}, ctx)
    assert "pkg/price.py:1: def discount(total, percent):" in out
    assert "tests/test_price.py:4: def test_discount():" in out


def test_grep_bad_regex(ctx: ToolContext) -> None:
    with pytest.raises(ToolError, match="invalid regex"):
        Grep(use_rg=False)({"pattern": "discount("}, ctx)


def test_grep_catastrophic_pattern_times_out(ctx: ToolContext, monkeypatch: pytest.MonkeyPatch) -> None:
    # security review: ((a+))+$ on a 28-char line took 23 s in-process; now the match runs in a killable child
    monkeypatch.setattr("slon.tools.search.GREP_TIMEOUT", 1)
    (ctx.root / "evil.txt").write_text("a" * 40 + "!\n")
    with pytest.raises(ToolError, match="timed out"):
        Grep(use_rg=False)({"pattern": "((a+))+$"}, ctx)


def test_grep_output_limited(ctx: ToolContext) -> None:
    (ctx.root / "many.txt").write_text("hit\n" * 10_000)
    out = Grep(use_rg=False)({"pattern": "hit"}, ctx)
    assert "more matches not shown" in out
    assert len(out.splitlines()) <= 201


def test_truncate_output_marker() -> None:
    text = "\n".join(str(i) for i in range(600))
    out = truncate_output(text, max_lines=260)
    assert out.endswith("…340 more lines not shown, narrow the request")


def test_grep_falls_back_to_literal_match(ctx: ToolContext) -> None:
    # seen in a real qwen2.5 trace: the model grepped code with parentheses and concluded the function did not exist
    out = Grep(use_rg=False)({"pattern": "def discount(total, percent)"}, ctx)
    assert "LITERAL matches" in out
    assert "pkg/price.py:1: def discount(total, percent):" in out


def test_edit_file_adds_forgotten_base_indent(ctx: ToolContext) -> None:
    # from a real qwen2.5 v1 trace on bench case 001: old_string started mid-line, new_string lost the indentation
    (ctx.root / "s.py").write_text("def mean(values):\n    return sum(values) / len(values)\n")
    out = EditFile()(
        {
            "path": "s.py",
            "old_string": "return sum(values) / len(values)",
            "new_string": "if not values:\n    return None\nreturn sum(values) / len(values)",
        },
        ctx,
    )
    assert "re-indented" in out or "indented by 4" in out
    text = (ctx.root / "s.py").read_text()
    assert text == "def mean(values):\n    if not values:\n        return None\n    return sum(values) / len(values)\n"
    compile(text, "s.py", "exec")


def test_edit_file_correct_indent_untouched(ctx: ToolContext) -> None:
    (ctx.root / "s.py").write_text("def f():\n    return 1\n")
    out = EditFile()({"path": "s.py", "old_string": "return 1", "new_string": "x = 1\n    return x"}, ctx)
    assert "note:" not in out
    assert (ctx.root / "s.py").read_text() == "def f():\n    x = 1\n    return x\n"


def test_edit_file_unique_whitespace_match_is_applied(ctx: ToolContext) -> None:
    (ctx.root / "m.py").write_text("class A:\n    def f(self):\n        return 1\n")
    out = EditFile()({"path": "m.py", "old_string": "def f(self):\n    return 1", "new_string": "def f(self):\n    return 2"}, ctx)
    assert "after ignoring indentation" in out
    assert (ctx.root / "m.py").read_text() == "class A:\n    def f(self):\n        return 2\n"


def test_edit_file_ambiguous_whitespace_match_refused(ctx: ToolContext) -> None:
    (ctx.root / "m.py").write_text("def f():\n    return 1\n\ndef g():\n    return 1\n")
    with pytest.raises(ToolError, match="not found"):
        EditFile()({"path": "m.py", "old_string": "\treturn 1", "new_string": "return 2"}, ctx)
