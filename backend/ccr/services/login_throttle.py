"""Slow down password guessing.

Attempts are counted per email address in the database, so the limit holds
across application instances and restarts. Unknown addresses are counted the
same way, so the limit does not reveal which accounts exist.
"""

import hashlib
import math
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ccr.models import LoginThrottle
from ccr.services.timestamps import as_utc

MAX_FAILURES = 10
WINDOW = timedelta(minutes=15)


class TooManyAttemptsError(Exception):
    """Raised while an address is blocked."""

    def __init__(self, retry_after_seconds: int):
        super().__init__("Too many sign-in attempts.")
        self.retry_after_seconds = retry_after_seconds


def _key(email: str) -> str:
    return hashlib.sha256(email.strip().lower().encode()).hexdigest()


def register_attempt(db: Session, email: str) -> None:
    """Count an attempt before the password is checked, and commit.

    Counting first means that many parallel guesses cannot pass the limit.
    """

    now = datetime.now(timezone.utc)
    key = _key(email)

    db.execute(
        delete(LoginThrottle).where(
            LoginThrottle.window_started_at <= now - WINDOW
        )
    )

    row = _lock(db, key)
    if row is None:
        try:
            with db.begin_nested():
                db.add(
                    LoginThrottle(key=key, attempts=1, window_started_at=now)
                )
            db.commit()
            return
        except IntegrityError:
            # Another request created the row at the same moment.
            row = _lock(db, key)

    if row is not None and row.attempts >= MAX_FAILURES:
        remaining = as_utc(row.window_started_at) + WINDOW - now
        db.commit()
        raise TooManyAttemptsError(
            max(1, math.ceil(remaining.total_seconds()))
        )

    if row is not None:
        row.attempts += 1
    db.commit()


def _lock(db: Session, key: str) -> LoginThrottle | None:
    return db.scalars(
        select(LoginThrottle)
        .where(LoginThrottle.key == key)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()


def clear_attempts(db: Session, email: str) -> None:
    """Forget earlier failures after a correct password. Does not commit."""

    db.execute(delete(LoginThrottle).where(LoginThrottle.key == _key(email)))
