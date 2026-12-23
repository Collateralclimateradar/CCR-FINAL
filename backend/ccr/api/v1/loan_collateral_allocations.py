
"""API endpoints for loan-to-collateral exposure allocations."""

import uuid
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ccr.api.auth_deps import EDITOR_ROLES, require_demo_data, require_roles
from ccr.api.deps import get_authorized_organization_or_404
from ccr.db.session import get_db
from ccr.models import Loan, LoanCollateral, Organization, User
from ccr.schemas.loan_collateral import (
    LoanCollateralCreate,
    LoanCollateralRead,
    LoanCollateralUpdate,
)
from ccr.services.loan_collateral_allocation import (
    LoanAllocationConflictError,
    LoanAllocationNotFoundError,
    LoanAllocationValidationError,
    create_loan_collateral_allocation,
    delete_loan_collateral_allocation,
    update_loan_collateral_allocation,
)


router = APIRouter(
    prefix="/organizations/{organization_id}/loans",
    tags=["loan-collateral-allocations"],
)



def _get_loan_or_404(
    db: Session,
    *,
    organization_id: uuid.UUID,
    loan_id: uuid.UUID,
) -> Loan:
    """Find a loan inside the authenticated organization."""

    statement = select(Loan).where(
        Loan.id == loan_id,
        Loan.organization_id == organization_id,
    )

    loan = db.execute(statement).scalar_one_or_none()

    if loan is None:
        raise HTTPException(
            status_code=404,
            detail="Loan not found.",
        )

    return loan


def _translate_allocation_error(
    exc: Exception,
) -> HTTPException:
    """Translate service exceptions into safe HTTP responses."""

    if isinstance(exc, LoanAllocationNotFoundError):
        return HTTPException(
            status_code=404,
            detail=str(exc),
        )

    if isinstance(exc, LoanAllocationValidationError):
        return HTTPException(
            status_code=422,
            detail=str(exc),
        )

    if isinstance(exc, LoanAllocationConflictError):
        return HTTPException(
            status_code=409,
            detail=str(exc),
        )

    return HTTPException(
        status_code=500,
        detail="Unable to process the loan collateral allocation.",
    )


@router.get(
    "/{loan_id}/collateral-allocations",
    response_model=list[LoanCollateralRead],
)
def list_loan_collateral_allocations(
    loan_id: uuid.UUID,
    org: Organization = Depends(
        get_authorized_organization_or_404
    ),
    db: Session = Depends(get_db),
):
    """List all collateral allocations belonging to one loan."""

    loan = _get_loan_or_404(
        db,
        organization_id=org.id,
        loan_id=loan_id,
    )

    statement = (
        select(LoanCollateral)
        .where(
            LoanCollateral.organization_id == org.id,
            LoanCollateral.loan_id == loan.id,
        )
        .order_by(
            LoanCollateral.created_at.asc(),
            LoanCollateral.id.asc(),
        )
    )

    return db.scalars(statement).all()


@router.post(
    "/{loan_id}/collateral-allocations",
    response_model=LoanCollateralRead,
    status_code=status.HTTP_201_CREATED,
)
def create_loan_collateral_allocation_endpoint(
    loan_id: uuid.UUID,
    payload: LoanCollateralCreate,
    org: Organization = Depends(
        get_authorized_organization_or_404
    ),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*EDITOR_ROLES)),
):
    """Allocate part of a loan's outstanding balance to collateral."""

    loan = _get_loan_or_404(
        db,
        organization_id=org.id,
        loan_id=loan_id,
    )
    require_demo_data(user, loan.is_synthetic)

    try:
        allocation = create_loan_collateral_allocation(
            db,
            organization_id=org.id,
            loan_id=loan_id,
            collateral_id=payload.collateral_id,
            allocated_exposure_amount=Decimal(
                payload.allocated_exposure_amount
            ),
            actor_user_id=user.id,
        )

        return allocation

    except (
        LoanAllocationNotFoundError,
        LoanAllocationValidationError,
        LoanAllocationConflictError,
    ) as exc:
        raise _translate_allocation_error(exc) from exc


@router.patch(
    "/{loan_id}/collateral-allocations/{allocation_id}",
    response_model=LoanCollateralRead,
)
def update_loan_collateral_allocation_endpoint(
    loan_id: uuid.UUID,
    allocation_id: uuid.UUID,
    payload: LoanCollateralUpdate,
    org: Organization = Depends(
        get_authorized_organization_or_404
    ),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*EDITOR_ROLES)),
):
    """Update an existing allocation belonging to the requested loan."""

    loan = _get_loan_or_404(
        db,
        organization_id=org.id,
        loan_id=loan_id,
    )
    require_demo_data(user, loan.is_synthetic)

    allocation_statement = select(LoanCollateral).where(
        LoanCollateral.id == allocation_id,
        LoanCollateral.organization_id == org.id,
        LoanCollateral.loan_id == loan_id,
    )

    allocation_exists = db.execute(
        allocation_statement
    ).scalar_one_or_none()

    if allocation_exists is None:
        raise HTTPException(
            status_code=404,
            detail="Loan collateral allocation not found.",
        )

    try:
        allocation = update_loan_collateral_allocation(
            db,
            organization_id=org.id,
            allocation_id=allocation_id,
            allocated_exposure_amount=Decimal(
                payload.allocated_exposure_amount
            ),
            actor_user_id=user.id,
        )

        return allocation

    except (
        LoanAllocationNotFoundError,
        LoanAllocationValidationError,
        LoanAllocationConflictError,
    ) as exc:
        raise _translate_allocation_error(exc) from exc


@router.delete(
    "/{loan_id}/collateral-allocations/{allocation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_loan_collateral_allocation_endpoint(
    loan_id: uuid.UUID,
    allocation_id: uuid.UUID,
    org: Organization = Depends(
        get_authorized_organization_or_404
    ),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*EDITOR_ROLES)),
):
    """Delete an allocation while preserving its audit event."""

    loan = _get_loan_or_404(
        db,
        organization_id=org.id,
        loan_id=loan_id,
    )
    require_demo_data(user, loan.is_synthetic)

    allocation_statement = select(LoanCollateral).where(
        LoanCollateral.id == allocation_id,
        LoanCollateral.organization_id == org.id,
        LoanCollateral.loan_id == loan_id,
    )

    allocation_exists = db.execute(
        allocation_statement
    ).scalar_one_or_none()

    if allocation_exists is None:
        raise HTTPException(
            status_code=404,
            detail="Loan collateral allocation not found.",
        )

    try:
        delete_loan_collateral_allocation(
            db,
            organization_id=org.id,
            allocation_id=allocation_id,
            actor_user_id=user.id,
        )

    except (
        LoanAllocationNotFoundError,
        LoanAllocationValidationError,
        LoanAllocationConflictError,
    ) as exc:
        raise _translate_allocation_error(exc) from exc

    return Response(status_code=status.HTTP_204_NO_CONTENT)
