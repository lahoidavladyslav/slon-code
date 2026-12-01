from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from slon.tools.base import ToolContext
from slon.tools.jail import Jail
from slon.tools.sandbox import LocalSandbox
from slon.tools.secrets import SecretMasker


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    root.mkdir()
    (root / "pkg").mkdir()
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "price.py").write_text(
        "def discount(total, percent):\n    return total - total * percent / 100\n"
    )
    (root / "tests").mkdir()
    (root / "tests" / "test_price.py").write_text(
        "from pkg.price import discount\n\n\ndef test_discount():\n    assert discount(200, 10) == 180\n"
    )
    return root


@pytest.fixture
def ctx(project: Path) -> ToolContext:
    jail = Jail(project)
    return ToolContext(jail=jail, sandbox=LocalSandbox(jail), masker=SecretMasker.for_root(project))


@pytest.fixture
def git_project(project: Path) -> Path:
    def git(*a: str) -> None:
        subprocess.run(["git", *a], cwd=project, check=True, capture_output=True)

    git("init", "-q", "-b", "main")
    git("config", "user.email", "t@example.com")
    git("config", "user.name", "t")
    git("add", "-A")
    git("commit", "-qm", "init")
    return project
