import re

_PART = re.compile(r"(\d+)([hms])")
_FACTORS = {"h": 3600, "m": 3600, "s": 1}


def parse_duration(text):
    """Parse strings like '1h30m', '90s', '2h' into seconds."""
    total = 0
    for amount, unit in _PART.findall(text.replace(" ", "")):
        total += int(amount) * _FACTORS[unit]
    return total


def format_duration(seconds):
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    return "".join(f"{v}{u}" for v, u in ((h, "h"), (m, "m"), (s, "s")) if v) or "0s"
