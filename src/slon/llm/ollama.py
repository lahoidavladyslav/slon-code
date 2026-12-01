"""Ollama /api/chat adapter with streaming and native tool calling."""

from __future__ import annotations

import json
from typing import Any

import httpx

from slon.llm.http import raise_for_status, with_retries
from slon.llm.types import (
    LLMError,
    LLMResponse,
    Message,
    TextCallback,
    ToolCall,
    ToolSpec,
    Usage,
)


def to_ollama_messages(messages: list[Message]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for m in messages:
        d: dict[str, Any] = {"role": m.role, "content": m.content}
        if m.tool_calls:
            d["tool_calls"] = [{"function": {"name": tc.name, "arguments": tc.arguments}} for tc in m.tool_calls]
        if m.role == "tool" and m.name:
            d["tool_name"] = m.name
        out.append(d)
    return out


def to_tool_schema(tools: list[ToolSpec]) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {"name": t.name, "description": t.description, "parameters": t.parameters},
        }
        for t in tools
    ]


class OllamaClient:
    def __init__(
        self,
        model: str = "qwen2.5",
        *,
        base_url: str = "http://localhost:11434",
        context_window: int = 16384,
        temperature: float = 0.2,
        seed: int | None = None,
        timeout: float = 300.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.model = model
        self.context_window = context_window
        self.temperature = temperature
        self.seed = seed
        self._http = httpx.Client(
            base_url=base_url,
            timeout=httpx.Timeout(timeout, connect=5.0),
            transport=transport,
        )
        self._step = 0

    def chat(
        self,
        messages: list[Message],
        tools: list[ToolSpec],
        *,
        on_text: TextCallback | None = None,
    ) -> LLMResponse:
        options: dict[str, Any] = {"temperature": self.temperature, "num_ctx": self.context_window}
        if self.seed is not None:
            options["seed"] = self.seed
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": to_ollama_messages(messages),
            "tools": to_tool_schema(tools),
            "stream": True,
            "options": options,
        }
        self._step += 1
        step = self._step

        def call() -> LLMResponse:
            text: list[str] = []
            calls: list[ToolCall] = []
            usage = Usage()
            done_reason: str | None = None
            with self._http.stream("POST", "/api/chat", json=payload) as resp:
                raise_for_status(resp)
                for line in resp.iter_lines():
                    if not line.strip():
                        continue
                    chunk = json.loads(line)
                    if "error" in chunk:
                        raise LLMError(f"ollama: {chunk['error']}")
                    msg = chunk.get("message") or {}
                    piece = msg.get("content") or ""
                    if piece:
                        text.append(piece)
                        if on_text:
                            on_text(piece)
                    for raw in msg.get("tool_calls") or []:
                        fn = raw.get("function", {})
                        args = fn.get("arguments", {})
                        raw_args = None
                        if isinstance(args, str):
                            raw_args = args
                            try:
                                args = json.loads(args)
                            except json.JSONDecodeError:
                                args = {}
                        calls.append(
                            ToolCall(
                                id=f"call_{step}_{len(calls)}",
                                name=fn.get("name", ""),
                                arguments=args if isinstance(args, dict) else {},
                                raw_arguments=raw_args,
                            )
                        )
                    if chunk.get("done"):
                        done_reason = chunk.get("done_reason")
                        usage = Usage(
                            prompt_tokens=int(chunk.get("prompt_eval_count", 0)),
                            completion_tokens=int(chunk.get("eval_count", 0)),
                        )
            return LLMResponse(content="".join(text), tool_calls=calls, usage=usage, finish_reason=done_reason)

        try:
            return with_retries(call)
        except httpx.HTTPError as e:
            raise LLMError(f"ollama transport error: {e}") from e
