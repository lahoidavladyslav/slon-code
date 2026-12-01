# slon-code — rules for Claude Code

`slon` is a terminal coding agent: **loop + tools + context**, nothing else.
Python 3.12, httpx, pydantic v2, rich. Tests: pytest (no network, no Ollama). Lint: ruff, mypy --strict.

## Layers (imports only point downwards)

```
cli            -> agent, bench, trace, safety, llm, tools
bench          -> agent, llm, tools, safety
agent          -> llm, tools, safety, trace
trace          -> (stdlib, pydantic only)
safety         -> tools.jail
tools          -> tools.jail, tools.secrets   (never llm/agent)
llm            -> (httpx, pydantic only)      (never tools/agent)
```

## Hard rules

1. **No agent frameworks.** LangChain, LangGraph, smolagents, aider, OpenHands, llama-index — forbidden. Also no `tiktoken`: token counts come from the model response, otherwise `chars / 4`.
2. **Tools never do I/O outside the jail.** Every path goes through `Jail.resolve()` (join → `resolve()` → `is_relative_to`). Never `str(path).startswith(...)`, never `Path(root) / user_path` without resolving afterwards.
3. **No `shell=True`.** Commands are parsed with `shlex` and run through a `Sandbox` (Docker without network, or the local allowlist), always with a timeout and an output cap.
4. **`edit_file` = replace exactly one occurrence.** 0 or 2+ matches is an error returned to the model. Never rewrite a whole file in `edit_file`.
5. **Tool errors go back to the model** as a tool result (`ToolError`); they never crash the loop.
6. **Everything a tool returns passes `mask_secrets()`** before it reaches the model or the trace.
7. **Tests never call a real model.** Use `ScriptedLLM` or cassettes (`tests/cassettes/*.jsonl`, `ReplayLLM`). `pytest` runs with `--disable-socket`.
8. **Never modify `bench/*/hidden_tests/`** of an existing case, and **never read anything under `bench/test/`** — prompts and agent logic are tuned on `bench/dev` only. A PreToolUse hook enforces this.
9. The system prompt lives in `src/slon/agent/prompts/system_vN.md`. Changing behaviour = new file + new version, never an in-place edit of a version that has bench results.

## Commands

```bash
.venv/bin/pytest                       # all tests, offline
.venv/bin/ruff check src tests && .venv/bin/mypy
.venv/bin/slon bench verify --split dev
.venv/bin/slon bench run --split dev --model qwen2.5 --runs 3
```

## Custom commands / agents

- `/new-tool <name>` — scaffold an agent tool (schema, impl, jail test).
- `/bench-case <bug description>` — scaffold a dev benchmark case and verify it.
- `security-reviewer` subagent — run it on every new/changed tool or sandbox change.
- `test-writer` subagent — writes cassette/scripted tests for agent-loop behaviour.
