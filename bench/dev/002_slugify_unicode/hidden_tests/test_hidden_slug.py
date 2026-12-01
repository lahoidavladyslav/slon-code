import re

import pytest

from blog.text import slugify


@pytest.mark.parametrize(
    ("title", "slug"),
    [
        ("Hello, World!  Again", "hello-world-again"),
        ("  Python 3.12 is out ", "python-3-12-is-out"),
        ("--Already-dashed--", "already-dashed"),
        ("C'est la vie", "c-est-la-vie"),
        ("simple", "simple"),
    ],
)
def test_slugify(title, slug):
    assert slugify(title) == slug


def test_only_allowed_chars():
    s = slugify("What?! A *weird* title (2024) & more...")
    assert re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", s)
