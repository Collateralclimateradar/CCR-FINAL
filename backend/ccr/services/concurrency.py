"""Optimistic concurrency checks for records edited by several users."""

from datetime import datetime

from ccr.services.timestamps import as_utc


class StaleRecordError(Exception):
    """The record changed after the caller last read it."""


def ensure_not_stale(record, expected_updated_at: datetime | None) -> None:
    """Raise StaleRecordError when the caller edits an outdated version.

    The record must already be locked and freshly read from the database.
    """
    if expected_updated_at is None:
        return
    if expected_updated_at.tzinfo is None:
        expected_updated_at = as_utc(expected_updated_at)
    # Compared as it is: a time near year 1 cannot be converted to UTC.
    if as_utc(record.updated_at) != expected_updated_at:
        raise StaleRecordError(
            "This record was changed by someone else. Reload it and try again."
        )
