"""User management for bank administrators."""

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ccr.api.auth_deps import require_roles
from ccr.api.deps import get_authorized_organization_or_404
from ccr.db.session import get_db
from ccr.models import Organization, User, UserRole
from ccr.schemas.auth import SignInPolicy
from ccr.schemas.user import (
    UserCreate,
    UserRead,
    UserUpdate,
    UserWithTemporaryPassword,
)
from ccr.services import two_step
from ccr.services.audit import record_audit_event
from ccr.services.user_management import (
    UserConflictError,
    UserManagementError,
    UserNotFoundError,
    add_user,
    list_users,
    reset_password,
    reset_two_step,
    update_user,
)

router = APIRouter(
    prefix="/organizations/{organization_id}/users",
    tags=["users"],
)
policy_router = APIRouter(
    prefix="/organizations/{organization_id}/sign-in-policy",
    tags=["users"],
)

require_admin = require_roles(UserRole.ADMIN)


def user_http_error(exc: UserManagementError) -> HTTPException:
    status_code = {UserNotFoundError: 404, UserConflictError: 409}[type(exc)]
    return HTTPException(status_code=status_code, detail=str(exc))


@router.get("", response_model=list[UserRead])
def read_users(
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
    user: User = Depends(require_admin),
):
    return list_users(db, org.id)


@router.post("", response_model=UserWithTemporaryPassword, status_code=201)
def create_user(
    payload: UserCreate,
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
    user: User = Depends(require_admin),
):
    """Create an account. The temporary password is returned only here."""

    try:
        created, temporary_password = add_user(
            db,
            organization_id=org.id,
            actor_user_id=user.id,
            **payload.model_dump(),
        )
    except UserManagementError as exc:
        raise user_http_error(exc) from exc

    db.commit()
    db.refresh(created)
    return {"user": created, "temporary_password": temporary_password}


@router.patch("/{user_id}", response_model=UserRead)
def change_user(
    user_id: uuid.UUID,
    payload: UserUpdate,
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
    user: User = Depends(require_admin),
):
    try:
        return update_user(
            db,
            organization_id=org.id,
            user_id=user_id,
            changes=payload.model_dump(exclude_unset=True),
            actor_user_id=user.id,
        )
    except UserManagementError as exc:
        raise user_http_error(exc) from exc


@router.post(
    "/{user_id}/reset-password",
    response_model=UserWithTemporaryPassword,
)
def reset_user_password(
    user_id: uuid.UUID,
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
    user: User = Depends(require_admin),
):
    try:
        changed, temporary_password = reset_password(
            db,
            organization_id=org.id,
            user_id=user_id,
            actor_user_id=user.id,
        )
    except UserManagementError as exc:
        raise user_http_error(exc) from exc

    return {"user": changed, "temporary_password": temporary_password}


@router.post("/{user_id}/reset-two-step", response_model=UserRead)
def reset_user_two_step(
    user_id: uuid.UUID,
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
    user: User = Depends(require_admin),
):
    """For a colleague who lost their phone and recovery codes."""

    try:
        return reset_two_step(
            db, organization_id=org.id, user_id=user_id, actor=user
        )
    except UserManagementError as exc:
        raise user_http_error(exc) from exc


@policy_router.get("", response_model=SignInPolicy)
def read_sign_in_policy(
    org: Organization = Depends(get_authorized_organization_or_404),
    user: User = Depends(require_admin),
):
    return {"require_two_step": org.require_two_step}


@policy_router.patch("", response_model=SignInPolicy)
def change_sign_in_policy(
    payload: SignInPolicy,
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
    user: User = Depends(require_admin),
):
    """Decide whether all staff need two-step sign-in."""

    if payload.require_two_step and not two_step.is_configured():
        raise HTTPException(status_code=503, detail=two_step.NOT_CONFIGURED)

    before = org.require_two_step
    if payload.require_two_step != before:
        org.require_two_step = payload.require_two_step
        record_audit_event(
            db,
            organization_id=org.id,
            actor_user_id=user.id,
            action="organization.sign_in_policy_updated",
            entity_type="organization",
            entity_id=org.id,
            before_data={"require_two_step": before},
            after_data={"require_two_step": payload.require_two_step},
        )
        db.commit()
    return payload
