"""The agent: model → tool calls → results → model … until done or a limit is hit."""

from __future__ import annotations

import json
import re
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from slon.agent.context import ContextManager
from slon.agent.prompt import DEFAULT_PROMPT, build_system_message
from slon.agent.repomap import build_repo_map
from slon.llm.types import LLMClient, LLMError, Message, ToolCall, Usage
from slon.safety.approval import Approver, AutoApprover, Mode
from slon.tools.base import EditRecord, Tool, ToolContext, ToolError, truncate_output
from slon.trace.writer import TraceWriter

Status = Literal["done", "step_limit", "token_limit", "time_limit", "llm_error"]


@dataclass
class AgentConfig:
    max_steps: int = 30
    max_tokens: int = 400_000  # prompt + completion over the whole session
    max_seconds: float = 900
    mode: Mode = "auto"
    prompt_version: str = DEFAULT_PROMPT
    repo_map_chars: int = 6000
    compress_threshold: float = 0.7
    context_budget: int | None = None  # override the model's context window for compression


@dataclass
class AgentResult:
    session_id: str
    status: Status
    final_message: str
    steps: int
    usage: Usage
    edits: list[EditRecord]
    duration: float
    tool_calls: int = 0
    tool_errors: int = 0
    compressions: int = 0


@dataclass
class Hooks:
    """UI callbacks (CLI prints, tests ignore)."""

    on_text: Callable[[str], None] | None = None
    on_tool: Callable[[str, dict[str, Any]], None] | None = None
    on_result: Callable[[str, str, bool], None] | None = None


TOOL_JSON = re.compile(r"\{.*\}", re.S)


def recover_text_tool_calls(content: str, known: set[str], step: int) -> list[ToolCall]:
    """Small local models sometimes print the tool call as JSON text instead of using the API.

    Accept {"name": ..., "arguments": {...}} (optionally inside <tool_call> tags or ``` fences).
    """
    calls: list[ToolCall] = []
    candidates = re.findall(r"<tool_call>(.*?)</tool_call>", content, re.S) or re.findall(
        r"```(?:json)?\s*(\{.*?\})\s*```", content, re.S
    )
    if not candidates:
        m = TOOL_JSON.search(content.strip())
        candidates = [m.group(0)] if m and content.strip().startswith("{") else []
    for raw in candidates:
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError:
            continue
        objs = obj if isinstance(obj, list) else [obj]
        for o in objs:
            if not isinstance(o, dict):
                continue
            name = o.get("name") or (o.get("function") or {}).get("name")
            args = o.get("arguments", o.get("parameters", {}))
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {}
            if name in known and isinstance(args, dict):
                calls.append(ToolCall(id=f"call_{step}_t{len(calls)}", name=name, arguments=args))
    return calls


MAX_NUDGES = 2
LOOKS_LIKE_CALL = re.compile(r'^\s*(?:<tool_call>|```(?:json)?\s*)?\{\s*"(?:name|function)"', re.S)


class Agent:
    def __init__(
        self,
        llm: LLMClient,
        tools: list[Tool],
        ctx: ToolContext,
        config: AgentConfig | None = None,
        *,
        approver: Approver | None = None,
        trace: TraceWriter | None = None,
        hooks: Hooks | None = None,
        session_id: str | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.llm = llm
        self.config = config or AgentConfig()
        self.ctx = ctx
        self.session_id = session_id or time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
        if self.config.mode == "readonly":
            tools = [t for t in tools if not t.mutates and not t.executes]
        self.tools = {t.name: t for t in tools}
        self.approver = approver or AutoApprover()
        self.trace = trace or TraceWriter(None, self.session_id)
        self.hooks = hooks or Hooks()
        self.clock = clock
        self.context = ContextManager(
            self.config.context_budget or llm.context_window, threshold=self.config.compress_threshold
        )

    # ------------------------------------------------------------------ tools
    def execute(self, call: ToolCall) -> tuple[str, bool]:
        """Run one tool call; return (result text for the model, ok)."""
        tool = self.tools.get(call.name)
        if tool is None:
            return (f"ERROR: unknown tool {call.name!r}. Available tools: {', '.join(self.tools)}", False)
        if call.raw_arguments is not None:
            return (f"ERROR: arguments for {call.name} were not valid JSON: {call.raw_arguments[:200]!r}", False)
        args = call.arguments
        if tool.mutates and self.config.mode == "ask":
            decision = self.approver.review(tool, args, self.ctx)
            self.trace.event("approval", tool=call.name, approved=decision.approved, feedback=decision.feedback)
            if not decision.approved:
                return (f"REJECTED by the user: {decision.feedback}. Do not retry the same action.", False)
            args = decision.arguments or args
        try:
            out = tool(args, self.ctx)
            ok = True
        except ToolError as e:
            out, ok = f"ERROR: {e}", False
        except Exception as e:  # a bug in a tool must not kill the session
            out, ok = f"ERROR (internal, {type(e).__name__}): {e}", False
        return truncate_output(self.ctx.masker.mask(out)), ok

    def nudge_for(self, content: str) -> tuple[str, str] | None:
        """A reply without tool calls normally ends the session. Two cases from dev traces are not a real end:
        a tool call printed as broken JSON text (llama3.2), and a fix described in prose but never applied."""
        if LOOKS_LIKE_CALL.search(content) or any(f'"{n}"' in content for n in self.tools if n in content[:200]):
            return (
                "malformed_tool_call",
                "Your last message looks like a tool call written as text, but it is not valid JSON and it was "
                "NOT executed. Call the tool through the tool-calling interface with valid JSON arguments.",
            )
        if self.config.mode != "readonly" and not self.ctx.edits and "```" in content:
            return (
                "unapplied_fix",
                "You described a code change but did not apply it — no file has been modified. Use edit_file to "
                "apply the change, then run_tests to verify it. If you believe no change is needed, say so explicitly.",
            )
        return None

    # ------------------------------------------------------------------ loop
    def run(self, task: str) -> AgentResult:
        cfg = self.config
        start = self.clock()
        repo_map = build_repo_map(self.ctx.root, task, max_chars=cfg.repo_map_chars)
        system = build_system_message(cfg.prompt_version, repo_map, cfg.mode)
        messages = [Message(role="system", content=system), Message(role="user", content=self.ctx.masker.mask(task))]
        specs = [t.spec() for t in self.tools.values()]
        self.trace.event(
            "session_start",
            task=task,
            model=self.llm.model,
            prompt_version=cfg.prompt_version,
            mode=cfg.mode,
            sandbox=self.ctx.sandbox.name,
            tools=list(self.tools),
            repo_map=repo_map,
            config={k: v for k, v in cfg.__dict__.items()},
        )
        usage = Usage()
        last_prompt = 0
        n_calls = n_errors = 0
        status: Status = "step_limit"
        final = ""
        nudges = 0
        step = 0
        for step in range(1, cfg.max_steps + 1):
            if self.clock() - start > cfg.max_seconds:
                status = "time_limit"
                break
            if usage.total > cfg.max_tokens:
                status = "token_limit"
                break
            messages, compressed = self.context.fit(messages, self.ctx.edits, list(self.ctx.read_files), last_prompt)
            if compressed:
                self.trace.event(
                    "compression",
                    step=step,
                    messages=len(messages),
                    ledger=next((m.content for m in messages if m.tag == "ledger"), ""),
                )
            t0 = self.clock()
            try:
                resp = self.llm.chat(messages, specs, on_text=self.hooks.on_text)
            except LLMError as e:
                status, final = "llm_error", str(e)
                self.trace.event("llm_error", step=step, error=str(e))
                break
            usage = usage + resp.usage
            last_prompt = resp.usage.prompt_tokens + resp.usage.completion_tokens
            calls = resp.tool_calls
            recovered = False
            if not calls and resp.content:
                calls = recover_text_tool_calls(resp.content, set(self.tools), step)
                recovered = bool(calls)
            self.trace.event(
                "llm",
                step=step,
                content=resp.content,
                tool_calls=[c.model_dump() for c in calls],
                recovered_from_text=recovered,
                usage=resp.usage.model_dump(),
                duration=round(self.clock() - t0, 3),
                prompt_messages=len(messages),
            )
            messages.append(Message(role="assistant", content=resp.content, tool_calls=calls))
            if not calls:
                nudge = self.nudge_for(resp.content) if nudges < MAX_NUDGES else None
                if nudge:
                    nudges += 1
                    self.trace.event("nudge", step=step, reason=nudge[0])
                    messages.append(Message(role="user", content=nudge[1]))
                    continue
                status, final = "done", resp.content
                break
            for call in calls:
                if self.hooks.on_tool:
                    self.hooks.on_tool(call.name, call.arguments)
                t1 = self.clock()
                output, ok = self.execute(call)
                n_calls += 1
                n_errors += 0 if ok else 1
                if self.hooks.on_result:
                    self.hooks.on_result(call.name, output, ok)
                self.trace.event(
                    "tool",
                    step=step,
                    name=call.name,
                    arguments=call.arguments,
                    ok=ok,
                    result=output,
                    duration=round(self.clock() - t1, 3),
                )
                messages.append(Message(role="tool", content=output, tool_call_id=call.id, name=call.name))
        duration = self.clock() - start
        result = AgentResult(
            session_id=self.session_id,
            status=status,
            final_message=final,
            steps=step,
            usage=usage,
            edits=list(self.ctx.edits),
            duration=duration,
            tool_calls=n_calls,
            tool_errors=n_errors,
            compressions=self.context.compressions,
        )
        self.trace.event(
            "session_end",
            status=status,
            final=final,
            steps=step,
            usage=usage.model_dump(),
            edits=[e.__dict__ for e in self.ctx.edits],
            duration=round(duration, 3),
            tool_calls=n_calls,
            tool_errors=n_errors,
        )
        return result
