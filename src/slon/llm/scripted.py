"""ScriptedLLM: a fake model for unit tests — returns pre-baked responses, records requests."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from slon.llm.types import LLMResponse, Message, TextCallback, ToolCall, ToolSpec, Usage

Step = LLMResponse | Callable[[list[Message]], LLMResponse]


def call(name: str, _id: str | None = None, **arguments: Any) -> ToolCall:
    return ToolCall(id=_id or f"c_{name}_{abs(hash(str(arguments))) % 10_000}", name=name, arguments=arguments)


def say(text: str = "", *calls: ToolCall, prompt_tokens: int = 100, completion_tokens: int = 20) -> LLMResponse:
    return LLMResponse(
        content=text,
        tool_calls=list(calls),
        usage=Usage(prompt_tokens=prompt_tokens, completion_tokens=completion_tokens),
    )


class ScriptedLLM:
    def __init__(self, steps: Sequence[Step], *, model: str = "scripted", context_window: int = 16384) -> None:
        self.steps = list(steps)
        self.model = model
        self.context_window = context_window
        self.requests: list[list[Message]] = []
        self.tools_seen: list[list[str]] = []

    def chat(
        self,
        messages: list[Message],
        tools: list[ToolSpec],
        *,
        on_text: TextCallback | None = None,
    ) -> LLMResponse:
        self.requests.append([m.model_copy(deep=True) for m in messages])
        self.tools_seen.append([t.name for t in tools])
        if not self.steps:
            return say("I have nothing more to do.")
        step = self.steps.pop(0)
        resp = step(messages) if callable(step) else step
        if on_text and resp.content:
            on_text(resp.content)
        return resp
