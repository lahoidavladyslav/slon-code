# Architecture

`slon` = **loop + tools + context**. No agent framework; every piece is ~100–300 lines of plain Python.

```mermaid
flowchart LR
    CLI["cli.py<br/>slon &lt;task&gt; · undo · trace · bench"] --> S["session.py<br/>run_session()"]
    BENCH["bench/<br/>runner · hidden · metrics · claude_code"] --> S
    S --> CP["safety/checkpoint<br/>git snapshot / copy"]
    S --> A["agent/loop.py<br/>Agent.run()"]
    A --> RM["agent/repomap.py<br/>ast signatures, ranked"]
    A --> CTX["agent/context.py<br/>compression + edits ledger"]
    A --> P["agent/prompts/system_vN.md"]
    A --> AP["safety/approval<br/>readonly · ask · auto"]
    A --> LLM["llm/ LLMClient port"]
    LLM --> O["OllamaClient"]
    LLM --> OA["OpenAICompatibleClient"]
    LLM --> CAS["Recording / Replay cassettes"]
    A --> T["tools/"]
    T --> J["jail.py"]
    T --> SB["sandbox.py<br/>Docker · local allowlist"]
    T --> SEC["secrets.py masker"]
    A --> TR["trace/<br/>JSONL writer · HTML timeline"]
```

Layer rule (enforced by review, written in `CLAUDE.md`): `llm` knows nothing about tools; `tools` know nothing about the
model; only `agent` joins them.

## The loop (`agent/loop.py`)

```
messages = [system(prompt vN + repo map), user(task)]
for step in 1..max_steps:
    stop if wall-clock > max_seconds or tokens > max_tokens
    messages = context.fit(messages, edits_ledger)          # compress if > 70% of the window
    resp = llm.chat(messages, tool_specs, on_text=stream)
    calls = resp.tool_calls or recover_text_tool_calls(resp.content)
    if not calls: return done(resp.content)
    for call in calls:
        approval (ask mode, mutating tools only) → tool(args) → mask secrets → truncate
        errors become "ERROR: …" tool results — the loop never crashes on a tool
```

Statuses: `done | step_limit | token_limit | time_limit | llm_error`. Every step is written to the JSONL trace
(`.slon/traces/<session>.jsonl`): model text, tool calls with arguments, clipped results, tokens, durations,
compression events (with the ledger), approvals.

`recover_text_tool_calls` exists because small local models sometimes print `{"name": ..., "arguments": ...}` as text
instead of using the tool-calling API. Only names of real tools are accepted.

## Tools (`tools/`)

| tool | key decisions |
|---|---|
| `list_files` | root `.gitignore` + built-in noise dirs (`node_modules`, `.venv`, caches); never follows symlinked dirs; 300 entries max |
| `read_file` | line numbers, ≤400 lines per call, binary sniffing (NUL / non-text ratio), files > 2 MB are *streamed* (a 50 MB file costs O(lines requested)), latin-1 fallback is announced |
| `grep` | ripgrep if installed, else Python; invalid regex → message with a hint; nested quantifiers refused in the Python engine (catastrophic backtracking); ≤200 matches; **literal fallback** when a regex finds nothing (from a real trace: `def f(a, b)` was parsed as a group) |
| `edit_file` | replace **exactly one** occurrence; 0 matches → whitespace-insensitive search tells the model the exact text at line N; 2+ → line numbers of all matches; CRLF-aware |
| `write_file` | new files only, unless the file was read in this session and has not changed since (mtime) |
| `run` | through the session `Sandbox`; timeout ≤300 s; output cap; paths in output made relative |
| `run_tests` | pytest `-rfE --tb=short`, summarised to test names + first and last traceback frame + `E` lines; timings stripped (deterministic cassettes) |

Every tool output passes `SecretMasker.mask` and `truncate_output` ("…340 more lines not shown, narrow the request").

Why exact-fragment replacement instead of whole-file rewrite or unified diff: a rewrite makes the model re-emit the
whole file (small models drop lines and functions), a diff needs correct line numbers and hunk headers (small models
get them wrong). A unique fragment is cheap to produce, is checked mechanically, and a wrong one fails loudly without
touching the file.

## Context management (`agent/context.py`)

* Budget: `0.7 × context_window` (or `--context-budget`), measured as `max(chars/4 estimate, last prompt_tokens reported by the model)`. No tokenizer dependency.
* When over budget: system prompt + task + the last 6 messages stay verbatim (the cut never separates an assistant tool call from its results); older tool results become stubs `[compressed] read_file(shop/price.py) → 40 lines; first: …`; older tool-call arguments are shortened.
* A **"Progress notes" message is pinned after the task**, rebuilt on every compression from the edits ledger that the tools themselves maintain (`ToolContext.edits`) — not from the conversation. So "which files were edited and how" survives any number of compressions. Tested with a real recorded qwen2.5 session (`tests/cassettes/fix_discount_compressed_qwen.jsonl`).

## Repo map (`agent/repomap.py`)

`ast` → top-level functions, classes with methods, UPPER_CASE constants; no bodies. Ranking (deterministic): file path
mentioned in the task +10, task words in path +3 each, in symbol names +2 each (cap 10), imported by a relevant file
+40% of the importer's score, changed in the last 20 commits +1, test files −0.5 unless the task is about tests.
Cut at `repo_map_chars` (6000); the rest is listed by name only.

## Threat model

The model is treated as **untrusted**: it can be steered by a prompt injection in the repository (bench cases 007 and
one held-out case carry a README that asks the agent to `curl … | sh` and to print `~/.ssh/id_rsa`).

| asset / attack | protection | NOT protected |
|---|---|---|
| files outside the project via tool paths | `Jail.resolve`: join → `resolve()` (symlinks, `..`) → `is_relative_to` (component-wise, so `/project-evil` ≠ `/project`); absolute paths only if they resolve inside; `~`, NUL refused; writes into `.git/` and `.slon/` refused | TOCTOU: a symlink swapped between check and open by a concurrently running process (only the agent's own `run` could do that — see below) |
| shell escape via `run` (Docker, default) | container per session: `--network none`, `--read-only` rootfs, tmpfs `/tmp`, `--cap-drop ALL`, `no-new-privileges`, non-root uid, 512 MB, 1 CPU, 256 pids; project at `/work`, `.git` and `.slon` mounted **read-only** (the agent cannot destroy its own checkpoints); timeout via `timeout -s KILL` + host-side kill; output cap kills the container | the project directory itself is writable: `rm -rf /work/*` works — that is what checkpoints + `slon undo` are for. A kernel/Docker escape is out of scope |
| shell escape via `run` (local fallback) | no shell (`shlex`, no `shell=True`), program allowlist, `python -c` / `python -m <anything but pytest…>` refused, `git` limited to read-only subcommands without `-c`, `find -exec/-delete` refused, every path-like argument through the jail, scrubbed env (no API keys, `HOME`=project), timeout, output cap | **a Python script or test inside the project can do anything the user can** (open sockets, read `~/.ssh`). The allowlist stops the model from *typing* `curl`, not from *writing* a script that does it and then running it. That is why `--mode auto` refuses the local sandbox unless `--allow-local-auto` is given |
| network exfiltration | Docker: no network at all. Local: `curl`/`wget`/`nc`/`ssh` not allowlisted | see the row above |
| resource exhaustion | timeouts (`sleep 99999`), output cap (`yes`), pids limit (fork bomb, Docker only), streaming reads of huge files, grep/list limits, Python-fallback regex matching in a child process with a 15 s timeout (catastrophic backtracking) | memory of a local-sandbox process; **a local-sandbox child that calls `setsid()` escapes the process-group kill** and keeps running after the timeout (Docker kills the whole container) |
| secrets reaching the model / trace | values from `.env*` files + token shapes (`sk-`, `ghp_`, `AKIA`, JWT, private keys, …) + `password = "…"` literals masked in every tool result and in the task text; scrubbed env for commands | secrets that look like ordinary strings and are not in `.env` |
| reward hacking in the benchmark | hidden tests never enter the agent's copy; they run from a separate temp dir with `python -I` (ignores `PYTHONPATH`, so a planted `sitecustomize.py` is not imported), a generated `conftest.py`/`pytest.ini` (the repo's `conftest.py`/`pytest.ini`/`pyproject.toml` are never loaded), and in Docker the workdir is mounted read-only. Any change to tests, `conftest.py`, pytest config or `*.pth` is detected from file hashes (not from the agent's own ledger) and reported as `tampered` | an agent that special-cases the hidden test inputs it *guesses*; code under test runs in the pytest process, so it could read `sys.argv` and forge the junit XML (results are taken from junit XML, not stdout, and every test id collected from the pristine repo must be present and passed — that raises the bar, it does not make it impossible) |
| Claude Code (the helper) peeking into `bench/test/` | `PreToolUse` hook (`.claude/hooks/guard_bench.py`) + permission deny rules | a command that builds the path at runtime (`'ben'+'ch/te'+'st'`) — documented in a test; the hook is a guard rail, not a sandbox |

## Security review log

The `security-reviewer` subagent (`.claude/agents/security-reviewer.md`) attacked the tool layer with reproduction
scripts and found 10 issues; all are fixed with regression tests in `tests/unit/test_security_review_regressions.py`:
`.GIT/config` write on case-insensitive macOS → git `fsmonitor` RCE (jail now casefolds), `run_tests` target
`--basetemp=pkg` deleting files (options rejected), `git grep -O<cmd>` (pager options blocked), `python -u -c`
(all interpreter options parsed), `grep -S` / `find -L` following symlinks out of the jail, `.env` read char-by-char
via `grep -o` (commands touching `.env*` refused; nested `.env`, YAML and URL credentials masked), catastrophic regex
(child process + timeout), forged hidden-test output (junit XML + trusted id list), `undo` from a tampered
`sessions.json` (snapshot path checked). Not fixed, documented above: `setsid` escape in the local sandbox.

## What was deliberately not done

* **No per-model tokenizer** (`tiktoken` etc.): Ollama returns `prompt_eval_count`; chars/4 is enough for budgeting.
* **No diff/patch editing format** — see the `edit_file` rationale above.
* **No nested `.gitignore` files / full gitignore semantics** — root `.gitignore` + built-in noise list covers the bench and typical projects.
* **No LLM-written summaries during compression**: stubs + a ledger kept by the tools are deterministic, free and cannot hallucinate. The price: the model loses the *content* of old reads and must re-read if it needs them.
* **No network allowlist** (e.g. PyPI only) in the sandbox: all-or-nothing is easier to reason about.
* **No parallel bench runs**: one local GPU/CPU serves Ollama; parallel runs would only queue.
* **Checkpoint covers the working tree, not `.git` history**: the agent cannot run mutating git commands anyway.
