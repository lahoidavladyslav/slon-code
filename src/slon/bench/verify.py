"""`slon bench verify`: hidden tests FAIL on the buggy repo and PASS with the solution overlaid."""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path

from slon.bench.case import Case
from slon.bench.hidden import run_hidden_tests, run_visible_tests


@dataclass
class VerifyResult:
    case: str
    hidden_fails_on_buggy: bool
    hidden_passes_on_solution: bool
    visible_collected: int
    detail: str = ""

    @property
    def ok(self) -> bool:
        return self.hidden_fails_on_buggy and self.hidden_passes_on_solution and self.visible_collected > 0


def verify_case(case: Case, *, docker: bool = False) -> VerifyResult:
    with tempfile.TemporaryDirectory(prefix="slon-verify-") as td:
        buggy = case.copy_repo(Path(td) / "buggy")
        fixed = case.copy_repo(Path(td) / "fixed", with_solution=True)
        h_bug = run_hidden_tests(buggy, case.hidden_tests, docker=docker)
        h_fix = run_hidden_tests(fixed, case.hidden_tests, docker=docker)
        vis = run_visible_tests(buggy, docker=docker)
    detail = ""
    if h_bug.passed:
        detail = "hidden tests PASS on the buggy repo"
    elif not h_fix.passed:
        detail = "hidden tests FAIL on the solution:\n" + h_fix.output[-1500:]
    elif not vis.per_test:
        detail = "no visible tests collected:\n" + vis.output[-800:]
    return VerifyResult(case.id, not h_bug.passed, h_fix.passed, len(vis.per_test), detail)
