"""Timestamp normalization at the persistence boundary."""

from datetime import datetime, timezone


def as_utc(value: datetime) -> datetime:
    """Return an aware UTC timestamp.

    Every timestamp CCR stores is UTC, but SQLite drops tzinfo when reading.
    """
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
