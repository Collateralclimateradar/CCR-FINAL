"""Slow down password guessing.

Attempts are counted in the database, so the limits hold across application
instances and restarts. Unknown email addresses are counted the same way, so
the limits do not reveal which accounts exist.

A sign-in counts against three limits:

- the account from one network address. Somebody else who guesses blocks
  their own address, not the owner of the account;
- the network address, so that one bot cannot try many accounts;
- the account from all addresses together, for bots that use many. An address
  from which the owner signed in during the last month is exempt from it.

Without a trustworthy network address, the first limit covers the account.
"""

import hashlib
import ipaddress
import math
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ccr.models import LoginThrottle
from ccr.services.timestamps import as_utc

MAX_FAILURES = 10
# Higher, because the staff of a bank can share one address. Only sign-ins
# that fail count.
MAX_PER_ADDRESS = 100
MAX_PER_ACCOUNT = 100
WINDOW = timedelta(minutes=15)
KNOWN_ADDRESS_LIFE = timedelta(days=30)
CLEAN_UP_ROWS = 200


class TooManyAttemptsError(Exception):
    """Raised while an address is blocked."""

    def __init__(self, retry_after_seconds: int):
        super().__init__("Too many sign-in attempts.")
        self.retry_after_seconds = retry_after_seconds


def network_address(value: str | None) -> str | None:
    """A usable address, or None. IPv6 users own a whole /64 network."""

    try:
        address = ipaddress.ip_address((value or "").strip())
    except ValueError:
        return None
    if address.version == 6:
        if address.ipv4_mapped:
            return str(address.ipv4_mapped)
        return str(ipaddress.ip_network((address, 64), strict=False))
    return str(address)


def _key(kind: str, *parts: str) -> str:
    return hashlib.sha256("|".join((kind, *parts)).encode()).hexdigest()


def _account(email: str) -> str:
    return email.strip().lower()


# ---------- Sign-in ----------

def register_sign_in(db: Session, email: str, address: str | None) -> None:
    """Count an attempt before the password is checked, and commit.

    Counting first means that many parallel guesses cannot pass the limit.
    """

    account = _account(email)
    _clean_up(db)
    if address is None:
        _count(db, _key("account", account), MAX_FAILURES)
        return
    # The narrow limit first: a blocked guess uses up nothing else.
    _count(db, _key("pair", account, address), MAX_FAILURES)
    _count(db, _key("address", address), MAX_PER_ADDRESS)
    if not _is_known(db, account, address):
        _count(db, _key("all", account), MAX_PER_ACCOUNT)


def take_back_sign_in(db: Session, email: str, address: str | None) -> None:
    """The password was not checked, so it was no guess. Commits."""

    account = _account(email)
    keys = [_key("account", account)] if address is None else [
        _key("pair", account, address),
        _key("address", address),
    ]
    if address is not None and not _is_known(db, account, address):
        keys.append(_key("all", account))
    for key in keys:
        _uncount(db, key)
        db.commit()


def accept_sign_in(db: Session, email: str, address: str | None) -> None:
    """Forget earlier failures after a correct sign-in. Does not commit."""

    account = _account(email)
    _forget(db, _key("account", account), _key("code", account))
    if address is None:
        return
    _forget(db, _key("pair", account, address))
    # Only this one. Otherwise a bot could sign in to an account of its own
    # from time to time, and go on with the others.
    _uncount(db, _key("address", address))
    if not _is_known(db, account, address):
        _uncount(db, _key("all", account))
    _remember(db, account, address)


# ---------- Other guesses ----------

def register_attempt(db: Session, kind: str, email: str) -> None:
    """Count a guess at a code, or at the password by a signed-in user."""

    _count(db, _key(kind, _account(email)), MAX_FAILURES)


def clear_attempts(db: Session, kind: str, email: str) -> None:
    """Forget earlier failures. Does not commit."""

    _forget(db, _key(kind, _account(email)))


# ---------- Rows ----------

def _count(db: Session, key: str, limit: int) -> None:
    now = datetime.now(timezone.utc)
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

    if row is not None:
        ends_at = as_utc(row.window_started_at) + WINDOW
        if ends_at <= now:
            row.attempts = 0
            row.window_started_at = now
        elif row.attempts >= limit:
            db.commit()
            raise TooManyAttemptsError(
                max(1, math.ceil((ends_at - now).total_seconds()))
            )
        row.attempts += 1
    db.commit()


def _uncount(db: Session, key: str) -> None:
    db.execute(
        update(LoginThrottle)
        .where(LoginThrottle.key == key, LoginThrottle.attempts > 0)
        .values(attempts=LoginThrottle.attempts - 1)
        .execution_options(synchronize_session=False)
    )


def _forget(db: Session, *keys: str) -> None:
    for key in keys:
        db.execute(delete(LoginThrottle).where(LoginThrottle.key == key))


def _clean_up(db: Session) -> None:
    # Rows that another request holds are left to it. Waiting for each other
    # could end in a deadlock after a flood.
    old = db.scalars(
        select(LoginThrottle.key)
        .where(
            LoginThrottle.window_started_at
            <= datetime.now(timezone.utc) - WINDOW
        )
        .limit(CLEAN_UP_ROWS)
        .with_for_update(skip_locked=True)
    ).all()
    if old:
        db.execute(delete(LoginThrottle).where(LoginThrottle.key.in_(old)))
    db.commit()


def _known_key(account: str, address: str) -> str:
    return _key("known", account, address)


def _is_known(db: Session, account: str, address: str) -> bool:
    started_at = db.scalar(
        select(LoginThrottle.window_started_at)
        .where(LoginThrottle.key == _known_key(account, address))
    )
    return (
        started_at is not None
        and as_utc(started_at) + WINDOW > datetime.now(timezone.utc)
    )


def _remember(db: Session, account: str, address: str) -> None:
    key = _known_key(account, address)
    # Dated ahead, so that the row is cleaned up when the month is over.
    until = datetime.now(timezone.utc) + KNOWN_ADDRESS_LIFE - WINDOW
    row = _lock(db, key)
    if row is not None:
        row.window_started_at = until
        return
    try:
        with db.begin_nested():
            db.add(LoginThrottle(key=key, attempts=0, window_started_at=until))
    except IntegrityError:
        # The same person signed in twice at the same moment.
        pass


def _lock(db: Session, key: str) -> LoginThrottle | None:
    return db.scalars(
        select(LoginThrottle)
        .where(LoginThrottle.key == key)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()
