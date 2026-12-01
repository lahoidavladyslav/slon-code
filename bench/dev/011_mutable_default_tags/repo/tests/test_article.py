from cms.article import Article


def test_tagging():
    a = Article("x").tag("Python", " Web ")
    assert a.tags == ["python", "web"]
