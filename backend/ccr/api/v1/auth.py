
"""Login routes. These are NOT development-only: they are always available."""
import logging

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from ccr.api.auth_deps import get_signed_in_user
from ccr.core.config import get_settings
from ccr.core.security import (
    AuthNotConfiguredError,
    create_access_token,
    verify_password,
)
from ccr.db.session import get_db
from ccr.models import Organization, User
from ccr.schemas.auth import (
    ChangePasswordRequest,
    CurrentUser,
    LoginRequest,
    TokenResponse,
)
from ccr.services.audit import record_audit_event
from ccr.services.login_throttle import (
    TooManyAttemptsError,
    clear_attempts,
    register_attempt,
)
from ccr.services.user_management import (
    WeakPasswordError,
    WrongPasswordError,
    change_own_password,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])


def _bad_login() -> HTTPException:
    return HTTPException(status_code=401, detail="Invalid email or password.")


def _count_attempt(db: Session, email: str) -> None:
    try:
        register_attempt(db, email)
    except TooManyAttemptsError as exc:
        logger.warning("Password attempts are blocked for one account.")
        raise HTTPException(
            status_code=429,
            detail="Too many attempts. Try again later.",
            headers={"Retry-After": str(exc.retry_after_seconds)},
        ) from exc


def _record(db: Session, user: User, action: str) -> None:
    record_audit_event(
        db,
        organization_id=user.organization_id,
        actor_user_id=user.id,
        action=action,
        entity_type="user",
        entity_id=user.id,
    )


def _record_failed_sign_in(db: Session, user: User) -> None:
    # The limit on attempts also limits this.
    _record(db, user, "user.sign_in_failed")
    db.commit()


def _issue_token(user: User) -> TokenResponse:
    settings = get_settings()

    try:
        token = create_access_token(
            user.id,
            settings,
            token_version=user.token_version,
        )
    except AuthNotConfiguredError:
        logger.error("Login is not configured: JWT_SECRET is missing or too short.")
        raise HTTPException(
            status_code=503,
            detail="Authentication is not configured.",
        )

    return TokenResponse(
        access_token=token,
        expires_in=settings.jwt_expire_minutes * 60,
    )


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    _count_attempt(db, payload.email)

    stmt = select(User).where(func.lower(User.email) == payload.email.lower())
    user = db.scalars(stmt).first()

    # Always verify a hash, including when the user does not exist.
    password_ok = verify_password(
        user.password_hash if user else None,
        payload.password,
    )

    if user is not None and not password_ok:
        # The bank should see it. Recording it before the answer would take
        # longer than for an unknown address, and show that this one exists.
        refused = _bad_login()
        return JSONResponse(
            status_code=refused.status_code,
            content={"detail": refused.detail},
            background=BackgroundTask(_record_failed_sign_in, db, user),
        )

    if user is None or not password_ok or not user.is_active:
        raise _bad_login()

    organization = db.get(Organization, user.organization_id)
    if organization is None or not organization.is_active:
        raise _bad_login()

    token = _issue_token(user)
    clear_attempts(db, payload.email)
    _record(db, user, "user.signed_in")
    db.commit()
    return token


@router.post("/logout", status_code=204)
def logout(
    user: User = Depends(get_signed_in_user),
    db: Session = Depends(get_db),
):
    """End every session of the caller, so that no copied token still works."""

    user.token_version = User.token_version + 1
    _record(db, user, "user.signed_out")
    db.commit()


@router.get("/me", response_model=CurrentUser)
def read_me(
    user: User = Depends(get_signed_in_user),
    db: Session = Depends(get_db),
):
    return {
        **{
            field: getattr(user, field)
            for field in CurrentUser.model_fields
            if field != "organization_name"
        },
        "organization_name": db.get(Organization, user.organization_id).name,
    }


@router.post("/change-password", response_model=TokenResponse)
def change_password(
    payload: ChangePasswordRequest,
    user: User = Depends(get_signed_in_user),
    db: Session = Depends(get_db),
):
    """Change the caller's password and return a token for the new session."""

    _count_attempt(db, user.email)

    try:
        change_own_password(
            db,
            user=user,
            current_password=payload.current_password,
            new_password=payload.new_password,
        )
    except WrongPasswordError as exc:
        # Not 401: the session itself is still valid.
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except WeakPasswordError as exc:
        # The current password was right, so this was not a guess.
        clear_attempts(db, user.email)
        db.commit()
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    clear_attempts(db, user.email)
    db.commit()
    db.refresh(user)
    return _issue_token(user)
