"""Optimistic concurrency checks for records edited by several users."""

from datetime import datetime, timezone


class StaleRecordError(Exception):
    """The record changed after the caller last read it."""


def _as_utc(value: datetime) -> datetime:
    # SQLite drops tzinfo; every timestamp CCR stores is UTC.
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def ensure_not_stale(record, expected_updated_at: datetime | None) -> None:
    """Raise StaleRecordError when the caller edits an outdated version.

    The record must already be locked and freshly read from the database.
    """
    if expected_updated_at is None:
        return
    if _as_utc(record.updated_at) != _as_utc(expected_updated_at):
        raise StaleRecordError(
            "This record was changed by someone else. Reload it and try again."
        )
