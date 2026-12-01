import json

from settings.merge import deep_merge

DEFAULTS = {"database": {"host": "localhost", "port": 5432}, "debug": False}


def load(text):
    user = json.loads(text) if text.strip() else {}
    return deep_merge(DEFAULTS, user)
