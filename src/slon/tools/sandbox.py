"""Where `run` / `run_tests` execute.

DockerSandbox  — long-lived container per session: --network none, CPU/mem/pids limits, read-only
                 rootfs, all caps dropped, non-root user, project mounted at /work with .git and
                 .slon mounted read-only. Shell syntax is fine inside: the container is the boundary.
LocalSandbox   — fallback when Docker is missing: no shell, shlex-parsed argv, command allowlist,
                 every path-like argument goes through the jail, scrubbed env, timeout, output cap.
                 It does NOT isolate the network or a Python script's own file access (see
                 ARCHITECTURE.md, threat model).
"""

from __future__ import annotations

import contextlib
import os
import re
import selectors
import shlex
import shutil
import signal
import subprocess
import sys
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from slon.tools.jail import Jail, JailError

DEFAULT_MAX_OUTPUT = 200_000  # bytes collected before the process is killed
IMAGE = "slon-sandbox:py312"
DOCKERFILE = """\
FROM python:3.12-slim
RUN pip install --no-cache-dir pytest==8.3.3 && useradd -m -u 1000 slon
USER slon
WORKDIR /work
"""


class SandboxError(Exception):
    """Command refused by policy (returned to the model as a tool error)."""


@dataclass
class ExecResult:
    exit_code: int | None
    output: str
    timed_out: bool = False
    truncated: bool = False
    duration: float = 0.0

    def render(self) -> str:
        head = f"exit code: {self.exit_code}"
        if self.timed_out:
            head = "TIMED OUT (process killed)"
        if self.truncated:
            head += " — output limit exceeded, process killed"
        return f"{head}\n{self.output}".rstrip()


class Sandbox(Protocol):
    name: str

    def run_shell(self, command: str, *, timeout: float) -> ExecResult: ...
    def run_argv(self, argv: list[str], *, timeout: float) -> ExecResult: ...
    def close(self) -> None: ...


def _collect(
    proc: subprocess.Popen[bytes],
    *,
    timeout: float,
    max_output: int,
    on_kill: list[str] | None = None,
) -> ExecResult:
    """Read stdout until exit, killing the process group on timeout or output overflow."""
    start = time.monotonic()
    deadline = start + timeout
    buf = bytearray()
    timed_out = truncated = False
    assert proc.stdout is not None
    sel = selectors.DefaultSelector()
    sel.register(proc.stdout, selectors.EVENT_READ)
    os.set_blocking(proc.stdout.fileno(), False)
    while True:
        left = deadline - time.monotonic()
        if left <= 0:
            timed_out = True
            break
        events = sel.select(timeout=min(left, 0.2))
        if events:
            chunk = proc.stdout.read(65536)
            if chunk:
                buf.extend(chunk)
                if len(buf) > max_output:
                    truncated = True
                    break
                continue
            if chunk == b"":  # EOF
                break
        elif proc.poll() is not None:
            # process gone; drain whatever is left
            with contextlib.suppress(Exception):
                rest = proc.stdout.read()
                if rest:
                    buf.extend(rest)
            break
    sel.close()
    if timed_out or truncated:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGKILL)
        if on_kill:
            subprocess.run(on_kill, capture_output=True, timeout=30, check=False)
    try:
        code: int | None = proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        code = None
    if timed_out or truncated:
        code = None
    text = bytes(buf[:max_output]).decode("utf-8", errors="replace")
    return ExecResult(code, text, timed_out, truncated, time.monotonic() - start)


# ---------------------------------------------------------------- local allowlist

SHELL_META = re.compile(r"(?:\|\||&&|[|;&<>`]|\$\(|\$\{|\$[A-Za-z_])")
ALLOWED = {
    "python",
    "python3",
    "pytest",
    "ls",
    "cat",
    "head",
    "tail",
    "wc",
    "grep",
    "find",
    "git",
    "echo",
    "pwd",
    "diff",
    "sort",
    "uniq",
    "true",
    "ruff",
    "mypy",
    "tree",
    "stat",
    "file",
}
PYTHON_MODULES = {
    "pytest",
    "unittest",
    "py_compile",
    "compileall",
    "mypy",
    "ruff",
    "doctest",
    "pyflakes",
}
GIT_SUBCOMMANDS = {"status", "diff", "log", "show", "ls-files", "blame", "grep", "rev-parse"}
GIT_FORBIDDEN = ("-O", "--open-files-in-pager", "--ext-diff", "--textconv", "--output", "--exec")
GREP_FOLLOW_FLAGS = {"-R", "-S", "--dereference-recursive"}
FIND_FOLLOW_FLAGS = {"-L", "-H", "-follow"}
FIND_FORBIDDEN = {"-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint", "-fprintf", "-fls"}


class LocalSandbox:
    name = "local-allowlist"

    def __init__(self, jail: Jail, *, max_output: int = DEFAULT_MAX_OUTPUT) -> None:
        self.jail = jail
        self.max_output = max_output

    def env(self) -> dict[str, str]:
        bindir = str(Path(sys.executable).parent)
        return {
            "PATH": f"{bindir}:/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
            "HOME": str(self.jail.root),
            "LANG": "C.UTF-8",
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONPATH": str(self.jail.root),
            "NO_COLOR": "1",
            "TERM": "dumb",
        }

    def check(self, argv: list[str]) -> list[str]:
        if not argv:
            raise SandboxError("empty command")
        prog = argv[0]
        if "/" in prog:
            raise SandboxError(f"{prog!r}: run programs by name, not by path")
        if prog not in ALLOWED:
            raise SandboxError(f"{prog!r} is not allowed in the local sandbox. Allowed: {', '.join(sorted(ALLOWED))}")
        args = argv[1:]
        if prog in {"python", "python3"}:
            if not args:
                raise SandboxError("interactive python is not allowed")
            self._check_python_options(args)
            argv = [sys.executable, *args]
        elif prog == "pytest":
            argv = [sys.executable, "-m", "pytest", *args]
        elif prog == "git":
            if any(a.startswith(("-c", "--exec-path", "-C", "--git-dir", "--work-tree", "--output")) for a in args):
                raise SandboxError("git global options are not allowed")
            if any(a.startswith(GIT_FORBIDDEN) for a in args):
                raise SandboxError("this git option can run external programs and is not allowed")
            sub = next((a for a in args if not a.startswith("-")), None)
            if sub not in GIT_SUBCOMMANDS:
                raise SandboxError(f"git is limited to: {', '.join(sorted(GIT_SUBCOMMANDS))}")
            argv = ["git", "--no-pager", *args]
        elif prog == "find" and (FIND_FORBIDDEN | FIND_FOLLOW_FLAGS) & set(args):
            raise SandboxError("find actions (-exec, -delete, ...) and symlink following (-L, -H) are not allowed")
        elif prog == "grep" and any(
            a in GREP_FOLLOW_FLAGS or (a.startswith("-") and not a.startswith("--") and ("R" in a or "S" in a))
            for a in args
        ):
            raise SandboxError("grep must not follow symlinks (-R, -S); use -r or the grep tool")
        if any(Path(a.split("=", 1)[-1]).name.startswith(".env") for a in args):
            raise SandboxError("commands may not touch .env files (secrets); use read_file, which masks values")
        for a in args:
            self._check_path_arg(a)
        return argv

    @staticmethod
    def _check_python_options(args: list[str]) -> None:
        """Walk interpreter options (they may be combined: -uc, -Bm) up to the script / -m module."""
        it = iter(args)
        for a in it:
            if not a.startswith("-") or a == "-":
                return  # script path: checked by the jail like any other path
            if a.startswith("--"):
                continue
            flags = a[1:]
            for i, f in enumerate(flags):
                if f == "c":
                    raise SandboxError("python -c is not allowed; write a script file or use run_tests")
                if f == "m":
                    module = flags[i + 1 :] or next(it, "")
                    if module not in PYTHON_MODULES:
                        raise SandboxError(f"python -m is limited to: {', '.join(sorted(PYTHON_MODULES))}")
                    return
                if f in "WX":  # options that take a value
                    next(it, None)
                    break

    def _check_path_arg(self, arg: str) -> None:
        value = arg.split("=", 1)[1] if arg.startswith("-") and "=" in arg else arg
        if value.startswith("-") or not value:
            return
        looks_like_path = "/" in value or value.startswith((".", "~")) or (self.jail.root / value).exists()
        if not looks_like_path:
            return
        if "::" in value:  # pytest node id
            value = value.split("::", 1)[0]
        try:
            self.jail.resolve(value)
        except JailError as e:
            raise SandboxError(f"argument {arg!r}: {e}") from e

    def run_shell(self, command: str, *, timeout: float) -> ExecResult:
        if SHELL_META.search(command):
            raise SandboxError(
                "no shell here: pipes, redirections, ';', '&&', '$VAR' and backticks are not supported. "
                "Run one command at a time."
            )
        try:
            argv = shlex.split(command)
        except ValueError as e:
            raise SandboxError(f"cannot parse command: {e}") from e
        return self.run_argv(argv, timeout=timeout)

    def run_argv(self, argv: list[str], *, timeout: float) -> ExecResult:
        argv = self.check(argv)
        proc = subprocess.Popen(
            argv,
            cwd=self.jail.root,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            env=self.env(),
            start_new_session=True,
        )
        res = _collect(proc, timeout=timeout, max_output=self.max_output)
        res.output = res.output.replace(str(self.jail.root) + "/", "").replace(str(self.jail.root), ".")
        return res

    def close(self) -> None:
        pass


# ---------------------------------------------------------------- docker


def docker_available() -> bool:
    if not shutil.which("docker"):
        return False
    try:
        r = subprocess.run(["docker", "info", "--format", "{{.ServerVersion}}"], capture_output=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return r.returncode == 0


def ensure_image(image: str = IMAGE) -> None:
    r = subprocess.run(["docker", "image", "inspect", image], capture_output=True, check=False)
    if r.returncode == 0:
        return
    subprocess.run(["docker", "build", "-t", image, "-"], input=DOCKERFILE.encode(), check=True)


class DockerSandbox:
    name = "docker"

    def __init__(
        self,
        jail: Jail,
        *,
        image: str = IMAGE,
        memory: str = "512m",
        cpus: str = "1",
        max_output: int = DEFAULT_MAX_OUTPUT,
    ) -> None:
        self.jail = jail
        self.image = image
        self.memory = memory
        self.cpus = cpus
        self.max_output = max_output
        self.container: str | None = None

    def _start(self) -> str:
        if self.container:
            return self.container
        ensure_image(self.image)
        name = f"slon-{uuid.uuid4().hex[:10]}"
        root = str(self.jail.root)
        cmd = [
            "docker",
            "run",
            "-d",
            "--rm",
            "--name",
            name,
            "--network",
            "none",
            "--memory",
            self.memory,
            "--memory-swap",
            self.memory,
            "--cpus",
            self.cpus,
            "--pids-limit",
            "256",
            "--read-only",
            "--tmpfs",
            "/tmp:rw,size=128m",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--user",
            f"{os.getuid()}:{os.getgid()}",
            "-e",
            "HOME=/tmp",
            "-e",
            "PYTHONDONTWRITEBYTECODE=1",
            "-e",
            "PYTHONPATH=/work",
            "-v",
            f"{root}:/work",
            "-w",
            "/work",
        ]
        for sub in (".git", ".slon"):
            if (self.jail.root / sub).is_dir():
                cmd += ["-v", f"{root}/{sub}:/work/{sub}:ro"]
        cmd += [self.image, "sleep", "infinity"]
        r = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if r.returncode != 0:
            raise SandboxError(f"cannot start sandbox container: {r.stderr.strip()}")
        self.container = name
        return name

    def _exec(self, inner: list[str], timeout: float) -> ExecResult:
        cid = self._start()
        argv = [
            "docker",
            "exec",
            "-w",
            "/work",
            cid,
            "timeout",
            "-s",
            "KILL",
            str(int(timeout)),
            *inner,
        ]
        proc = subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        res = _collect(proc, timeout=timeout + 5, max_output=self.max_output, on_kill=["docker", "kill", cid])
        if res.exit_code == 137 and res.duration >= timeout - 1:
            res.timed_out = True
        if res.timed_out or res.truncated:
            self.container = None  # killed; a fresh one starts on the next call
        res.output = res.output.replace("/work/", "").replace("/work", ".")
        return res

    def run_shell(self, command: str, *, timeout: float) -> ExecResult:
        return self._exec(["sh", "-c", command], timeout)

    def run_argv(self, argv: list[str], *, timeout: float) -> ExecResult:
        if argv and argv[0] in {"python", "python3"}:
            argv = ["python", *argv[1:]]
        return self._exec(argv, timeout)

    def close(self) -> None:
        if self.container:
            subprocess.run(["docker", "kill", self.container], capture_output=True, check=False)
            self.container = None


def make_sandbox(kind: str, jail: Jail) -> Sandbox:
    if kind == "docker":
        if not docker_available():
            raise SandboxError("Docker is not available; use --sandbox local")
        return DockerSandbox(jail)
    if kind == "local":
        return LocalSandbox(jail)
    if kind == "auto":
        return DockerSandbox(jail) if docker_available() else LocalSandbox(jail)
    raise SandboxError(f"unknown sandbox {kind!r}")
