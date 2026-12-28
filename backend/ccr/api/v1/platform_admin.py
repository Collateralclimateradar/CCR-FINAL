"""Protected endpoints for internal CCR platform administrators.

They manage which banks exist. They give no access to a bank's portfolio.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ccr.api.auth_deps import require_platform_admin
from ccr.api.v1.users import user_http_error
from ccr.db.session import get_db
from ccr.models import Organization, User, UserRole
from ccr.schemas.user import (
    AdminCreate,
    AdminEmail,
    BankCreate,
    BankOnboarded,
    BankRead,
    BankUpdate,
    UserWithTemporaryPassword,
)
from ccr.services import two_step
from ccr.services.audit import record_audit_event
from ccr.services.user_management import (
    UserManagementError,
    add_user,
    renew_first_password,
)
router = APIRouter(
    prefix="/platform-admin",
    tags=["platform-admin"],
)


@router.get("/me")
def read_platform_admin(
    user: User = Depends(require_platform_admin),
):
    """Return the authenticated internal platform administrator."""
    return {
        "id": str(user.id),
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role,
    }


def _serialize(bank: Organization, active_users: int, actor: User) -> dict:
    return {
        "id": bank.id,
        "name": bank.name,
        "is_active": bank.is_active,
        "created_at": bank.created_at,
        "active_user_count": active_users,
        "is_internal": bank.id == actor.organization_id,
    }


def _count_active_users(db: Session, organization_id: uuid.UUID) -> int:
    return db.scalar(
        select(func.count())
        .select_from(User)
        .where(User.organization_id == organization_id, User.is_active)
    )


def _get_bank_or_404(db: Session, organization_id: uuid.UUID) -> Organization:
    bank = db.scalars(
        select(Organization)
        .where(Organization.id == organization_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()
    if bank is None:
        raise HTTPException(status_code=404, detail="Organization not found.")
    return bank


@router.get("/organizations", response_model=list[BankRead])
def list_banks(
    db: Session = Depends(get_db),
    user: User = Depends(require_platform_admin),
):
    rows = db.execute(
        select(Organization, func.count(User.id))
        .outerjoin(
            User,
            (User.organization_id == Organization.id) & User.is_active,
        )
        .group_by(Organization.id)
        .order_by(Organization.name)
    )
    return [_serialize(bank, count, user) for bank, count in rows]


@router.post("/organizations", response_model=BankOnboarded, status_code=201)
def onboard_bank(
    payload: BankCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_platform_admin),
):
    """Create a bank and its first administrator together, or neither."""

    name_taken = HTTPException(
        status_code=409,
        detail="An organization with this name already exists.",
    )
    if db.scalar(
        select(Organization.id).where(
            func.lower(Organization.name) == payload.name.lower()
        )
    ):
        raise name_taken

    bank = Organization(name=payload.name)
    db.add(bank)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise name_taken from exc

    record_audit_event(
        db,
        organization_id=bank.id,
        actor_user_id=user.id,
        action="organization.created",
        entity_type="organization",
        entity_id=bank.id,
        after_data={"name": bank.name},
    )

    try:
        admin, temporary_password = add_user(
            db,
            organization_id=bank.id,
            email=payload.admin_email,
            full_name=payload.admin_full_name,
            role=UserRole.ADMIN.value,
            actor_user_id=user.id,
        )
    except UserManagementError as exc:
        db.rollback()
        raise user_http_error(exc) from exc

    db.commit()
    db.refresh(bank)
    db.refresh(admin)
    return {
        "organization": _serialize(bank, 1, user),
        "admin": {"user": admin, "temporary_password": temporary_password},
    }


@router.patch("/organizations/{organization_id}", response_model=BankRead)
def change_bank(
    organization_id: uuid.UUID,
    payload: BankUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_platform_admin),
):
    """Suspend or reactivate a bank. Its data is always kept."""

    bank = _get_bank_or_404(db, organization_id)

    if bank.id == user.organization_id:
        raise HTTPException(
            status_code=409,
            detail="The internal CCR organization cannot be changed.",
        )

    if bank.is_active != payload.is_active:
        record_audit_event(
            db,
            organization_id=bank.id,
            actor_user_id=user.id,
            action="organization.updated",
            entity_type="organization",
            entity_id=bank.id,
            before_data={"is_active": bank.is_active},
            after_data={"is_active": payload.is_active},
        )
        bank.is_active = payload.is_active

    db.commit()
    db.refresh(bank)
    return _serialize(bank, _count_active_users(db, bank.id), user)


@router.post(
    "/organizations/{organization_id}/admins",
    response_model=UserWithTemporaryPassword,
    status_code=201,
)
def add_bank_admin(
    organization_id: uuid.UUID,
    payload: AdminCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_platform_admin),
):
    """Add an administrator, for example when a bank has lost access."""

    bank = _get_bank_or_404(db, organization_id)

    if bank.id == user.organization_id:
        raise HTTPException(
            status_code=409,
            detail="The internal CCR organization cannot be changed.",
        )

    try:
        admin, temporary_password = add_user(
            db,
            organization_id=bank.id,
            role=UserRole.ADMIN.value,
            actor_user_id=user.id,
            **payload.model_dump(),
        )
    except UserManagementError as exc:
        db.rollback()
        raise user_http_error(exc) from exc

    db.commit()
    db.refresh(admin)
    return {"user": admin, "temporary_password": temporary_password}


@router.post(
    "/organizations/{organization_id}/admins/reset-two-step",
    status_code=204,
)
def reset_bank_admin_two_step(
    organization_id: uuid.UUID,
    payload: AdminEmail,
    db: Session = Depends(get_db),
    user: User = Depends(require_platform_admin),
):
    """For a bank administrator who lost their phone and recovery codes."""

    bank = _get_bank_or_404(db, organization_id)
    admin = db.scalars(
        select(User)
        .where(
            User.organization_id == bank.id,
            func.lower(User.email) == payload.email.lower(),
            User.role == UserRole.ADMIN.value,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()
    if admin is None:
        raise HTTPException(
            status_code=404,
            detail="This bank has no administrator with this email address.",
        )
    two_step.reset(db, admin, user)
    db.commit()


@router.post(
    "/organizations/{organization_id}/admins/renew-temporary-password",
    response_model=UserWithTemporaryPassword,
)
def renew_bank_admin_password(
    organization_id: uuid.UUID,
    payload: AdminEmail,
    db: Session = Depends(get_db),
    user: User = Depends(require_platform_admin),
):
    """For a bank administrator whose first password has expired."""

    bank = _get_bank_or_404(db, organization_id)
    renewed = renew_first_password(
        db,
        organization_id=bank.id,
        email=payload.email,
        actor_user_id=user.id,
    )
    if renewed is None:
        raise HTTPException(
            status_code=404,
            detail=(
                "This bank has no administrator with this email address "
                "who still has a temporary password."
            ),
        )
    admin, temporary_password = renewed
    db.commit()
    db.refresh(admin)
    return {"user": admin, "temporary_password": temporary_password}
