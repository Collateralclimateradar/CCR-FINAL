"""Password hashing and login tokens.

- Passwords are hashed with Argon2. The plain password is never stored.
- Tokens are signed JWTs that carry the user id and a token version. Role and
  organization are always read from the database, so changes take effect
  immediately. A token stops working once the user's version increases.
"""
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from ccr.core.config import Settings

JWT_ALGORITHM = "HS256"
JWT_ISSUER = "climate-guard-ai"
MIN_SECRET_LENGTH = 32


class AuthNotConfiguredError(RuntimeError):
    """JWT_SECRET is missing or too short, so login must stay disabled."""


class ServerBusyError(RuntimeError):
    """Too many requests wait for the same scarce part of the server."""


class InvalidTokenError(Exception):
    """The token is missing a field, expired, forged, or malformed."""


_hasher = PasswordHasher()
# Hashing one password needs 64 MB. Without a limit, a flood of sign-ins would
# use up the memory of the server. The others wait for their turn.
_hashing = threading.BoundedSemaphore(2)
# Each one that waits also holds a thread and a database connection. When these
# places are taken, more sign-ins are refused, so that signed-in users can work.
_places = threading.BoundedSemaphore(8)
# Used to spend the same time when the email is unknown (hides which emails exist).
_DUMMY_HASH = _hasher.hash("dummy-password-used-only-for-timing")


@contextmanager
def _turn() -> Iterator[None]:
    places = _places
    if not places.acquire(blocking=False):
        raise ServerBusyError()
    try:
        with _hashing:
            yield
    finally:
        places.release()


def hash_password(password: str) -> str:
    with _turn():
        return _hasher.hash(password)


def verify_password(stored_hash: str | None, password: str) -> bool:
    """True only if the password matches. Bad input never raises."""
    hash_to_check = stored_hash or _DUMMY_HASH
    try:
        with _turn():
            matches = _hasher.verify(hash_to_check, password)
    except (VerificationError, InvalidHashError):
        return False
    return bool(matches) and stored_hash is not None


def _secret(settings: Settings) -> str:
    if len(settings.jwt_secret) < MIN_SECRET_LENGTH:
        raise AuthNotConfiguredError(
            "JWT_SECRET must be set to at least 32 characters to enable login."
        )
    return settings.jwt_secret


def create_access_token(
    user_id: uuid.UUID,
    settings: Settings,
    now: datetime | None = None,
    token_version: int = 0,
) -> str:
    issued_at = now or datetime.now(timezone.utc)
    expires_at = issued_at + timedelta(minutes=settings.jwt_expire_minutes)
    payload = {
        "sub": str(user_id),
        "iss": JWT_ISSUER,
        "ver": token_version,
        "iat": int(issued_at.timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    return jwt.encode(payload, _secret(settings), algorithm=JWT_ALGORITHM)


def decode_access_token(token: str, settings: Settings) -> uuid.UUID:
    """Return the user id inside a valid token, or raise InvalidTokenError."""
    return decode_token_identity(token, settings)[0]


def decode_token_identity(
    token: str, settings: Settings
) -> tuple[uuid.UUID, int]:
    """Return the user id and token version inside a valid token."""
    secret = _secret(settings)
    try:
        claims = jwt.decode(
            token,
            secret,
            algorithms=[JWT_ALGORITHM],
            issuer=JWT_ISSUER,
            options={"require": ["exp", "iat", "sub", "iss"]},
        )
        # Tokens issued before versions existed count as version 0.
        return uuid.UUID(claims["sub"]), int(claims.get("ver", 0))
    except (jwt.PyJWTError, ValueError, KeyError, TypeError) as exc:
        raise InvalidTokenError("Invalid token.") from exc
