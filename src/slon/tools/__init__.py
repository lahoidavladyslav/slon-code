"""Agent tools. `default_tools()` is the registry used by the agent loop."""

from slon.tools.base import Tool, ToolContext, ToolError, truncate_output
from slon.tools.fs import EditFile, ListFiles, ReadFile, WriteFile
from slon.tools.search import Grep
from slon.tools.shell import Run, RunTests


def default_tools(*, use_rg: bool | None = None) -> list[Tool]:
    return [
        ListFiles(),
        ReadFile(),
        Grep(use_rg=use_rg),
        EditFile(),
        WriteFile(),
        Run(),
        RunTests(),
    ]


__all__ = ["Tool", "ToolContext", "ToolError", "default_tools", "truncate_output"]
