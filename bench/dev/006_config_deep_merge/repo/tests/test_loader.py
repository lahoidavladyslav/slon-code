from settings.loader import load


def test_empty_config_gives_defaults():
    assert load("")["database"]["host"] == "localhost"
