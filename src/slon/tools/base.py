"""Tool contract: pydantic args schema + description for the model + run()."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar

from pydantic import BaseModel, ValidationError

from slon.llm.types import ToolSpec
from slon.tools.jail import Jail, JailError
from slon.tools.secrets import SecretMasker

if TYPE_CHECKING:
    from slon.tools.sandbox import Sandbox

MAX_OUTPUT_LINES = 250
MAX_OUTPUT_CHARS = 16_000


class ToolError(Exception):
    """An error the model should see and recover from."""


@dataclass
class EditRecord:
    path: str
    action: str  # "edit" | "create" | "overwrite"
    summary: str


@dataclass
class ToolContext:
    jail: Jail
    sandbox: Sandbox
    masker: SecretMasker
    # path -> mtime_ns at the moment the agent read it
    read_files: dict[str, int] = field(default_factory=dict)
    edits: list[EditRecord] = field(default_factory=list)
    test_command: list[str] = field(default_factory=lambda: ["python", "-m", "pytest"])

    @property
    def root(self) -> Path:
        return self.jail.root


def truncate_output(
    text: str,
    *,
    max_lines: int = MAX_OUTPUT_LINES,
    max_chars: int = MAX_OUTPUT_CHARS,
    hint: str = "narrow the request",
) -> str:
    lines = text.splitlines()
    cut_lines = 0
    if len(lines) > max_lines:
        cut_lines = len(lines) - max_lines
        lines = lines[:max_lines]
    out = "\n".join(lines)
    if len(out) > max_chars:
        kept = out[:max_chars]
        cut_lines += out[max_chars:].count("\n") + 1
        out = kept[: kept.rfind("\n")] if "\n" in kept else kept
    if cut_lines:
        out += f"\n…{cut_lines} more lines not shown, {hint}"
    return out


class Tool:
    name: ClassVar[str]
    description: ClassVar[str]
    Args: ClassVar[type[BaseModel]]
    mutates: ClassVar[bool] = False  # forbidden in readonly mode, needs approval in ask mode
    executes: ClassVar[bool] = False  # runs code

    def spec(self) -> ToolSpec:
        schema = self.Args.model_json_schema()
        schema.pop("title", None)
        for prop in schema.get("properties", {}).values():
            prop.pop("title", None)
        return ToolSpec(name=self.name, description=self.description, parameters=schema)

    def parse(self, arguments: dict[str, Any]) -> BaseModel:
        try:
            return self.Args.model_validate(arguments)
        except ValidationError as e:
            problems = "; ".join(
                f"{'.'.join(str(x) for x in err['loc']) or 'arguments'}: {err['msg']}" for err in e.errors()
            )
            raise ToolError(f"invalid arguments for {self.name}: {problems}") from e

    def run(self, args: Any, ctx: ToolContext) -> str:
        raise NotImplementedError

    def __call__(self, arguments: dict[str, Any], ctx: ToolContext) -> str:
        args = self.parse(arguments)
        try:
            return self.run(args, ctx)
        except JailError as e:
            raise ToolError(f"access denied: {e}") from e
