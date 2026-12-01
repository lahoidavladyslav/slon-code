---
description: Scaffold a new SlonBench DEV case from a bug description and verify it
argument-hint: <bug description> [easy|medium|hard]
---

Create a new **dev** benchmark case for: $ARGUMENTS

Never create or touch anything under `bench/test/`.

Layout (copy `bench/dev/` existing cases, pick the next free number `NNN_slug`):

```
bench/dev/NNN_slug/
  meta.json        {"id", "difficulty": easy|medium|hard, "split": "dev", "summary"}
  task.md          issue text written like a real user: symptom, maybe a traceback, NO hint where the fix is
  repo/            1–10 files of a small Python project WITH the bug (+ visible tests, they may fail)
  hidden_tests/    test_hidden_*.py — imports from the repo package; fails on the bug, passes on the fix
  solution/        only the files that change, with the fix applied (overlayed over repo/ by `bench verify`)
```

Rules:
- `easy`: one function, explicit traceback. `medium`: the bug is in the interaction of 2–3 files. `hard`: non-obvious (boundary off-by-one, timezone, mutable default, async race, float money).
- hidden tests must check behaviour, not implementation details, and must not be satisfiable by editing tests.
- Then run `.venv/bin/slon bench verify --case bench/dev/NNN_slug` — it must say `hidden FAIL on buggy` and `hidden PASS on solution`. Iterate until it does.
