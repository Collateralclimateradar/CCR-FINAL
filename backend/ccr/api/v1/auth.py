
"""Login routes. These are NOT development-only: they are always available."""
import logging
from collections.abc import Callable

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from ccr.api.auth_deps import get_settled_user, get_signed_in_user
from ccr.core.config import get_settings
from ccr.core.security import (
    AuthNotConfiguredError,
    ServerBusyError,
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
    TwoStepDisableRequest,
    TwoStepEnabled,
    TwoStepEnableRequest,
    TwoStepSetup,
    TwoStepSetupRequest,
)
from ccr.services import two_step
from ccr.services.audit import record_audit_event
from ccr.services.login_throttle import (
    TooManyAttemptsError,
    accept_sign_in,
    clear_attempts,
    network_address,
    register_attempt,
    register_sign_in,
    take_back_sign_in,
)
from ccr.services.user_management import (
    WeakPasswordError,
    WrongPasswordError,
    change_own_password,
    temporary_password_expired,
)

logger = logging.getLogger(__name__)

CODE_NEEDED = "Enter the code from your authenticator app."
PASSWORD_EXPIRED = (
    "This temporary password has expired. "
    "Ask your administrator for a new one."
)
WRONG_CODE = "The code is incorrect or was already used."

router = APIRouter(prefix="/auth", tags=["auth"])


def _bad_login() -> HTTPException:
    return HTTPException(status_code=401, detail="Invalid email or password.")


def _count(register: Callable[..., None], db: Session, *values) -> None:
    try:
        register(db, *values)
    except TooManyAttemptsError as exc:
        logger.warning("Password attempts are blocked for one account.")
        raise HTTPException(
            status_code=429,
            detail="Too many attempts. Try again later.",
            headers={"Retry-After": str(exc.retry_after_seconds)},
        ) from exc


def _client_address(request: Request) -> str | None:
    header = get_settings().client_address_header
    return network_address(request.headers.get(header)) if header else None


def _record(db: Session, user: User, action: str) -> None:
    record_audit_event(
        db,
        organization_id=user.organization_id,
        actor_user_id=user.id,
        action=action,
        entity_type="user",
        entity_id=user.id,
    )


def _use_code(db: Session, user: User, code: str) -> bool:
    try:
        return two_step.use_code(db, user, code)
    except two_step.TwoStepNotConfiguredError as exc:
        logger.error("The key of two-step sign-in is missing or has changed.")
        db.rollback()
        raise _two_step_unavailable() from exc


def _two_step_unavailable() -> HTTPException:
    return HTTPException(status_code=503, detail=two_step.NOT_CONFIGURED)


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
def login(
    payload: LoginRequest, request: Request, db: Session = Depends(get_db)
):
    address = _client_address(request)
    _count(register_sign_in, db, payload.email, address)

    stmt = select(User).where(func.lower(User.email) == payload.email.lower())
    user = db.scalars(stmt).first()

    # Always verify a hash, including when the user does not exist.
    try:
        password_ok = verify_password(
            user.password_hash if user else None,
            payload.password,
        )
    except ServerBusyError:
        take_back_sign_in(db, payload.email, address)
        raise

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

    if temporary_password_expired(user):
        raise HTTPException(status_code=401, detail=PASSWORD_EXPIRED)

    if user.mfa_enabled and two_step.is_switched_on():
        if payload.code is None:
            raise HTTPException(status_code=401, detail=CODE_NEEDED)
        # Codes are short, so this limit holds for all addresses together.
        _count(register_attempt, db, "code", user.email)
        if not _use_code(db, user, payload.code):
            _record(db, user, "user.code_failed")
            db.commit()
            raise HTTPException(status_code=401, detail=WRONG_CODE)

    token = _issue_token(user)
    accept_sign_in(db, payload.email, address)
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
    organization = db.get(Organization, user.organization_id)
    return {
        "id": user.id,
        "organization_id": user.organization_id,
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role,
        "organization_name": organization.name,
        "must_change_password": user.must_change_password,
        "mfa_available": two_step.is_configured(),
        "mfa_enabled": user.mfa_enabled,
        "mfa_setup_required": two_step.setup_required(user, organization),
        "recovery_codes_left": len(user.mfa_recovery_hashes or []),
    }


@router.post("/change-password", response_model=TokenResponse)
def change_password(
    payload: ChangePasswordRequest,
    user: User = Depends(get_signed_in_user),
    db: Session = Depends(get_db),
):
    """Change the caller's password and return a token for the new session."""

    _count(register_attempt, db, "own", user.email)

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
        clear_attempts(db, "own", user.email)
        db.commit()
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    clear_attempts(db, "own", user.email)
    db.commit()
    db.refresh(user)
    return _issue_token(user)


def _check_password(db: Session, user: User, password: str) -> None:
    _count(register_attempt, db, "own", user.email)
    if not verify_password(user.password_hash, password):
        # Not 401: the session itself is still valid.
        raise HTTPException(
            status_code=400, detail="The current password is incorrect."
        )


@router.post("/two-step/setup", response_model=TwoStepSetup)
def set_up_two_step(
    payload: TwoStepSetupRequest,
    user: User = Depends(get_settled_user),
    db: Session = Depends(get_db),
):
    """Give the caller a secret for their authenticator app."""

    if not two_step.is_configured():
        raise _two_step_unavailable()
    _check_password(db, user, payload.current_password)
    db.refresh(user, with_for_update=True)
    if user.mfa_enabled:
        db.rollback()
        raise HTTPException(
            status_code=409, detail="Two-step sign-in is already on."
        )

    setup = two_step.begin_setup(db, user)
    clear_attempts(db, "own", user.email)
    db.commit()
    return setup


@router.post("/two-step/enable", response_model=TwoStepEnabled)
def enable_two_step(
    payload: TwoStepEnableRequest,
    user: User = Depends(get_settled_user),
    db: Session = Depends(get_db),
):
    """Turn it on, once a code proves that the app is ready."""

    if user.mfa_enabled:
        raise HTTPException(
            status_code=409, detail="Two-step sign-in is already on."
        )
    if not _use_code(db, user, payload.code):
        db.rollback()
        raise HTTPException(status_code=400, detail=WRONG_CODE)

    codes = two_step.enable(db, user)
    db.commit()
    db.refresh(user)
    token = _issue_token(user)
    return {**token.model_dump(), "recovery_codes": codes}


@router.post("/two-step/disable", status_code=204)
def disable_two_step(
    payload: TwoStepDisableRequest,
    user: User = Depends(get_settled_user),
    db: Session = Depends(get_db),
):
    """Turn it off, for example to move to a new phone."""

    if not user.mfa_enabled:
        raise HTTPException(status_code=409, detail="Two-step sign-in is off.")
    _check_password(db, user, payload.current_password)
    if not _use_code(db, user, payload.code):
        _record(db, user, "user.code_failed")
        db.commit()
        raise HTTPException(status_code=400, detail=WRONG_CODE)

    two_step.clear(user)
    _record(db, user, "user.two_step_disabled")
    clear_attempts(db, "own", user.email)
    db.commit()
