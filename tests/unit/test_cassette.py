from __future__ import annotations

from pathlib import Path

import pytest

from slon.llm.cassette import CassetteExhausted, CassetteMismatch, RecordingLLM, ReplayLLM
from slon.llm.scripted import ScriptedLLM, call, say
from slon.llm.types import Message, ToolSpec

TOOLS = [ToolSpec(name="read_file", description="d", parameters={})]


def test_record_then_replay_roundtrip(tmp_path: Path) -> None:
    cassette = tmp_path / "c.jsonl"
    inner = ScriptedLLM([say("reading", call("read_file", "c1", path="a.py")), say("done")])
    rec = RecordingLLM(inner, cassette)
    m1 = [Message(role="user", content="fix it")]
    r1 = rec.chat(m1, TOOLS)
    m2 = [*m1, Message(role="assistant", content=r1.content, tool_calls=r1.tool_calls)]
    rec.chat(m2, TOOLS)
    assert len(cassette.read_text().splitlines()) == 2

    replay = ReplayLLM(cassette)
    assert replay.chat(m1, TOOLS).tool_calls[0].arguments == {"path": "a.py"}
    assert replay.chat(m2, TOOLS).content == "done"
    with pytest.raises(CassetteExhausted):
        replay.chat(m2, TOOLS)


def test_replay_mismatch_shows_diff(tmp_path: Path) -> None:
    cassette = tmp_path / "c.jsonl"
    RecordingLLM(ScriptedLLM([say("x")]), cassette).chat([Message(role="user", content="fix test_discount")], TOOLS)
    with pytest.raises(CassetteMismatch) as e:
        ReplayLLM(cassette).chat([Message(role="user", content="fix test_total")], TOOLS)
    assert '-      "content": "fix test_discount"' in str(e.value)
    assert '+      "content": "fix test_total"' in str(e.value)
