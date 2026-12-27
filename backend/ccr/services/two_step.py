"""Two-step sign-in: a code from an authenticator app after the password.

The codes follow RFC 6238 (TOTP), so any authenticator app works and nothing
is sent to another company. The secret is encrypted in the database. Recovery
codes are long and random, so a plain hash of them is enough.
"""

import base64
import hashlib
import hmac
import re
import secrets
import time
from datetime import datetime, timezone
from urllib.parse import quote, urlencode

import segno
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy.orm import Session

from ccr.core.config import get_settings
from ccr.models import Organization, User, UserRole
from ccr.services.audit import record_audit_event

MIN_KEY_LENGTH = 32
STEP_SECONDS = 30
RECOVERY_CODES = 10
RECOVERY_CODE_LENGTH = 10
# No 0, 1, 8, I, L, O or B, which are easily confused on paper.
RECOVERY_ALPHABET = "2345679ACDEFGHJKMNPQRSTUVWXYZ"

ALWAYS_REQUIRED = (UserRole.ADMIN.value, UserRole.PLATFORM_ADMIN.value)

NOT_CONFIGURED = "Two-step sign-in is not configured."


class TwoStepNotConfiguredError(RuntimeError):
    """The key is missing, or it is not the one that protected the secret."""


def _now() -> float:
    return time.time()


def is_switched_on() -> bool:
    """The decision of the owner. A missing key is a fault, not a decision."""

    return get_settings().two_step_sign_in


def is_configured() -> bool:
    return is_switched_on() and len(get_settings().mfa_encryption_key) >= MIN_KEY_LENGTH


def setup_required(user: User, organization: Organization) -> bool:
    return (
        not user.mfa_enabled
        and (user.role in ALWAYS_REQUIRED or organization.require_two_step)
        and is_configured()
    )


# ---------- Secrets ----------

def _cipher() -> AESGCM:
    if not is_configured():
        raise TwoStepNotConfiguredError(NOT_CONFIGURED)
    key = get_settings().mfa_encryption_key
    return AESGCM(hashlib.sha256(b"ccr-two-step:" + key.encode()).digest())


def _encrypt(user: User, secret: str) -> str:
    nonce = secrets.token_bytes(12)
    # The user id is part of the seal, so a secret fits one account only.
    sealed = _cipher().encrypt(nonce, secret.encode(), user.id.bytes)
    return base64.b64encode(nonce + sealed).decode()


def _decrypt(user: User) -> str:
    raw = base64.b64decode(user.mfa_secret)
    try:
        return _cipher().decrypt(raw[:12], raw[12:], user.id.bytes).decode()
    except InvalidTag as exc:
        raise TwoStepNotConfiguredError(NOT_CONFIGURED) from exc


def _hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


# ---------- Codes ----------

def code_at(secret: str, step: int) -> str:
    digest = hmac.new(
        base64.b32decode(secret), step.to_bytes(8, "big"), "sha1"
    ).digest()
    start = digest[-1] & 0x0F
    number = int.from_bytes(digest[start:start + 4], "big") & 0x7FFFFFFF
    return f"{number % 1_000_000:06d}"


def _matching_step(user: User, code: str) -> int | None:
    """The time step of a correct code that was not used before."""

    secret = _decrypt(user)
    current = int(_now()) // STEP_SECONDS
    # The clock of the phone may be a little off.
    for step in (current - 1, current, current + 1):
        if user.mfa_last_step is not None and step <= user.mfa_last_step:
            continue
        if hmac.compare_digest(code_at(secret, step), code):
            return step
    return None


def use_code(db: Session, user: User, written: str) -> bool:
    """Check a code and use it up. The caller commits."""

    # Two requests with the same code must not both succeed.
    db.refresh(user, with_for_update=True)
    if user.mfa_secret is None:
        return False

    code = re.sub(r"[\s-]", "", written).upper()
    if len(code) == 6 and code.isdecimal():
        # int() also reads Arabic digits.
        step = _matching_step(user, f"{int(code):06d}")
        if step is None:
            return False
        user.mfa_last_step = step
        return True

    _cipher()
    remaining = [
        stored for stored in user.mfa_recovery_hashes or []
        if not hmac.compare_digest(stored, _hash(code))
    ]
    if len(remaining) == len(user.mfa_recovery_hashes or []):
        return False
    user.mfa_recovery_hashes = remaining
    record(db, user, "user.recovery_code_used")
    return True


# ---------- Turning it on and off ----------

def record(
    db: Session, user: User, action: str, actor: User | None = None
) -> None:
    record_audit_event(
        db,
        organization_id=user.organization_id,
        actor_user_id=(actor or user).id,
        action=action,
        entity_type="user",
        entity_id=user.id,
    )


def begin_setup(db: Session, user: User) -> dict:
    """Prepare a phone. It counts only after enable(). The caller commits."""

    secret = base64.b32encode(secrets.token_bytes(20)).decode()
    user.mfa_secret = _encrypt(user, secret)
    user.mfa_last_step = None

    uri = f"otpauth://totp/CCR:{quote(user.email)}?" + urlencode(
        {"secret": secret, "issuer": "CCR"}
    )
    return {
        "secret": secret,
        "uri": uri,
        "qr": segno.make(uri, error="m").svg_data_uri(
            scale=6, border=4, dark="#000", light="#fff"
        ),
    }


def enable(db: Session, user: User) -> list[str]:
    """Turn it on after a correct code. The caller commits."""

    codes = [
        "".join(
            secrets.choice(RECOVERY_ALPHABET)
            for _ in range(RECOVERY_CODE_LENGTH)
        )
        for _ in range(RECOVERY_CODES)
    ]
    user.mfa_recovery_hashes = [_hash(code) for code in codes]
    user.mfa_enabled_at = datetime.now(timezone.utc)
    # The other sessions were opened with the password alone.
    user.token_version = User.token_version + 1
    record(db, user, "user.two_step_enabled")
    return codes


def clear(user: User) -> None:
    user.mfa_secret = None
    user.mfa_enabled_at = None
    user.mfa_last_step = None
    user.mfa_recovery_hashes = None


def reset(db: Session, user: User, actor: User) -> None:
    """For a lost phone. Ends the sessions too. The caller commits."""

    clear(user)
    user.token_version = User.token_version + 1
    record(db, user, "user.two_step_reset", actor)
