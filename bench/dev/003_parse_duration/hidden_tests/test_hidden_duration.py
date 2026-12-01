from timer.duration import format_duration, parse_duration


def test_minutes():
    assert parse_duration("1h30m") == 5400
    assert parse_duration("2m") == 120
    assert parse_duration("1h 1m 1s") == 3661


def test_roundtrip():
    for s in (59, 60, 3599, 3600, 7322):
        assert parse_duration(format_duration(s)) == s
