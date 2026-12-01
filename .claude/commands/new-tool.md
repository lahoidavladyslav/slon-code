---
description: Scaffold a new slon agent tool (schema, implementation, jail test)
argument-hint: <tool_name> [what it does]
---

Create a new agent tool named `$ARGUMENTS` following the existing pattern in `src/slon/tools/`.

1. Read `src/slon/tools/base.py` and one existing tool (`src/slon/tools/fs.py`) to copy the pattern.
2. Add a pydantic `Args` model with a `Field(description=...)` for every argument — the description is what the model sees.
3. Implement the tool as a `Tool` subclass: `name`, `description` (one paragraph, says what it does and what its limits are), `Args`, `run(args, ctx) -> str`.
   - every path argument goes through `ctx.jail.resolve(...)`;
   - errors are raised as `ToolError` with an actionable message for the model;
   - output goes through `truncate_output(...)`.
4. Register it in `default_tools()` in `src/slon/tools/__init__.py` and decide whether it is allowed in `readonly` mode (`mutates = True/False`).
5. Tests in `tests/unit/test_tool_<name>.py`:
   - happy path;
   - **jail attacks**: `../../etc/passwd`, absolute path `/etc/passwd`, symlink inside the project pointing outside, path named `..`;
   - output truncation.
6. Run `.venv/bin/pytest tests/unit/test_tool_<name>.py`, ruff and mypy.
7. Finally launch the `security-reviewer` subagent on the new files and fix what it finds.
