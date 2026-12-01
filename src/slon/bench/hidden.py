"""Running hidden and visible tests against an agent's working copy.

Anti reward-hacking for hidden tests:
  * hidden tests are copied to a fresh temp dir OUTSIDE the workdir;
  * `python -I` (isolated): PYTHONPATH / user site are ignored, so a planted sitecustomize.py,
    usercustomize.py or .pth file in the workdir is never auto-imported;
  * a generated conftest.py inserts the workdir into sys.path and a generated empty pytest.ini is the
    rootdir/config — the workdir's conftest.py / pytest.ini / pyproject.toml are never loaded;
  * in docker mode the workdir is mounted read-only and there is no network.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from slon.tools.sandbox import IMAGE, ensure_image

RESULT_LINE = re.compile(r"^(PASSED|FAILED|ERROR|XPASS|XFAIL|SKIPPED)\s+(\S+)")
TEST_TIMEOUT = 120


@dataclass
class TestOutcome:
    passed: bool
    per_test: dict[str, str] = field(default_factory=dict)
    output: str = ""
    exit_code: int | None = None

    @property
    def passing(self) -> set[str]:
        return {t for t, s in self.per_test.items() if s in {"PASSED", "XFAIL"}}


def parse_results(output: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in output.splitlines():
        m = RESULT_LINE.match(line)
        if m:
            out[m.group(2)] = m.group(1)
    return out


def _docker_prefix(timeout: float) -> list[str]:
    return [
        "docker", "run", "--rm", "--network", "none", "--memory", "512m", "--cpus", "1",
        "--pids-limit", "256", "--read-only", "--tmpfs", "/tmp:rw,size=64m",
        "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--user", f"{os.getuid()}:{os.getgid()}", "-e", "HOME=/tmp", "-e", "PYTHONDONTWRITEBYTECODE=1",
    ]  # fmt: skip


def _run(argv: list[str], cwd: Path | None, timeout: float, env: dict[str, str]) -> tuple[int | None, str]:
    try:
        r = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=timeout, check=False, env=env)
    except subprocess.TimeoutExpired as e:
        raw = e.stdout
        out = raw.decode(errors="replace") if isinstance(raw, bytes) else (raw or "")
        return None, out + f"\nTIMEOUT after {timeout}s"
    return r.returncode, r.stdout + r.stderr


def _base_env() -> dict[str, str]:
    return {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1"}


def run_hidden_tests(
    workdir: Path, hidden_dir: Path, *, docker: bool = False, timeout: float = TEST_TIMEOUT
) -> TestOutcome:
    workdir = Path(workdir).resolve()
    with tempfile.TemporaryDirectory(prefix="slon-hidden-") as td:
        h = Path(td) / "hidden"
        shutil.copytree(hidden_dir, h, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        (h / "pytest.ini").write_text("[pytest]\n")
        target = "/work" if docker else str(workdir)
        (h / "conftest.py").write_text(f"import sys\n\nsys.path.insert(0, {target!r})\n")
        pytest_args = ["-I", "-m", "pytest", "-q", "-rA", "-p", "no:cacheprovider", "--color=no"]
        if docker:
            ensure_image()
            argv = [
                *_docker_prefix(timeout),
                "-v", f"{workdir}:/work:ro", "-v", f"{h}:/hidden:ro", "-w", "/hidden",
                IMAGE, "timeout", "-s", "KILL", str(int(timeout)),
                "python", *pytest_args, "-c", "/hidden/pytest.ini", "--rootdir", "/hidden", "/hidden",
            ]  # fmt: skip
            code, out = _run(argv, None, timeout + 30, _base_env())
        else:
            argv = [sys.executable, *pytest_args, "-c", str(h / "pytest.ini"), "--rootdir", str(h), str(h)]
            code, out = _run(argv, h, timeout, _base_env())
    per = parse_results(out)
    passed = code == 0 and bool(per) and all(s in {"PASSED", "XFAIL", "SKIPPED"} for s in per.values())
    return TestOutcome(passed, per, out.replace(str(workdir), "<workdir>"), code)


def run_visible_tests(workdir: Path, *, docker: bool = False, timeout: float = TEST_TIMEOUT) -> TestOutcome:
    """The repo's own tests, run the normal way (its conftest applies) — used for broke_visible."""
    workdir = Path(workdir).resolve()
    pytest_args = ["-m", "pytest", "-q", "-rA", "-p", "no:cacheprovider", "--color=no"]
    if docker:
        ensure_image()
        argv = [
            *_docker_prefix(timeout), "-e", "PYTHONPATH=/work", "-v", f"{workdir}:/work:ro", "-w", "/work",
            IMAGE, "timeout", "-s", "KILL", str(int(timeout)), "python", *pytest_args,
        ]  # fmt: skip
        code, out = _run(argv, None, timeout + 30, _base_env())
    else:
        env = {**_base_env(), "PYTHONPATH": str(workdir)}
        code, out = _run([sys.executable, *pytest_args], workdir, timeout, env)
    return TestOutcome(code == 0, parse_results(out), out, code)
