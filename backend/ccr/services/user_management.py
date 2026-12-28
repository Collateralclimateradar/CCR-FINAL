"""Create, change and secure user accounts, with an audit event for each."""

import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ccr.core.security import hash_password, verify_password
from ccr.models import Organization, User, UserRole
from ccr.services import two_step
from ccr.services.audit import record_audit_event
from ccr.services.timestamps import as_utc

TEMPORARY_PASSWORD_LIFE = timedelta(days=3)

MIN_PASSWORD_LENGTH = 12
MIN_DISTINCT_CHARACTERS = 5
MIN_UNGUESSABLE_CHARACTERS = 6

# What people add to a password without making it harder to guess.
COMMON_PARTS = (
    "password", "passw0rd", "p@ssw0rd", "p@ssword", "welcome", "qwerty",
    "letmein", "changeme", "admin", "climate", "radar", "collateral", "ccr",
    "bank", "emirates", "dubai", "abudhabi", "sharjah", "uae",
    "123456789", "12345678", "1234567", "123456", "12345", "1234", "123",
    *(str(year) for year in range(2015, 2036)),
)


class UserManagementError(Exception):
    """Base error for account changes."""


class UserNotFoundError(UserManagementError):
    """The account is not in this organization."""


class UserConflictError(UserManagementError):
    """The change conflicts with existing accounts or access rules."""


class WeakPasswordError(UserManagementError):
    """The new password does not meet the policy."""


class WrongPasswordError(UserManagementError):
    """The current password is incorrect."""


def _snapshot(user: User) -> dict:
    return {
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role,
        "is_active": user.is_active,
    }


def _set_temporary_password(user: User) -> str:
    password = secrets.token_urlsafe(15)
    user.password_hash = hash_password(password)
    user.must_change_password = True
    user.temporary_password_expires_at = (
        datetime.now(timezone.utc) + TEMPORARY_PASSWORD_LIFE
    )
    return password


def temporary_password_expired(user: User) -> bool:
    expires_at = user.temporary_password_expires_at
    return (
        user.must_change_password
        and expires_at is not None
        and as_utc(expires_at) <= datetime.now(timezone.utc)
    )


def _replace_password(
    db: Session, user: User, actor_user_id: uuid.UUID
) -> str:
    """Issue a temporary password and end the sessions of the user."""

    temporary_password = _set_temporary_password(user)
    user.token_version += 1
    record_audit_event(
        db,
        organization_id=user.organization_id,
        actor_user_id=actor_user_id,
        action="user.password_reset",
        entity_type="user",
        entity_id=user.id,
    )
    return temporary_password


def renew_first_password(
    db: Session,
    *,
    organization_id: uuid.UUID,
    email: str,
    actor_user_id: uuid.UUID,
) -> tuple[User, str] | None:
    """For a bank administrator who has not chosen a password yet.

    Accounts with their own password are left alone, so that CCR cannot take
    over the account of a bank. The caller commits.
    """

    user = db.scalars(
        select(User)
        .where(
            User.organization_id == organization_id,
            func.lower(User.email) == email.lower(),
            User.role == UserRole.ADMIN.value,
            User.is_active,
            User.must_change_password,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()
    if user is None:
        return None
    return user, _replace_password(db, user, actor_user_id)


def list_users(db: Session, organization_id: uuid.UUID) -> list[User]:
    return list(
        db.scalars(
            select(User)
            .where(
                User.organization_id == organization_id,
                User.role != UserRole.PLATFORM_ADMIN.value,
            )
            .order_by(User.email)
        )
    )


def add_user(
    db: Session,
    *,
    organization_id: uuid.UUID,
    email: str,
    full_name: str,
    role: str,
    actor_user_id: uuid.UUID,
) -> tuple[User, str]:
    """Add an account with a temporary password. The caller commits."""

    email = email.strip().lower()

    if db.scalar(select(User.id).where(func.lower(User.email) == email)):
        raise UserConflictError("This email address cannot be used.")

    user = User(
        organization_id=organization_id,
        email=email,
        full_name=full_name,
        role=role,
    )
    temporary_password = _set_temporary_password(user)
    db.add(user)

    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise UserConflictError("This email address cannot be used.") from exc

    record_audit_event(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        action="user.created",
        entity_type="user",
        entity_id=user.id,
        after_data=_snapshot(user),
    )
    return user, temporary_password


def _lock_managed_user(
    db: Session,
    *,
    organization_id: uuid.UUID,
    user_id: uuid.UUID,
    actor_user_id: uuid.UUID,
) -> User:
    """Lock an account, after confirming that the actor is still an admin.

    Account changes of one organization run one at a time. Otherwise two
    administrators could remove each other and leave the bank with none.
    """

    db.execute(
        select(Organization.id)
        .where(Organization.id == organization_id)
        .with_for_update()
    )
    actor = db.scalars(
        select(User)
        .where(User.id == actor_user_id)
        .execution_options(populate_existing=True)
    ).one()
    if not actor.is_active or actor.role != UserRole.ADMIN.value:
        raise UserConflictError("Your account can no longer manage users.")

    user = db.scalars(
        select(User)
        .where(
            User.id == user_id,
            User.organization_id == organization_id,
            User.role != UserRole.PLATFORM_ADMIN.value,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()
    if user is None:
        raise UserNotFoundError("User not found.")
    return user


def update_user(
    db: Session,
    *,
    organization_id: uuid.UUID,
    user_id: uuid.UUID,
    changes: dict,
    actor_user_id: uuid.UUID,
) -> User:
    """Change a name, role or active flag."""

    user = _lock_managed_user(
        db,
        organization_id=organization_id,
        user_id=user_id,
        actor_user_id=actor_user_id,
    )
    before = _snapshot(user)
    changes = {
        field: value
        for field, value in changes.items()
        if getattr(user, field) != value
    }

    if not changes:
        db.rollback()
        return user

    if user.id == actor_user_id and {"role", "is_active"} & set(changes):
        db.rollback()
        raise UserConflictError(
            "You cannot change your own role or deactivate yourself."
        )

    for field, value in changes.items():
        setattr(user, field, value)

    if "is_active" in changes:
        # Tokens from before a deactivation stay invalid afterwards.
        user.token_version += 1

    record_audit_event(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        action="user.updated",
        entity_type="user",
        entity_id=user.id,
        before_data=before,
        after_data=_snapshot(user),
    )
    db.commit()
    db.refresh(user)
    return user


def reset_password(
    db: Session,
    *,
    organization_id: uuid.UUID,
    user_id: uuid.UUID,
    actor_user_id: uuid.UUID,
) -> tuple[User, str]:
    """Issue a temporary password and end the user's sessions."""

    user = _lock_managed_user(
        db,
        organization_id=organization_id,
        user_id=user_id,
        actor_user_id=actor_user_id,
    )
    if user.id == actor_user_id:
        db.rollback()
        raise UserConflictError("Use change password for your own account.")

    temporary_password = _replace_password(db, user, actor_user_id)
    db.commit()
    db.refresh(user)
    return user, temporary_password


def reset_two_step(
    db: Session,
    *,
    organization_id: uuid.UUID,
    user_id: uuid.UUID,
    actor: User,
) -> User:
    """Forget the lost phone of a colleague and end their sessions."""

    user = _lock_managed_user(
        db,
        organization_id=organization_id,
        user_id=user_id,
        actor_user_id=actor.id,
    )
    if user.id == actor.id:
        db.rollback()
        raise UserConflictError("Use your account page for your own phone.")
    two_step.reset(db, user, actor)
    db.commit()
    db.refresh(user)
    return user


def check_new_password(user: User, password: str) -> None:
    """Raise WeakPasswordError for a password that others could guess."""

    if len(password) < MIN_PASSWORD_LENGTH:
        raise WeakPasswordError(
            f"Use at least {MIN_PASSWORD_LENGTH} characters."
        )
    if len(set(password)) < MIN_DISTINCT_CHARACTERS:
        raise WeakPasswordError("The password repeats too few characters.")
    if password.strip().lower() == user.email.lower():
        raise WeakPasswordError("The password cannot be your email address.")

    own_words = re.split(
        r"\W+", f"{user.email.split('@')[0]} {user.full_name}".lower()
    )
    rest = password.lower()
    for word in (*COMMON_PARTS, *(w for w in own_words if len(w) >= 3)):
        rest = rest.replace(word, "")
    # What is left is what somebody would have to guess.
    if len(re.sub(r"[\W_]", "", rest)) < MIN_UNGUESSABLE_CHARACTERS:
        raise WeakPasswordError("The password is too easy to guess.")


def change_own_password(
    db: Session,
    *,
    user: User,
    current_password: str,
    new_password: str,
) -> User:
    """Replace the caller's password and end their other sessions."""

    if not verify_password(user.password_hash, current_password):
        raise WrongPasswordError("The current password is incorrect.")

    check_new_password(user, new_password)
    if new_password == current_password:
        raise WeakPasswordError("Choose a password you are not using now.")

    user.password_hash = hash_password(new_password)
    user.must_change_password = False
    user.temporary_password_expires_at = None
    user.token_version += 1

    record_audit_event(
        db,
        organization_id=user.organization_id,
        actor_user_id=user.id,
        action="user.password_changed",
        entity_type="user",
        entity_id=user.id,
    )
    return user
