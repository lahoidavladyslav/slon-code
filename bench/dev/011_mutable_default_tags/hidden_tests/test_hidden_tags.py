from cms.article import Article


def test_new_articles_start_empty():
    Article("a").tag("python")
    assert Article("b").tags == []
    assert Article("c").tags == []


def test_given_list_not_shared_or_mutated():
    shared = ["news"]
    a = Article("a", shared)
    b = Article("b", shared)
    a.tag("sport")
    assert b.tags == ["news"]
    assert shared == ["news"]


def test_dedupe_still_works():
    assert Article("a").tag("x", "X", " x ").tags == ["x"]
