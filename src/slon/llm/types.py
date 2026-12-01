"""Model-agnostic message / tool-call types shared by every LLM adapter."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, Field

Role = Literal["system", "user", "assistant", "tool"]


class ToolCall(BaseModel):
    id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    # set when the model produced arguments that are not valid JSON
    raw_arguments: str | None = None


class Message(BaseModel):
    role: Role
    content: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)
    tool_call_id: str | None = None
    name: str | None = None  # tool name for role == "tool"
    # slon-internal marker, never sent to providers ("ledger", "compressed", ...)
    tag: str | None = None


class ToolSpec(BaseModel):
    name: str
    description: str
    parameters: dict[str, Any]


class Usage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    estimated: bool = False

    @property
    def total(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    def __add__(self, other: Usage) -> Usage:
        return Usage(
            prompt_tokens=self.prompt_tokens + other.prompt_tokens,
            completion_tokens=self.completion_tokens + other.completion_tokens,
            estimated=self.estimated or other.estimated,
        )


class LLMResponse(BaseModel):
    content: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)
    usage: Usage = Field(default_factory=Usage)
    finish_reason: str | None = None


TextCallback = Callable[[str], None]


class LLMError(RuntimeError):
    """Provider failure after retries (network, 4xx, malformed response)."""


@runtime_checkable
class LLMClient(Protocol):
    """Port: anything that can do one chat turn with tool calling."""

    model: str
    context_window: int

    def chat(
        self,
        messages: list[Message],
        tools: list[ToolSpec],
        *,
        on_text: TextCallback | None = None,
    ) -> LLMResponse: ...


def estimate_tokens(text: str) -> int:
    """chars/4 — good enough for budgeting, no per-model tokenizer needed."""
    return (len(text) + 3) // 4


def messages_tokens(messages: list[Message]) -> int:
    total = 0
    for m in messages:
        total += 4 + estimate_tokens(m.content)
        for tc in m.tool_calls:
            total += estimate_tokens(tc.name) + estimate_tokens(str(tc.arguments))
    return total
