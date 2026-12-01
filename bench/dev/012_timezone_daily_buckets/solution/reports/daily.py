from collections import Counter

from reports.timeutil import to_datetime


def daily_counts(events, tz):
    """Count events per local day in timezone tz. events: iterable of unix timestamps."""
    counts = Counter()
    for ts in events:
        day = to_datetime(ts).astimezone(tz).date()
        counts[day.isoformat()] += 1
    return dict(sorted(counts.items()))
