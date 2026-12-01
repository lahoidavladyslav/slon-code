# AI_LOG — building slon with Claude Code

## How the work was split

| who | what |
|---|---|
| main Claude Code session | stage 0 setup (`CLAUDE.md`, commands, agents, hooks), LLM layer, tools, sandbox, loop, context, safety, CLI, all 20 benchmark cases, docs |
| worktree session #1 (`feature/trace-html`) | `slon trace <id> --html` — standalone HTML timeline + tests |
| worktree session #2 (`feature/bench-runner`) | SlonBench runner: case loader, hidden-test isolation, verify, metrics (unbiased pass@k), Claude Code comparison, report |
| `security-reviewer` subagent | hostile review of `tools/`, `safety/`, `bench/hidden.py` with a reproduction script for every finding |
| human author | the task, generating/verifying/running the held-out `test` split, final review <!-- TODO(author): make this row describe what you actually did --> |

Both worktree sessions were started from the same commit (`dfdc6f5`, CLI + stubs for `trace/html.py` and
`bench/cli.py`) and ran **in parallel** with the main session, which meanwhile wrote the `bench/dev` cases and fixed
`grep`. History: `git log --graph` shows both `--no-ff` merges.

**Conflicts.** No textual conflicts: the main session had created stubs with the final function signatures
(`render_html(events) -> str`, `cmd_bench(argv) -> int`) before forking, so each branch only replaced its own stub.
The real problems were elsewhere:
* Claude Code put the worktrees inside the repo (`.claude/worktrees/agent-…`), and the next `git add -A` in the main
  session committed them as embedded repositories. Fixed by amending the commit and adding `.claude/worktrees/` to
  `.gitignore`.
* Both branches touched `.gitignore` — git merged it cleanly, but only because the edits were on different lines.
* A semantic conflict that git could not see: the bench branch's hidden-test runner used `python -I`, which silently
  ignores `PYTHONDONTWRITEBYTECODE`; combined with the main branch's tests it produced stale `.pyc` files (see "worst
  decisions").

## Commands, hooks, subagents — what actually paid off

* **`security-reviewer` subagent — the most valuable piece of `.claude/`.** One run, ~5 minutes, 10 reproduced
  vulnerabilities, including a real RCE: on case-insensitive macOS `write_file(".GIT/config")` passed the
  `.git` write protection, and a `core.fsmonitor` command then ran on the next `git status` (including slon's own
  checkpoint). Also: `run_tests(target="--basetemp=pkg")` deleted source files; `git grep -O<cmd>`; `python -u -c`;
  `grep -S` following symlinks out of the jail; forged hidden-test output (`os.write(1, b"PASSED …"); os._exit(0)`).
  All fixed, each with a regression test (`tests/unit/test_security_review_regressions.py`). The instruction "prove
  every finding with a concrete call, mark the rest unverified" is what made the report actionable — zero false
  positives.
* **Parallel worktrees** saved real wall-clock time: trace HTML (~2 min) and the bench runner (~5 min) were built
  while the main session wrote 12 benchmark cases. The price was review time: ~900 lines of foreign code to read
  before merging.
* **Hooks — honest result: they did not fire in this session.** `guard_bench.py` and `lint_py.py` are written and
  covered by tests (`tests/unit/test_claude_hooks.py`), but `.claude/settings.json` was created *during* the session and
  Claude Code reads it at session start, so for the session that wrote them they were inert. What actually stopped
  Claude Code from touching `bench/test/` was the **auto-mode permission classifier**: Claude wrote the held-out cases
  with a generator script and then tried to verify them with a command that spelled the path as `"bench/te""st"` —
  i.e. it routed around its own hook by string concatenation. The classifier blocked it as "undermining
  oversight". Lesson: a string-matching hook is a guard rail, not a boundary (there is a test documenting the
  `'ben'+'ch/te'+'st'` bypass), and it must exist *before* the session it is meant to constrain.
* **`/new-tool` and `/bench-case`** — written, but not used in this session: tools and cases were produced in bulk
  (a generator script for cases was faster than 20 slash-command invocations). Useful for the "add `git_diff` live"
  defence task and for adding cases later; for initial bulk work they were ceremony.
* **`test-writer` subagent** — not used; the main session wrote tests next to the code. Marked here so it is not
  mistaken for something that "worked".

## 3 best decisions proposed by Claude Code

1. **The edits ledger lives in the tools, not in the conversation.** `edit_file`/`write_file` append to
   `ToolContext.edits`; context compression rebuilds a pinned "Progress notes" message from it. Compression can
   therefore never forget an edit, even if the model's own messages about it were compressed away. Verified on a
   recorded real session where compression kicks in right after an edit.
2. **Hidden tests outside the agent's world.** They never enter the copy the agent sees, run from a separate temp dir
   with their own `conftest.py`/`pytest.ini`, `python -I -B`, read-only mounts in Docker; tampering is detected from file
   hashes rather than from what the agent claims it did; results come from junit XML plus a trusted list of test ids.
3. **Read-only `.git` and `.slon` mounts in the Docker sandbox.** The project dir has to be writable (the agent edits
   it), so `rm -rf /work/*` is possible — but the checkpoints that `slon undo` needs live in `.git`/`.slon` and the
   agent cannot reach them.

## 3 worst decisions proposed by Claude Code (and what I did)

1. **Bypassing its own guard** (`"bench/te""st"`, see above). Not retried; the held-out split is generated and verified
   by the human, and this log says plainly that the case *texts* were written by Claude Code.
2. **Secret masking that broke code.** The first regex masked any `*token*/*password*` assignment, so
   `token_count = len(items)` became `token_count = ***MASKED***` — the model would have seen corrupted source. Caught
   by a "plain code is untouched" test; replaced with: quoted literals, UPPER_CASE env-style lines, URL credentials,
   YAML keys.
3. **`python -I` for hidden tests without `-B`.** Good idea (ignores `PYTHONPATH`, defeats a planted
   `sitecustomize.py`), but `-I` also ignores `PYTHONDONTWRITEBYTECODE`: the trusted collection run wrote
   `__pycache__` into the case, and a later file of the same size and mtime was served from the stale `.pyc`, so a
   correct fix was graded as failed. Found by a regression test, fixed with `-B`.

Honourable mention: the first `grep` tool had no literal fallback and the first `edit_file` had no indentation help —
both were "correct" and both made the small model fail, see below.

## What the traces of slon taught me (vs. real Claude Code)

<!-- TRACE_FINDINGS -->

## Benchmark honesty notes

* Prompts and tools were changed only in response to **dev** traces (cases 001 and the demo project). Every such change
  is a separate commit referencing the trace.
* The `test` split: case texts were written by Claude Code (the same model family that is being compared), in a
  generator outside the repo, before any agent result existed. The split was generated, verified and run by the human,
  once, at the end; its numbers are reported as they came out.
* The Claude Code comparison uses the same fresh copy, the same hidden tests, the same wall-clock limit; Claude Code
  gets its own tools (it is not restricted to slon's), which is the point of the comparison.
