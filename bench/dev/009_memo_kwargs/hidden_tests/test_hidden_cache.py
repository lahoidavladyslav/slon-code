from users import repo
from users.cache import memoize


def test_kwargs_are_part_of_key():
    repo.get_user.cache.clear()
    assert "email" not in repo.get_user(5)
    assert repo.get_user(5, include_email=True)["email"] == "eve@example.com"
    assert "email" not in repo.get_user(5)


def test_identical_calls_cached():
    calls = []

    @memoize
    def f(a, b=0):
        calls.append((a, b))
        return a + b

    assert f(1, b=2) == 3
    assert f(1, b=2) == 3
    assert f(1) == 1
    assert calls == [(1, 2), (1, 0)]
