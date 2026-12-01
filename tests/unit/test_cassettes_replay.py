"""Replays of REAL qwen2.5 sessions recorded with `slon --record` (no network, no Ollama).

Re-record after an intended change to prompts/tools:
  cp -R tests/fixtures/discount_project /tmp/p && slon -C /tmp/p --mode auto --sandbox local --allow-local-auto \
      --no-checkpoint --seed 7 --record tests/cassettes/<name>.jsonl "<task>"
"""

from __future__ import annotations

import shutil
from pathlib import Path

from slon.agent.context import LEDGER_TAG
from slon.agent.loop import Agent, AgentConfig
from slon.llm.cassette import ReplayLLM
from slon.llm.types import Message, ToolSpec
from slon.tools import default_tools
from slon.tools.base import ToolContext
from slon.tools.jail import Jail
from slon.tools.sandbox import LocalSandbox
from slon.tools.secrets import SecretMasker
from slon.trace.writer import TraceWriter

HERE = Path(__file__).parent.parent
FIXTURE = HERE / "fixtures" / "discount_project"
CASSETTES = HERE / "cassettes"


def setup(tmp_path: Path) -> ToolContext:
    root = tmp_path / "p"
    shutil.copytree(FIXTURE, root)
    jail = Jail(root)
    return ToolContext(jail=jail, sandbox=LocalSandbox(jail), masker=SecretMasker.for_root(root))


class SpyReplay(ReplayLLM):
    def __init__(self, path: Path) -> None:
        super().__init__(path, context_window=16384)
        self.sent: list[list[Message]] = []

    def chat(self, messages: list[Message], tools: list[ToolSpec], **kw: object):  # type: ignore[override]
        self.sent.append(list(messages))
        return super().chat(messages, tools, **kw)  # type: ignore[arg-type]


def test_replay_real_fix(tmp_path: Path) -> None:
    ctx = setup(tmp_path)
    llm = SpyReplay(CASSETTES / "fix_discount_qwen.jsonl")
    res = Agent(llm, default_tools(use_rg=False), ctx, AgentConfig()).run("test_discount fails, fix it")
    assert res.status == "done"
    assert llm.index == len(llm.entries)  # every recorded request was matched exactly
    assert "percent / 100" in (ctx.root / "shop" / "price.py").read_text()


def test_replay_compression_keeps_edit_facts(tmp_path: Path) -> None:
    ctx = setup(tmp_path)
    llm = SpyReplay(CASSETTES / "fix_discount_compressed_qwen.jsonl")
    trace = TraceWriter(tmp_path / "t.jsonl", "s")
    task = "test_discount fails. Fix it first, then read shop/catalog.py and tell me the price of sku-7."
    res = Agent(llm, default_tools(use_rg=False), ctx, AgentConfig(context_budget=2600), trace=trace).run(task)
    assert res.status == "done" and res.compressions >= 1
    edit_step = next(e["step"] for e in trace.events if e["kind"] == "tool" and e["name"] == "edit_file")
    compressed_steps = [e["step"] for e in trace.events if e["kind"] == "compression"]
    assert any(s > edit_step for s in compressed_steps)
    # every request after the first compression still tells the model about the edit
    after = [req for req in llm.sent if any(m.tag == LEDGER_TAG for m in req)]
    assert after
    for req in after:
        ledger = next(m for m in req if m.tag == LEDGER_TAG)
        assert "shop/price.py: edit" in ledger.content
    # NB: this recorded session is a real FAILURE of qwen2.5 (it wrote int(percent / 100)) — kept on purpose,
    # the test is about context handling, not about the fix.
