from __future__ import annotations

import json

import httpx
import pytest

from slon.llm.http import with_retries
from slon.llm.ollama import OllamaClient
from slon.llm.openai_compat import OpenAICompatibleClient
from slon.llm.types import LLMError, Message, ToolSpec

TOOLS = [ToolSpec(name="read_file", description="read", parameters={"type": "object", "properties": {}})]


def ollama_stream(*chunks: dict[str, object]) -> bytes:
    return b"\n".join(json.dumps(c).encode() for c in chunks)


def test_ollama_streams_text_and_parses_tool_calls() -> None:
    seen: list[dict[str, object]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(json.loads(req.content))
        body = ollama_stream(
            {"message": {"content": "Let me "}, "done": False},
            {"message": {"content": "look."}, "done": False},
            {
                "message": {
                    "content": "",
                    "tool_calls": [{"function": {"name": "read_file", "arguments": {"path": "a.py"}}}],
                },
                "done": True,
                "done_reason": "stop",
                "prompt_eval_count": 120,
                "eval_count": 15,
            },
        )
        return httpx.Response(200, content=body)

    client = OllamaClient("qwen2.5", transport=httpx.MockTransport(handler))
    streamed: list[str] = []
    resp = client.chat([Message(role="user", content="hi")], TOOLS, on_text=streamed.append)
    assert streamed == ["Let me ", "look."]
    assert resp.content == "Let me look."
    assert resp.tool_calls[0].name == "read_file"
    assert resp.tool_calls[0].arguments == {"path": "a.py"}
    assert resp.usage.prompt_tokens == 120 and resp.usage.completion_tokens == 15
    assert seen[0]["tools"][0]["function"]["name"] == "read_file"  # type: ignore[index]


def test_ollama_string_arguments_are_decoded() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=ollama_stream(
                {
                    "message": {
                        "content": "",
                        "tool_calls": [{"function": {"name": "grep", "arguments": '{"pattern": "x"}'}}],
                    },
                    "done": True,
                }
            ),
        )

    resp = OllamaClient("m", transport=httpx.MockTransport(handler)).chat([], TOOLS)
    assert resp.tool_calls[0].arguments == {"pattern": "x"}


def test_retries_on_429_then_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"n": 0}
    monkeypatch.setattr("time.sleep", lambda s: None)

    def handler(req: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] < 3:
            return httpx.Response(429 if calls["n"] == 1 else 503, headers={"retry-after": "0"})
        return httpx.Response(200, content=ollama_stream({"message": {"content": "ok"}, "done": True}))

    resp = OllamaClient("m", transport=httpx.MockTransport(handler)).chat([], [])
    assert resp.content == "ok"
    assert calls["n"] == 3


def test_no_retry_on_400() -> None:
    calls = {"n": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(400, json={"error": "bad model"})

    with pytest.raises(LLMError, match="HTTP 400"):
        OllamaClient("m", transport=httpx.MockTransport(handler)).chat([], [])
    assert calls["n"] == 1


def test_with_retries_gives_up() -> None:
    from slon.llm.http import RetryableStatus

    def boom() -> None:
        raise RetryableStatus(500, None)

    with pytest.raises(LLMError, match="giving up after 3"):
        with_retries(boom, attempts=3, sleep=lambda s: None)


def test_openai_compatible_accumulates_tool_call_fragments() -> None:
    def sse(obj: dict[str, object]) -> str:
        return "data: " + json.dumps(obj) + "\n\n"

    body = (
        sse({"choices": [{"delta": {"content": "Hm"}}]})
        + sse(
            {
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [
                                {"index": 0, "id": "call_1", "function": {"name": "read_", "arguments": '{"pa'}}
                            ]
                        }
                    }
                ]
            }
        )
        + sse(
            {
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [{"index": 0, "function": {"name": "file", "arguments": 'th": "x.py"}'}}]
                        },
                        "finish_reason": "tool_calls",
                    }
                ]
            }
        )
        + sse({"choices": [], "usage": {"prompt_tokens": 50, "completion_tokens": 7}})
        + "data: [DONE]\n\n"
    )

    def handler(req: httpx.Request) -> httpx.Response:
        assert req.headers["authorization"] == "Bearer k"
        sent = json.loads(req.content)
        assert sent["messages"][1]["tool_call_id"] == "t1"
        return httpx.Response(200, content=body.encode())

    client = OpenAICompatibleClient(
        "llama", base_url="https://x/v1", api_key="k", transport=httpx.MockTransport(handler)
    )
    msgs = [Message(role="user", content="fix"), Message(role="tool", content="r", tool_call_id="t1", name="read_file")]
    resp = client.chat(msgs, TOOLS)
    assert resp.content == "Hm"
    assert resp.tool_calls[0].id == "call_1"
    assert resp.tool_calls[0].name == "read_file"
    assert resp.tool_calls[0].arguments == {"path": "x.py"}
    assert resp.usage.prompt_tokens == 50
