import pytest

from search.paging import paginate


def test_partial_last_page():
    items = list(range(23))
    assert paginate(items, 1).total_pages == 3
    last = paginate(items, 3)
    assert last.items == [20, 21, 22]
    assert not last.has_next
    assert paginate(items, 2).has_next


def test_exact_multiple():
    items = list(range(20))
    assert paginate(items, 2).total_pages == 2
    assert not paginate(items, 2).has_next


def test_empty_and_small():
    assert paginate([], 1).total_pages == 0 or paginate([], 1).total_pages == 1
    assert paginate([], 1).items == []
    assert not paginate([], 1).has_next
    assert paginate([1], 1, per_page=5).total_pages == 1


def test_past_the_end():
    assert paginate(list(range(5)), 9).items == []


def test_invalid():
    with pytest.raises(ValueError):
        paginate([1], 0)
