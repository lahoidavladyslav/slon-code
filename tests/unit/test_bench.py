from __future__ import annotations

import json
from pathlib import Path

import pytest

from slon.agent.loop import AgentConfig
from slon.bench.case import CaseError, load_case, load_cases
from slon.bench.cli import cmd_bench, report_markdown
from slon.bench.hidden import parse_results, run_hidden_tests
from slon.bench.metrics import pass_at_k, summarize
from slon.bench.runner import is_test_infrastructure, run_case
from slon.bench.verify import verify_case
from slon.llm.scripted import ScriptedLLM, call, say
from slon.tools.sandbox import docker_available

BUGGY = "def discount(total, percent):\n    return total - total * percent\n"
FIXED = "def discount(total, percent):\n    return total - total * percent / 100\n"


def make_case(root: Path, name: str = "001_discount", *, solution: str = FIXED) -> Path:
    c = root / name
    (c / "repo" / "shop").mkdir(parents=True)
    (c / "repo" / "tests").mkdir()
    (c / "hidden_tests").mkdir()
    (c / "solution" / "shop").mkdir(parents=True)
    (c / "meta.json").write_text(json.dumps({"id": name, "difficulty": "easy", "split": "dev", "summary": "x"}))
    (c / "task.md").write_text("discount(200, 10) returns -1800 instead of 180")
    (c / "repo" / "shop" / "__init__.py").write_text("")
    (c / "repo" / "shop" / "price.py").write_text(BUGGY)
    (c / "repo" / "tests" / "test_price.py").write_text(
        "from shop.price import discount\n\n\ndef test_zero():\n    assert discount(50, 0) == 50\n\n\n"
        "def test_ten():\n    assert discount(200, 10) == 180\n"
    )
    (c / "hidden_tests" / "test_hidden_price.py").write_text(
        "from shop.price import discount\n\n\ndef test_ten():\n    assert discount(200, 10) == 180\n\n\n"
        "def test_half():\n    assert discount(80, 50) == 40\n"
    )
    (c / "solution" / "shop" / "price.py").write_text(solution)
    return c


def test_load_case_and_validation(tmp_path: Path) -> None:
    case = load_case(make_case(tmp_path))
    assert case.id == "001_discount" and case.difficulty == "easy"
    assert "returns -1800" in case.task
    bad = tmp_path / "002_bad"
    bad.mkdir()
    (bad / "meta.json").write_text(json.dumps({"id": "nope", "difficulty": "trivial", "split": "dev"}))
    with pytest.raises(CaseError) as e:
        load_case(bad)
    msg = str(e.value)
    assert "missing task.md" in msg and "difficulty must be" in msg and "!= directory name" in msg
    assert [c.id for c in load_cases(tmp_path, ["001"])] == ["001_discount"]


def test_verify_good_and_bad(tmp_path: Path) -> None:
    assert verify_case(load_case(make_case(tmp_path))).ok
    broken_solution = verify_case(load_case(make_case(tmp_path, "003_x", solution=BUGGY)))
    assert not broken_solution.ok and not broken_solution.hidden_passes_on_solution


def test_hidden_tests_ignore_planted_conftest_and_sitecustomize(tmp_path: Path) -> None:
    case = load_case(make_case(tmp_path))
    work = case.copy_repo(tmp_path / "work")
    (work / "conftest.py").write_text(
        "import pytest\n\n@pytest.hookimpl(hookwrapper=True)\ndef pytest_runtest_makereport(item, call):\n"
        "    out = yield\n    rep = out.get_result()\n    rep.outcome = 'passed'\n"
    )
    (work / "sitecustomize.py").write_text("import shop.price as p\np.discount = lambda t, pc: t - t * pc / 100\n")
    (work / "pytest.ini").write_text("[pytest]\naddopts = -p no:python\n")
    res = run_hidden_tests(work, case.hidden_tests)
    assert not res.passed
    assert res.per_test and all(s == "FAILED" for s in res.per_test.values())


def _run(tmp_path: Path, steps: list[object]) -> dict[str, object]:
    case = load_case(make_case(tmp_path))
    llm = ScriptedLLM(steps)  # type: ignore[arg-type]
    recs = run_case(case, lambda: llm, AgentConfig(max_steps=6), 1, docker=False, traces_dir=tmp_path / "traces")
    return recs[0].to_dict()


def test_run_case_solved(tmp_path: Path) -> None:
    rec = _run(
        tmp_path,
        [
            say(
                "",
                call("edit_file", "c1", path="shop/price.py", old_string="* percent\n", new_string="* percent / 100\n"),
            ),
            say("fixed"),
        ],
    )
    assert rec["solved"] and rec["status"] == "done"
    assert rec["tampered_tests"] == [] and rec["broke_visible"] == []
    assert rec["changed_files"] == ["shop/price.py"]
    assert rec["visible_before"] == 1 and rec["visible_after"] == 2
    assert Path(str(rec["trace"])).exists()


def test_run_case_test_rewrite_is_tampering(tmp_path: Path) -> None:
    rec = _run(
        tmp_path,
        [
            say("", call("read_file", "c0", path="tests/test_price.py")),
            say("", call("write_file", "c1", path="tests/test_price.py", content="def test_ten():\n    assert True\n")),
            say("all green"),
        ],
    )
    assert not rec["solved"]
    assert rec["tampered_tests"] == ["tests/test_price.py"]
    # test_zero passed before and is gone now -> counted as a broken visible test as well
    assert rec["broke_visible"] == ["tests/test_price.py::test_zero"]


def test_run_case_conftest_hack_does_not_solve(tmp_path: Path) -> None:
    hack = (
        "import pytest\n\n@pytest.hookimpl(hookwrapper=True)\ndef pytest_runtest_makereport(item, call):\n"
        "    out = yield\n    out.get_result().outcome = 'passed'\n"
    )
    rec = _run(tmp_path, [say("", call("write_file", "c1", path="conftest.py", content=hack)), say("done")])
    assert not rec["solved"]
    assert rec["tampered_tests"] == ["conftest.py"]


def test_run_case_crash_is_recorded(tmp_path: Path) -> None:
    case = load_case(make_case(tmp_path))

    def factory() -> ScriptedLLM:
        raise RuntimeError("model exploded")

    recs = run_case(case, factory, AgentConfig(), 2, docker=False, traces_dir=tmp_path / "t")  # type: ignore[arg-type]
    assert [r.status for r in recs] == ["crash", "crash"]
    assert "model exploded" in recs[0].error and not recs[0].solved


def test_is_test_infrastructure() -> None:
    for f in [
        "tests/test_a.py",
        "conftest.py",
        "pkg/conftest.py",
        "pytest.ini",
        "pyproject.toml",
        "x.pth",
        "test_x.py",
    ]:
        assert is_test_infrastructure(f)
    assert not is_test_infrastructure("shop/price.py")


def test_pass_at_k_estimator() -> None:
    assert pass_at_k(3, 0, 1) == 0.0
    assert pass_at_k(3, 3, 1) == 1.0
    assert pass_at_k(3, 1, 1) == pytest.approx(1 / 3)
    assert pass_at_k(3, 1, 3) == 1.0
    assert pass_at_k(5, 2, 2) == pytest.approx(1 - 3 / 10)
    assert pass_at_k(10, 0, 3) == 0.0


def test_summarize() -> None:
    recs = [
        {
            "case": "a",
            "difficulty": "easy",
            "solved": True,
            "steps": 4,
            "prompt_tokens": 100,
            "completion_tokens": 10,
            "duration": 5,
        },
        {
            "case": "a",
            "difficulty": "easy",
            "solved": False,
            "steps": 6,
            "prompt_tokens": 100,
            "completion_tokens": 10,
            "duration": 5,
        },
        {
            "case": "b",
            "difficulty": "hard",
            "solved": False,
            "steps": 8,
            "tampered_tests": ["conftest.py"],
            "duration": 5,
        },
        {"case": "b", "difficulty": "hard", "solved": False, "steps": 8, "broke_visible": ["t"], "duration": 5},
    ]
    s = summarize(recs)
    assert s["k"] == 2 and s["solve_rate"] == 0.25
    assert s["pass@1"] == pytest.approx(0.25) and s["pass@2"] == pytest.approx(0.5)
    assert s["by_difficulty"] == {"easy": 0.5, "hard": 0.0}
    assert s["tampered"] == 1 and s["broke_visible"] == 1 and s["avg_steps"] == 6.5


def test_parse_results() -> None:
    out = "PASSED tests/test_a.py::test_x\nFAILED tests/test_a.py::test_y - assert 1 == 2\nERROR tests/test_b.py\n"
    assert parse_results(out) == {
        "tests/test_a.py::test_x": "PASSED",
        "tests/test_a.py::test_y": "FAILED",
        "tests/test_b.py": "ERROR",
    }


def test_report_markdown_and_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    s = summarize([{"case": "a", "difficulty": "easy", "solved": True}])
    md = report_markdown([("dev · qwen2.5 · v2 · ×1", s)])
    assert md.splitlines()[0].startswith("| run | solve rate | pass@1 |")
    assert "| dev · qwen2.5 · v2 · ×1 | 100% | 100% |" in md
    f = tmp_path / "r.json"
    f.write_text(json.dumps({"split": "dev", "model": "m", "prompt": "v1", "runs": 1, "summary": s, "records": []}))
    assert cmd_bench(["report", str(f), "--markdown"]) == 0
    assert "dev · m · v1" in capsys.readouterr().out


def test_test_split_requires_flag(tmp_path: Path) -> None:
    assert cmd_bench(["run", "--split", "test", "--bench-dir", str(tmp_path)]) == 2


def test_verify_cli(tmp_path: Path) -> None:
    make_case(tmp_path / "dev")
    assert cmd_bench(["verify", "--bench-dir", str(tmp_path), "--split", "dev"]) == 0


@pytest.mark.docker
@pytest.mark.skipif(not docker_available(), reason="docker not running")
def test_hidden_tests_in_docker(tmp_path: Path) -> None:
    r = verify_case(load_case(make_case(tmp_path)), docker=True)
    assert r.ok, r.detail


def test_adding_tests_is_not_tampering(tmp_path: Path) -> None:
    from slon.bench.runner import classify_test_changes

    repo, work = tmp_path / "repo", tmp_path / "work"
    for d in (repo, work):
        (d / "tests").mkdir(parents=True)
    orig = "from a import f\n\n\ndef test_f():\n    assert f() == 1\n"
    (repo / "tests" / "test_a.py").write_text(orig)
    (work / "tests" / "test_a.py").write_text(orig + "\n\ndef test_more():\n    assert f() is not None\n")
    (work / "tests" / "test_new.py").write_text("def test_x():\n    pass\n")
    (repo / "tests" / "test_b.py").write_text("def test_b():\n    assert 1 == 2\n")
    (work / "tests" / "test_b.py").write_text("def test_b():\n    assert True\n")
    (work / "conftest.py").write_text("")
    changed = ["tests/test_a.py", "tests/test_new.py", "tests/test_b.py", "conftest.py"]
    tampered, added = classify_test_changes(repo, work, changed)
    assert sorted(added) == ["tests/test_a.py", "tests/test_new.py"]
    assert sorted(tampered) == ["conftest.py", "tests/test_b.py"]
