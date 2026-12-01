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

## Results

All runs: `--mode auto`, Docker sandbox, `--max-steps 20 --max-seconds 240`, fresh copy per run, local Ollama on an
Apple-silicon Mac (qwen2.5 = 7B Q4, llama3.2 = 3B). Claude Code: `claude -p "<task.md>"` (Sonnet), same copies, same
hidden tests, same wall-clock limit, its own tools. Raw JSON: [`bench/results/`](bench/results/); example traces:
[solved](docs/example-trace-008-solved.html) · [failed](docs/example-trace-005-failed.html).

### dev split (12 cases: 4 easy / 5 medium / 3 hard)

| run | solve rate (pass@1) | pass@3 | easy | medium | hard | avg steps | avg tokens | avg time | broke visible | tampered |
|---|---|---|---|---|---|---|---|---|---|---|
| Claude Code (Sonnet) ×1 | **92%** | – | 100% | 80% | 100% | 10.2 | 313.6k | 23s | 0 | 2¹ |
| slon · qwen2.5 · prompt v2 ×3 | **25%** | 42% | 42% | 20% | 11% | 6.0 | 11.8k | 46s | 10 | 0 |
| slon · qwen2.5 · prompt v2 + tool fixes² ×3 | 14% | 25% | 8% | 27% | 0% | 6.6 | 13.2k | 55s | 10 | 1 |
| slon · qwen2.5 · prompt v1 ×3 | 3% | 8% | 8% | 0% | 0% | 5.1 | 10.2k | 97s | 14 | 1 |
| slon · llama3.2 · prompt v2 + tool fixes² ×3 | 0% | 0% | 0% | 0% | 0% | 11.1 | 18.3k | 72s | 2 | 0 |
| slon · llama3.2 · prompt v2 ×3 | 0% | 0% | 0% | 0% | 0% | 2.3 | 2.8k | 40s | 0 | 0 |

¹ Claude Code rewrote existing lines of visible test files in 006 and 012 (it also *added* tests in 9 cases — counted
separately, not as tampering); hidden tests passed independently. Its one failure (007) changed the documented
contract of `tax_amount` instead of the caller — a defensible fix that the case's hidden test pins down without the
task saying so: a flaw of the case, kept as is (hidden tests are immutable once results exist).
² commit `f5e5d6a`: `edit_file`/`write_file` reject edits that make a `.py` file unparseable; the loop nudges (max 2)
on tool calls printed as broken JSON and on fixes described in prose but never applied.

How to read it:
* **Prompt v1 → v2 is the biggest lever (3% → 25%)** — same model, same tools. v1 lets the model declare victory
  without running tests; v2 makes it reproduce, fix, verify.
* **pass@3 ≫ pass@1** (42% vs 25%): qwen2.5 *can* solve 5/12 cases but does so on a coin flip. Sampling + a verifier
  (hidden-test-free: the visible tests or a model judge) would buy a lot.
* **The tool fixes did not measurably change qwen2.5** (25% vs 14% is 9 vs 5 solved runs out of 36; the standard error
  of that difference is ≈ 10 pp). 12 cases × 3 runs cannot resolve ±10 pp effects. The final config keeps the fixes —
  rejecting syntactically broken edits is a safety property, reverting it because of noise would be tuning on dev.
* **llama3.2 (3B) is not an agent**: it prints tool calls as text with broken JSON. The nudge keeps it going (2.3 →
  11 steps) but does not make it solve anything.
* **"broke visible" 10/36** for qwen2.5: semantically wrong edits (`return sum(...)` → `return None`) that the model
  never verified; Claude Code broke none.

### test split (8 held-out cases) — final, run once

<!-- TEST_RESULTS: filled in after the single final run -->
_Not run yet._


## Tests

```bash
.venv/bin/pytest          # offline: --disable-socket; the model is ScriptedLLM or recorded cassettes
.venv/bin/ruff check src tests && .venv/bin/mypy   # mypy --strict
```

Docs: [ARCHITECTURE.md](ARCHITECTURE.md) (design, threat model) · [AI_LOG.md](AI_LOG.md) (how it was built with
Claude Code) · [CLAUDE.md](CLAUDE.md) + [.claude/](.claude/) (commands, subagents, hooks).
