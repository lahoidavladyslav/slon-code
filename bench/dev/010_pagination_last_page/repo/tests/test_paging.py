from search.paging import paginate


def test_first_page():
    p = paginate(list(range(20)), 1)
    assert p.items == list(range(10))
    assert p.has_next
