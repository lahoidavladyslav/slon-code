from datetime import datetime, timezone


def to_datetime(ts):
    """Unix seconds -> aware datetime in UTC."""
    return datetime.fromtimestamp(ts, tz=timezone.utc)
