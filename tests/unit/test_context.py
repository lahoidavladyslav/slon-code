from __future__ import annotations

from slon.agent.context import LEDGER_TAG, ContextManager
from slon.agent.loop import Agent, AgentConfig
from slon.llm.scripted import ScriptedLLM, call, say
from slon.llm.types import Message, ToolCall, messages_tokens
from slon.tools import default_tools
from slon.tools.base import EditRecord, ToolContext


def test_compress_keeps_head_tail_and_pairs() -> None:
    msgs = [Message(role="system", content="sys"), Message(role="user", content="task")]
    for i in range(10):
        msgs.append(
            Message(
                role="assistant",
                content="",
                tool_calls=[ToolCall(id=f"c{i}", name="read_file", arguments={"path": f"f{i}.py"})],
            )
        )
        msgs.append(
            Message(role="tool", content=f"f{i}.py\n" + "x = 1\n" * 500, tool_call_id=f"c{i}", name="read_file")
        )
    cm = ContextManager(context_window=4000, keep_recent=3)
    out = cm.compress(msgs, [EditRecord("f1.py", "edit", "line 3: -> x = 2")], ["f1.py"])
    assert out[0].content == "sys" and out[1].content == "task"
    assert out[2].tag == LEDGER_TAG and "f1.py: edit — line 3: -> x = 2" in out[2].content
    assert out[3].role == "assistant"
    # the first kept-verbatim message is an assistant call, never an orphan tool result
    verbatim = [m for m in out if m.role == "tool" and not m.content.startswith("[compressed]")]
    assert verbatim and all(any(tc.id == v.tool_call_id for m in out for tc in m.tool_calls) for v in verbatim)
    assert "[compressed] read_file(f0.py)" in out[4].content
    assert messages_tokens(out) < messages_tokens(msgs) / 3


def test_ledger_is_replaced_not_duplicated() -> None:
    msgs = [Message(role="system", content="s"), Message(role="user", content="t")]
    cm = ContextManager(context_window=1000)
    once = cm.compress(msgs, [EditRecord("a.py", "edit", "1")], [])
    twice = cm.compress(once, [EditRecord("a.py", "edit", "1"), EditRecord("b.py", "create", "3 lines")], [])
    ledgers = [m for m in twice if m.tag == LEDGER_TAG]
    assert len(ledgers) == 1 and "b.py: create" in ledgers[0].content


def test_agent_keeps_edit_facts_after_compression(ctx: ToolContext) -> None:
    """The edit happens early; many big reads later force compression; the model must still be told about the edit."""
    big = "\n".join(f"VALUE_{i} = {i}" for i in range(380))
    for i in range(6):
        (ctx.root / f"big{i}.py").write_text(big)
    steps = [say("", call("edit_file", "e1", path="pkg/price.py", old_string="/ 100", new_string="/ 100.0"))]
    steps += [say("", call("read_file", f"r{i}", path=f"big{i}.py")) for i in range(6)]
    steps += [say("done")]
    llm = ScriptedLLM(steps)
    res = Agent(llm, default_tools(use_rg=False), ctx, AgentConfig(context_budget=8000)).run("fix price")
    assert res.compressions >= 1
    last = llm.requests[-1]
    ledger = [m for m in last if m.tag == LEDGER_TAG]
    assert ledger and "pkg/price.py: edit" in ledger[0].content and "/ 100.0" in ledger[0].content
    # the original big read results were replaced by stubs
    assert any(m.content.startswith("[compressed] read_file(big0.py)") for m in last)
    assert messages_tokens(last) < 8000
