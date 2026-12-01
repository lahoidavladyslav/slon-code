from users.repo import get_user


def test_basic():
    assert get_user(5)["name"] == "Eve"
