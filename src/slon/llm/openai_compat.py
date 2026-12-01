"""OpenAI-compatible /chat/completions adapter (Groq, OpenRouter, AI Studio, vLLM, ...)."""

from __future__ import annotations

import json
from typing import Any

import httpx

from slon.llm.http import raise_for_status, with_retries
from slon.llm.ollama import to_tool_schema
from slon.llm.types import (
    LLMError,
    LLMResponse,
    Message,
    TextCallback,
    ToolCall,
    ToolSpec,
    Usage,
    estimate_tokens,
)


def to_openai_messages(messages: list[Message]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for m in messages:
        d: dict[str, Any] = {"role": m.role, "content": m.content}
        if m.tool_calls:
            d["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {"name": tc.name, "arguments": json.dumps(tc.arguments)},
                }
                for tc in m.tool_calls
            ]
            if not m.content:
                d["content"] = None
        if m.role == "tool":
            d["tool_call_id"] = m.tool_call_id
        out.append(d)
    return out


class OpenAICompatibleClient:
    def __init__(
        self,
        model: str,
        *,
        base_url: str,
        api_key: str,
        context_window: int = 32768,
        temperature: float = 0.2,
        timeout: float = 120.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.model = model
        self.context_window = context_window
        self.temperature = temperature
        self._http = httpx.Client(
            base_url=base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=httpx.Timeout(timeout, connect=10.0),
            transport=transport,
        )

    def chat(
        self,
        messages: list[Message],
        tools: list[ToolSpec],
        *,
        on_text: TextCallback | None = None,
    ) -> LLMResponse:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": to_openai_messages(messages),
            "temperature": self.temperature,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if tools:
            payload["tools"] = to_tool_schema(tools)

        def call() -> LLMResponse:
            text: list[str] = []
            partial: dict[int, dict[str, str]] = {}
            usage: Usage | None = None
            finish: str | None = None
            with self._http.stream("POST", "/chat/completions", json=payload) as resp:
                raise_for_status(resp)
                for line in resp.iter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    chunk = json.loads(data)
                    if chunk.get("usage"):
                        u = chunk["usage"]
                        usage = Usage(
                            prompt_tokens=int(u.get("prompt_tokens", 0)),
                            completion_tokens=int(u.get("completion_tokens", 0)),
                        )
                    for choice in chunk.get("choices", []):
                        delta = choice.get("delta") or {}
                        if delta.get("content"):
                            text.append(delta["content"])
                            if on_text:
                                on_text(delta["content"])
                        for tc in delta.get("tool_calls") or []:
                            slot = partial.setdefault(int(tc.get("index", 0)), {"id": "", "name": "", "args": ""})
                            slot["id"] = tc.get("id") or slot["id"]
                            fn = tc.get("function") or {}
                            slot["name"] += fn.get("name") or ""
                            slot["args"] += fn.get("arguments") or ""
                        finish = choice.get("finish_reason") or finish
            calls: list[ToolCall] = []
            for idx in sorted(partial):
                slot = partial[idx]
                raw = slot["args"]
                try:
                    args = json.loads(raw) if raw else {}
                    raw_out = None
                except json.JSONDecodeError:
                    args, raw_out = {}, raw
                calls.append(
                    ToolCall(
                        id=slot["id"] or f"call_{idx}",
                        name=slot["name"],
                        arguments=args if isinstance(args, dict) else {},
                        raw_arguments=raw_out,
                    )
                )
            content = "".join(text)
            if usage is None:
                prompt = sum(estimate_tokens(m.content) for m in messages)
                usage = Usage(prompt_tokens=prompt, completion_tokens=estimate_tokens(content), estimated=True)
            return LLMResponse(content=content, tool_calls=calls, usage=usage, finish_reason=finish)

        try:
            return with_retries(call)
        except httpx.HTTPError as e:
            raise LLMError(f"transport error: {e}") from e
