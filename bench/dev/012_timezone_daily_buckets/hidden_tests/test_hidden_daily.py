from datetime import datetime, timedelta, timezone

from reports.daily import daily_counts

NY = timezone(timedelta(hours=-5))
KYIV = timezone(timedelta(hours=2))


def ts(y, mo, d, h, mi, tz):
    return int(datetime(y, mo, d, h, mi, tzinfo=tz).timestamp())


def test_late_evening_stays_on_local_day():
    events = [ts(2024, 3, 10, 23, 30, NY), ts(2024, 3, 10, 9, 0, NY), ts(2024, 3, 11, 0, 10, NY)]
    assert daily_counts(events, NY) == {"2024-03-10": 2, "2024-03-11": 1}


def test_positive_offset():
    events = [ts(2024, 1, 1, 0, 30, KYIV), ts(2023, 12, 31, 23, 59, KYIV)]
    assert daily_counts(events, KYIV) == {"2023-12-31": 1, "2024-01-01": 1}


def test_utc_unchanged():
    assert daily_counts([1710072000, 1710072001], timezone.utc) == {"2024-03-10": 2}


def test_sorted_keys():
    events = [ts(2024, 5, 2, 12, 0, NY), ts(2024, 5, 1, 12, 0, NY)]
    assert list(daily_counts(events, NY)) == ["2024-05-01", "2024-05-02"]
