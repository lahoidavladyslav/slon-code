"""Versioned system prompts. The version is written to every trace."""

from __future__ import annotations

from importlib import resources

DEFAULT_PROMPT = "v2"


def available_versions() -> list[str]:
    files = resources.files("slon.agent").joinpath("prompts").iterdir()
    return sorted(f.name.removeprefix("system_").removesuffix(".md") for f in files if f.name.startswith("system_"))


def load_system_prompt(version: str) -> str:
    path = resources.files("slon.agent").joinpath("prompts", f"system_{version}.md")
    if not path.is_file():
        raise SystemExit(f"unknown prompt version {version!r}; available: {', '.join(available_versions())}")
    return path.read_text(encoding="utf-8").strip()


def build_system_message(version: str, repo_map: str, mode: str) -> str:
    text = load_system_prompt(version)
    if mode == "readonly":
        text += "\n\nYou are in READ-ONLY mode: you can inspect the project but not modify it or run commands."
    return f"{text}\n\n## Repository map (signatures only, most relevant first)\n{repo_map}"
