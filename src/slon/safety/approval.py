"""Modes and approvals.

readonly — only non-mutating tools are offered to the model.
ask      — every edit / write / command is shown (coloured diff) and needs y / n / e(dit) / a(ll).
auto     — no questions, but only with the Docker sandbox (or an explicit --allow-local-auto).
"""

from __future__ import annotations

import os
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from rich.console import Console
from rich.syntax import Syntax

from slon.tools.base import Tool, ToolContext, ToolError
from slon.tools.fs import EditFile, EditFileArgs, WriteFile, WriteFileArgs, make_diff

Mode = Literal["readonly", "ask", "auto"]
MODES: tuple[Mode, ...] = ("readonly", "ask", "auto")


@dataclass
class Decision:
    approved: bool
    arguments: dict[str, Any] | None = None  # possibly edited by the user
    feedback: str = ""


class Approver(Protocol):
    def review(self, tool: Tool, arguments: dict[str, Any], ctx: ToolContext) -> Decision: ...


class AutoApprover:
    def review(self, tool: Tool, arguments: dict[str, Any], ctx: ToolContext) -> Decision:
        return Decision(True, arguments)


@dataclass
class ScriptedApprover:
    """For tests: answers from a list ('y', 'n', 'a', or ('e', new_args))."""

    answers: list[Any]
    seen: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    approve_all: bool = False

    def review(self, tool: Tool, arguments: dict[str, Any], ctx: ToolContext) -> Decision:
        self.seen.append((tool.name, arguments))
        if self.approve_all:
            return Decision(True, arguments)
        a = self.answers.pop(0) if self.answers else "n"
        if a == "a":
            self.approve_all = True
            return Decision(True, arguments)
        if isinstance(a, tuple) and a[0] == "e":
            return Decision(True, a[1])
        return Decision(a == "y", arguments, "" if a == "y" else "the user rejected this action")


def proposed_diff(tool: Tool, arguments: dict[str, Any], ctx: ToolContext) -> str:
    if isinstance(tool, EditFile):
        args = EditFileArgs.model_validate(arguments)
        before, after = tool.preview(args, ctx)
        return make_diff(args.path, before, after, n=3)
    if isinstance(tool, WriteFile):
        wargs = WriteFileArgs.model_validate(arguments)
        _path, existing = tool.check(wargs, ctx)
        return (
            make_diff(wargs.path, existing or "", wargs.content, n=3)
            if existing is not None
            else (f"new file {wargs.path}:\n" + wargs.content)
        )
    return f"$ {arguments.get('command', arguments)}"


def _edit_in_editor(text: str, suffix: str) -> str:
    editor = os.environ.get("EDITOR", "vi")
    with tempfile.NamedTemporaryFile("w+", suffix=suffix, delete=False) as f:
        f.write(text)
        name = f.name
    try:
        subprocess.run([editor, name], check=False)
        with open(name) as f:
            return f.read()
    finally:
        os.unlink(name)


class ConsoleApprover:
    def __init__(self, console: Console, ask: Callable[[str], str] = input) -> None:
        self.console = console
        self.ask = ask
        self.approve_all = False

    def review(self, tool: Tool, arguments: dict[str, Any], ctx: ToolContext) -> Decision:
        if self.approve_all:
            return Decision(True, arguments)
        try:
            diff = proposed_diff(tool, arguments, ctx)
        except ToolError:
            # the tool will fail anyway and report the error to the model
            return Decision(True, arguments)
        self.console.rule(f"[bold yellow]{tool.name}")
        self.console.print(Syntax(diff, "diff" if tool.name != "run" else "bash", theme="ansi_dark", word_wrap=True))
        while True:
            answer = self.ask("apply? [y]es / [n]o / [e]dit / [a]ll for this session: ").strip().lower()
            if answer in {"y", "yes"}:
                return Decision(True, arguments)
            if answer in {"n", "no"}:
                why = self.ask("why (sent to the model, optional): ").strip()
                return Decision(False, arguments, why or "the user rejected this action")
            if answer in {"a", "all"}:
                self.approve_all = True
                return Decision(True, arguments)
            if answer in {"e", "edit"}:
                edited = dict(arguments)
                if tool.name == "edit_file":
                    edited["new_string"] = _edit_in_editor(arguments.get("new_string", ""), ".py")
                elif tool.name == "write_file":
                    edited["content"] = _edit_in_editor(arguments.get("content", ""), ".py")
                elif tool.name == "run":
                    edited["command"] = _edit_in_editor(arguments.get("command", ""), ".sh").strip()
                return Decision(True, edited, "the user edited your proposal before applying it")
