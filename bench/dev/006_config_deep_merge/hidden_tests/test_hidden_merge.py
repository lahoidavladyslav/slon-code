import copy

from settings.loader import DEFAULTS, load
from settings.merge import deep_merge


def test_partial_section():
    cfg = load('{"database": {"port": 6543}}')
    assert cfg == {"database": {"host": "localhost", "port": 6543}, "debug": False}


def test_defaults_not_mutated():
    before = copy.deepcopy(DEFAULTS)
    load('{"database": {"host": "db"}, "debug": true}')
    assert DEFAULTS == before


def test_deep_levels_and_new_keys():
    base = {"a": {"b": {"c": 1, "d": 2}}, "x": 1}
    over = {"a": {"b": {"d": 3, "e": 4}}, "y": 2}
    assert deep_merge(base, over) == {"a": {"b": {"c": 1, "d": 3, "e": 4}}, "x": 1, "y": 2}
    assert base == {"a": {"b": {"c": 1, "d": 2}}, "x": 1}


def test_non_dict_override_replaces():
    assert deep_merge({"a": {"b": 1}}, {"a": 5}) == {"a": 5}
