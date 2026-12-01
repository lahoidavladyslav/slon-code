from __future__ import annotations

from pathlib import Path

from slon.agent.repomap import build_repo_map, summarize_python, words


def make(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)


def test_signatures_without_bodies() -> None:
    info = summarize_python(
        "import os\nfrom .money import Money\nMAX = 3\n\nclass Cart(Base):\n    def add(self, item, qty: int = 1) -> None:\n"
        "        secret_body = 1\n\nasync def fetch(url):\n    return 42\n",
        "shop/cart.py",
    )
    text = "\n".join(info.lines)
    assert "class Cart(Base):" in text
    assert "def add(self, item, qty: int=1) -> None" in text
    assert "async def fetch(url)" in text
    assert "MAX = ..." in text
    assert "secret_body" not in text and "42" not in text
    assert ".money" in info.imports


def test_ranking_puts_relevant_files_first(tmp_path: Path) -> None:
    make(
        tmp_path,
        {
            "shop/__init__.py": "",
            "shop/cart.py": "from shop.money import to_cents\n\ndef cart_total(items):\n    pass\n",
            "shop/money.py": "def to_cents(x):\n    pass\n",
            "shop/users.py": "def login(name):\n    pass\n",
            "shop/zzz_unrelated.py": "def noop():\n    pass\n",
            "tests/test_cart.py": "def test_cart_total():\n    pass\n",
            "README.md": "x",
        },
    )
    m = build_repo_map(tmp_path, "cart_total returns wrong value for discounted items")
    order = [ln for ln in m.splitlines() if ln.endswith(".py")]
    assert order[0] == "shop/cart.py"
    assert order.index("shop/money.py") < order.index("shop/users.py")  # imported by the top file
    assert "other files: README.md" in m


def test_traceback_path_wins(tmp_path: Path) -> None:
    make(tmp_path, {"a/alpha.py": "def f():\n    pass\n", "b/beta.py": "def g():\n    pass\n"})
    m = build_repo_map(tmp_path, 'File "b/beta.py", line 2, in g\nZeroDivisionError')
    assert m.splitlines()[0] == "b/beta.py"


def test_size_limit_and_ignored_dirs(tmp_path: Path) -> None:
    files = {
        f"pkg/mod_{i:03}.py": "".join(f"def func_{i}_{j}(a, b, c):\n    pass\n" for j in range(10)) for i in range(200)
    }
    files[".venv/lib/site.py"] = "def hidden():\n    pass\n"
    files["node_modules/x/index.py"] = "def hidden2():\n    pass\n"
    make(tmp_path, files)
    m = build_repo_map(tmp_path, "mod_150 func_150_3 is broken", max_chars=3000)
    assert len(m) < 4000
    assert m.splitlines()[0] == "pkg/mod_150.py"
    assert "python files not shown" in m
    assert "hidden" not in m


def test_syntax_error_file(tmp_path: Path) -> None:
    make(tmp_path, {"bad.py": "def (:\n"})
    assert "syntax error" in build_repo_map(tmp_path, "x")


def test_words_split_identifiers() -> None:
    assert {"cart", "total", "discount", "price"} <= words("cartTotal discount_price")
