from datetime import timezone

from reports.daily import daily_counts


def test_utc():
    # 2024-03-10 12:00 UTC
    assert daily_counts([1710072000], timezone.utc) == {"2024-03-10": 1}
