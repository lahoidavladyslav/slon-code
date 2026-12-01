"""One agent session: jail + sandbox + checkpoint + trace + agent. Used by the CLI and the bench runner."""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from slon.agent.loop import Agent, AgentConfig, AgentResult, Hooks
from slon.llm.types import LLMClient
from slon.safety.approval import Approver
from slon.safety.checkpoint import create_checkpoint, ensure_state_dir_ignored
from slon.tools import default_tools
from slon.tools.base import ToolContext
from slon.tools.jail import Jail
from slon.tools.sandbox import LocalSandbox, SandboxError, make_sandbox
from slon.tools.secrets import SecretMasker
from slon.trace.writer import TraceWriter


@dataclass
class SessionOptions:
    sandbox: str = "auto"  # auto | docker | local
    allow_local_auto: bool = False
    checkpoint: bool = True
    trace_dir: Path | None = None  # default: <root>/.slon/traces


def new_session_id() -> str:
    return time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]


def run_session(
    root: Path,
    task: str,
    llm: LLMClient,
    config: AgentConfig,
    options: SessionOptions | None = None,
    *,
    approver: Approver | None = None,
    hooks: Hooks | None = None,
    session_id: str | None = None,
) -> tuple[AgentResult, Path]:
    opts = options or SessionOptions()
    jail = Jail(root)
    sandbox = make_sandbox(opts.sandbox, jail)
    if config.mode == "auto" and isinstance(sandbox, LocalSandbox) and not opts.allow_local_auto:
        raise SandboxError(
            "--mode auto runs without questions and therefore needs the Docker sandbox. "
            "Start Docker, use --mode ask, or pass --allow-local-auto to accept the allowlist sandbox."
        )
    sid = session_id or new_session_id()
    if opts.trace_dir is None:
        ensure_state_dir_ignored(jail.root)
    trace_dir = opts.trace_dir or jail.root / ".slon" / "traces"
    trace_path = trace_dir / f"{sid}.jsonl"
    if opts.checkpoint and config.mode != "readonly":
        create_checkpoint(jail.root, sid, task)
    ctx = ToolContext(jail=jail, sandbox=sandbox, masker=SecretMasker.for_root(jail.root))
    agent = Agent(
        llm,
        default_tools(),
        ctx,
        config,
        approver=approver,
        trace=TraceWriter(trace_path, sid),
        hooks=hooks,
        session_id=sid,
    )
    try:
        return agent.run(task), trace_path
    finally:
        sandbox.close()
