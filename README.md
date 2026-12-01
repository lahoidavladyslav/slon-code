# slon-code 🐘

A small coding agent for the terminal — **loop + tools + context**, no agent frameworks — plus **SlonBench**, a
20-case benchmark to measure it against real Claude Code.

```
$ slon "test_discount fails, please fix it"
→ run_tests(target=tests/test_price.py)
→ read_file(path=shop/price.py)
→ edit_file(path=shop/price.py, old_string=    return total - total * percent, new_string=…)
→ run_tests()
All tests passed (1 passed).
status done · steps 6 · tokens 10079 in / 425 out · 55s
undo everything: slon undo --session 20261201-123358-cf54e4
```

## Install

```bash
uv venv -p 3.12 && uv pip install -e ".[dev]"      # or: python3.12 -m venv .venv && pip install -e ".[dev]"
ollama pull qwen2.5                                 # 7B, supports tool calling (llama3.2 works too, worse)
slon sandbox build                                  # Docker image for `run` (python:3.12-slim + pytest)
```

Any OpenAI-compatible free tier works as well (Groq, OpenRouter, Google AI Studio):

```bash
export SLON_API_KEY=... SLON_BASE_URL=https://api.groq.com/openai/v1
slon --provider openai -m llama-3.3-70b-versatile "..."
```

## Usage

```bash
slon "fix the failing test in tests/test_cart.py"            # mode ask (default): diff + y/n/e/a for every change
slon --mode readonly "where is the VAT rate computed?"        # inspection only
slon --mode auto "..."                                        # no questions — requires the Docker sandbox
slon -C path/to/project --prompt v1 -m llama3.2 "..."
slon undo                                                     # roll back the last session completely
slon trace                                                    # list sessions
slon trace <session-id>                                       # step-by-step in the terminal
slon trace <session-id> --html                                # standalone HTML timeline
slon --record tests/cassettes/x.jsonl "..."                   # record model traffic; --replay to play it back
```

Limits: `--max-steps 30`, `--max-seconds 900`, total token budget 400k; context compression starts at 70% of the
model window (`--context-budget N` to force it lower).

## Benchmark

```bash
slon bench verify --split dev                                  # hidden tests fail on bug, pass on solution
slon bench run --split dev --model qwen2.5 --prompt v2 --runs 3
slon bench run --split dev --agent claude --runs 1             # real Claude Code, same copies, same hidden tests
slon bench report bench/results/*.json --markdown
```

Each run: fresh copy of `repo/` → agent in `--mode auto` in Docker → visible tests before/after → hidden tests from a
separate directory with `python -I` and their own `conftest.py` (see ARCHITECTURE.md, reward hacking).

<!-- RESULTS -->

## Tests

```bash
.venv/bin/pytest          # offline: --disable-socket; the model is ScriptedLLM or recorded cassettes
.venv/bin/ruff check src tests && .venv/bin/mypy   # mypy --strict
```

Docs: [ARCHITECTURE.md](ARCHITECTURE.md) (design, threat model) · [AI_LOG.md](AI_LOG.md) (how it was built with
Claude Code) · [CLAUDE.md](CLAUDE.md) + [.claude/](.claude/) (commands, subagents, hooks).
