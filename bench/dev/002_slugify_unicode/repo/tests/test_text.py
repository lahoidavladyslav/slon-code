from blog.text import excerpt, slugify


def test_slugify_basic():
    assert slugify("Hello, World!  Again") == "hello-world-again"


def test_excerpt():
    assert excerpt("short") == "short"
