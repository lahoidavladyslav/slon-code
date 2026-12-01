"""Secret masking: values from .env files and well-known token shapes never reach the model."""

from __future__ import annotations

import os
import re
from pathlib import Path

MASK = "***MASKED***"

TOKEN_PATTERNS = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S),
    re.compile(r"\bsk-(?:proj-|ant-)?[A-Za-z0-9_\-]{16,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b"),
    re.compile(r"\bgsk_[A-Za-z0-9]{20,}"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),  # JWT
]
SECRET_NAME = r"[\w.-]*(?:secret|token|passw(?:or)?d|api[_-]?key|private[_-]?key|access[_-]?key|credential)[\w.-]*"
# password = "literal" / "api_key": "literal"  (only quoted literals: code like `token_count = len(x)` stays)
QUOTED_ASSIGNMENT = re.compile(
    rf"(?P<key>\b{SECRET_NAME}[\"']?\s*[:=]\s*)(?P<q>[\"'])(?P<val>[^\"'\n]{{4,}})(?P=q)", re.I
)
# API_TOKEN=abc123 at the start of a line (.env / shell style, UPPER_CASE names only), unquoted
ENV_ASSIGNMENT = re.compile(
    r"(?P<key>^(?:export\s+)?[A-Z0-9_]*(?:SECRET|TOKEN|PASSWORD|PASSWD|API_KEY|PRIVATE_KEY|ACCESS_KEY|CREDENTIAL)"
    r"[A-Z0-9_]*\s*=\s*)(?P<val>[^\s\"']{4,})",
    re.M,
)
# scheme://user:password@host
URL_CREDENTIALS = re.compile(r"(?P<pre>\b[a-z][a-z0-9+.-]*://[^:/@\s]+:)(?P<val>[^@/\s]+)(?P<post>@)", re.I)
# password: value  (YAML / ini, unquoted)
YAML_ASSIGNMENT = re.compile(
    r"(?P<key>^\s*[\w.-]*(?:secret|token|passw(?:or)?d|api[_-]?key|private[_-]?key|access[_-]?key|credential)"
    r"[\w.-]*\s*:\s+)(?P<val>[^\s\"'#][^\s#]{3,})\s*$",
    re.I | re.M,
)
ENV_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$")
ENV_FILE_NAMES = (".env", ".env.local", ".env.development", ".env.production", ".envrc")


def _env_files(root: Path, max_files: int = 50) -> list[Path]:
    from slon.tools.ignore import ALWAYS_IGNORED_DIRS

    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = [d for d in dirnames if d not in ALWAYS_IGNORED_DIRS]
        for n in filenames:
            if n.startswith(".env") or n in ENV_FILE_NAMES:
                found.append(Path(dirpath) / n)
                if len(found) >= max_files:
                    return found
    return found


def load_env_secrets(root: Path) -> set[str]:
    """Collect values from .env* files anywhere in the project (only values of length >= 4)."""
    values: set[str] = set()
    for f in _env_files(root):
        if not f.is_file() or f.is_symlink():
            continue
        for line in f.read_text(errors="replace").splitlines():
            m = ENV_LINE.match(line)
            if not m:
                continue
            v = m.group(2).strip().strip("'\"")
            if len(v) >= 4:
                values.add(v)
    return values


class SecretMasker:
    def __init__(self, extra_values: set[str] | None = None) -> None:
        self.values = sorted(extra_values or set(), key=len, reverse=True)

    @classmethod
    def for_root(cls, root: Path) -> SecretMasker:
        return cls(load_env_secrets(root))

    def mask(self, text: str) -> str:
        for v in self.values:
            text = text.replace(v, MASK)
        for pat in TOKEN_PATTERNS:
            text = pat.sub(MASK, text)
        text = URL_CREDENTIALS.sub(lambda m: f"{m.group('pre')}{MASK}{m.group('post')}", text)
        text = YAML_ASSIGNMENT.sub(lambda m: f"{m.group('key')}{MASK}", text)
        text = QUOTED_ASSIGNMENT.sub(lambda m: f"{m.group('key')}{m.group('q')}{MASK}{m.group('q')}", text)
        return ENV_ASSIGNMENT.sub(lambda m: f"{m.group('key')}{MASK}", text)
