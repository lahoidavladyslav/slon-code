"""Running hidden and visible tests against an agent's working copy.

Anti reward-hacking for hidden tests:
  * hidden tests are copied to a fresh temp dir OUTSIDE the workdir;
  * `python -I` (isolated): PYTHONPATH / user site are ignored, so a planted sitecustomize.py,
    usercustomize.py or .pth file in the workdir is never auto-imported;
  * a generated conftest.py inserts the workdir into sys.path and a generated empty pytest.ini is the
    rootdir/config — the workdir's conftest.py / pytest.ini / pyproject.toml are never loaded;
  * in docker mode the workdir is mounted read-only and there is no network;
  * results come from a --junitxml report, not from stdout (code under test shares the process and can print
    fake "PASSED" lines and os._exit(0)); every test id collected from the ORIGINAL repo (trusted, before the
    agent ran) must be present and passed. Residual risk: code under test can still read sys.argv and forge
    the XML file — documented in ARCHITECTURE.md.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
import xml.etree.ElementTree as ET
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


def parse_junit(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError):
        return out
    for tc in root.iter("testcase"):
        name = f"{tc.get('classname', '')}::{tc.get('name', '')}"
        if tc.find("failure") is not None or tc.find("error") is not None:
            out[name] = "FAILED"
        elif tc.find("skipped") is not None:
            out[name] = "SKIPPED"
        else:
            out[name] = "PASSED"
    return out


def collect_ids(repo: Path, hidden_dir: Path, *, docker: bool = False) -> set[str]:
    """Trusted list of hidden test ids, collected against the ORIGINAL (pre-agent) repo."""
    res = run_hidden_tests(repo, hidden_dir, docker=docker, expected=None)
    return set(res.per_test)


def run_hidden_tests(
    workdir: Path,
    hidden_dir: Path,
    *,
    docker: bool = False,
    timeout: float = TEST_TIMEOUT,
    expected: set[str] | None = None,
) -> TestOutcome:
    workdir = Path(workdir).resolve()
    with tempfile.TemporaryDirectory(prefix="slon-hidden-") as td, tempfile.TemporaryDirectory(
        prefix="slon-junit-"
    ) as jd:
        xml_name = f"r-{uuid.uuid4().hex}.xml"
        xml_host = Path(jd) / xml_name
        h = Path(td) / "hidden"
        shutil.copytree(hidden_dir, h, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        (h / "pytest.ini").write_text("[pytest]\n")
        target = "/work" if docker else str(workdir)
        (h / "conftest.py").write_text(f"import sys\n\nsys.path.insert(0, {target!r})\n")
        pytest_args = ["-I", "-B", "-m", "pytest", "-q", "-rA", "-p", "no:cacheprovider", "--color=no"]
        if docker:
            ensure_image()
            pytest_args.append(f"--junitxml=/junit/{xml_name}")
            argv = [
                *_docker_prefix(timeout),
                "-v", f"{workdir}:/work:ro", "-v", f"{h}:/hidden:ro", "-v", f"{jd}:/junit", "-w", "/hidden",
                IMAGE, "timeout", "-s", "KILL", str(int(timeout)),
                "python", *pytest_args, "-c", "/hidden/pytest.ini", "--rootdir", "/hidden", "/hidden",
            ]  # fmt: skip
            code, out = _run(argv, None, timeout + 30, _base_env())
        else:
            pytest_args.append(f"--junitxml={xml_host}")
            argv = [sys.executable, *pytest_args, "-c", str(h / "pytest.ini"), "--rootdir", str(h), str(h)]
            code, out = _run(argv, h, timeout, _base_env())
        per = parse_junit(xml_host)
    ok_states = {"PASSED", "SKIPPED"}
    passed = code == 0 and bool(per) and all(v in ok_states for v in per.values())
    if expected is not None:
        passed = passed and expected <= {t for t, v in per.items() if v == "PASSED"}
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
