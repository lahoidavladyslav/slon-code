"""Build an LLMClient from CLI options / env vars."""

from __future__ import annotations

import os
from pathlib import Path

from slon.llm.cassette import RecordingLLM, ReplayLLM
from slon.llm.ollama import OllamaClient
from slon.llm.openai_compat import OpenAICompatibleClient
from slon.llm.types import LLMClient


def make_client(
    model: str,
    *,
    provider: str = "ollama",
    record: Path | None = None,
    replay: Path | None = None,
    context_window: int | None = None,
    seed: int | None = None,
) -> LLMClient:
    if replay:
        return ReplayLLM(replay, model=model)
    client: LLMClient
    if provider == "ollama":
        client = OllamaClient(
            model,
            base_url=os.environ.get("OLLAMA_HOST", "http://localhost:11434"),
            context_window=context_window or 16384,
            seed=seed,
        )
    elif provider == "openai":
        key = os.environ.get("SLON_API_KEY") or os.environ.get("OPENAI_API_KEY")
        if not key:
            raise SystemExit("provider=openai needs SLON_API_KEY (or OPENAI_API_KEY)")
        client = OpenAICompatibleClient(
            model,
            base_url=os.environ.get("SLON_BASE_URL", "https://api.groq.com/openai/v1"),
            api_key=key,
            context_window=context_window or 32768,
        )
    else:
        raise SystemExit(f"unknown provider {provider!r} (ollama | openai)")
    if record:
        return RecordingLLM(client, record)
    return client
