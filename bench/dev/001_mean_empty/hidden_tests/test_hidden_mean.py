from stats.basic import mean, median


def test_empty_is_none():
    assert mean([]) is None


def test_regular_values():
    assert mean([1, 2, 3, 4]) == 2.5
    assert mean([5]) == 5


def test_median_untouched():
    assert median([]) is None
    assert median([4, 1, 3, 2]) == 2.5
