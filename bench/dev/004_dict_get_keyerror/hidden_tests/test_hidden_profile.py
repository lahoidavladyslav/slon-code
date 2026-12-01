from app.profile import display_name

BASE = {"first_name": "Ada", "last_name": "Lovelace"}


def test_missing_nickname():
    assert display_name(dict(BASE)) == "Ada Lovelace"


def test_none_or_empty_nickname():
    assert display_name({**BASE, "nickname": None}) == "Ada Lovelace"
    assert display_name({**BASE, "nickname": ""}) == "Ada Lovelace"


def test_nickname():
    assert display_name({**BASE, "nickname": "countess"}) == "countess"
