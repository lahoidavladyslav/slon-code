from __future__ import annotations

from pathlib import Path

from slon.tools.secrets import MASK, SecretMasker


def test_env_values_masked(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text(
        "DB_URL=postgres://u:hunter2pass@db/x\nexport STRIPE='rk_live_abcdef123456'\nDEBUG=1\n"
    )
    m = SecretMasker.for_root(tmp_path)
    out = m.mask("connecting to postgres://u:hunter2pass@db/x with rk_live_abcdef123456, DEBUG=1")
    assert "hunter2pass" not in out and "rk_live_abcdef123456" not in out
    assert "DEBUG=1" in out  # short values are not treated as secrets


def test_token_shapes_masked() -> None:
    m = SecretMasker()
    text = (
        "gh: ghp_" + "a" * 36 + "\n"
        "openai: sk-proj-" + "b" * 40 + "\n"
        "aws: AKIA" + "C" * 16 + "\n"
        "-----BEGIN RSA PRIVATE KEY-----\nMIIEow\n-----END RSA PRIVATE KEY-----\n"
        "api_key = 'abcd1234efgh'\n"
        '"password": "correct-horse"\n'
    )
    out = m.mask(text)
    for leaked in ("aaaa", "bbbb", "CCCC", "MIIEow", "abcd1234efgh", "correct-horse"):
        assert leaked not in out
    assert out.count(MASK) >= 6


def test_plain_code_untouched() -> None:
    code = "def total(items):\n    token_count = len(items)\n    return sum(i.price for i in items)\n"
    assert SecretMasker().mask(code) == code
