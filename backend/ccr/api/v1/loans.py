"""Loan register and loan-collateral integrity endpoints."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from ccr.api.auth_deps import EDITOR_ROLES, require_demo_data, require_roles
from ccr.api.deps import get_authorized_organization_or_404
from ccr.db.session import get_db
from ccr.models import Loan, Organization, User, UserRole
from ccr.schemas.loan import (
    LoanCollateralIntegrityReport,
    LoanCreate,
    LoanRead,
    LoanStatus,
    LoanUpdate,
)
from ccr.services.concurrency import StaleRecordError
from ccr.services.loan_collateral_integrity import (
    check_loan_collateral_integrity,
)
from ccr.services.loan_register import (
    LoanAllocationSummary,
    LoanConflictError,
    LoanNotFoundError,
    LoanValidationError,
    create_loan,
    get_allocation_summaries,
    get_loan,
    list_loans,
    update_loan,
)


router = APIRouter(
    prefix="/organizations/{organization_id}",
    tags=["loans"],
)



def _serialize(loan: Loan, allocated: LoanAllocationSummary) -> dict:
    return {
        **{
            field: getattr(loan, field)
            for field in LoanRead.model_fields
            if hasattr(loan, field)
        },
        "allocated_amount": allocated.amount,
        "unallocated_amount": loan.outstanding_balance - allocated.amount,
        "allocation_count": allocated.count,
    }


def _serialize_one(db: Session, loan: Loan) -> dict:
    summaries = get_allocation_summaries(
        db,
        organization_id=loan.organization_id,
        loan_ids=[loan.id],
    )
    return _serialize(loan, summaries[loan.id])


@router.get("/loans", response_model=list[LoanRead])
def read_loans(
    response: Response,
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    status: LoanStatus | None = Query(None),
    q: str | None = Query(None, max_length=100),
):
    """List the organization's loans with their allocated exposure."""

    loans, total = list_loans(
        db,
        organization_id=org.id,
        limit=limit,
        offset=offset,
        status=status,
        query=q,
    )
    summaries = get_allocation_summaries(
        db,
        organization_id=org.id,
        loan_ids=[loan.id for loan in loans],
    )
    response.headers["X-Total-Count"] = str(total)
    return [_serialize(loan, summaries[loan.id]) for loan in loans]


@router.post("/loans", response_model=LoanRead, status_code=201)
def create_loan_endpoint(
    payload: LoanCreate,
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*EDITOR_ROLES)),
):
    require_demo_data(user, payload.is_synthetic)

    try:
        loan = create_loan(
            db,
            organization_id=org.id,
            values=payload.model_dump(),
            actor_user_id=user.id,
        )
    except LoanConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    return _serialize_one(db, loan)


@router.get("/loans/{loan_id}", response_model=LoanRead)
def read_loan(
    loan_id: uuid.UUID,
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
):
    try:
        loan = get_loan(db, organization_id=org.id, loan_id=loan_id)
    except LoanNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    return _serialize_one(db, loan)


@router.patch("/loans/{loan_id}", response_model=LoanRead)
def update_loan_endpoint(
    loan_id: uuid.UUID,
    payload: LoanUpdate,
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*EDITOR_ROLES)),
):
    try:
        # Whether a loan is synthetic never changes.
        require_demo_data(
            user,
            get_loan(db, organization_id=org.id, loan_id=loan_id).is_synthetic,
        )
        loan = update_loan(
            db,
            organization_id=org.id,
            loan_id=loan_id,
            changes=payload.model_dump(
                exclude_unset=True,
                exclude={"expected_updated_at"},
            ),
            actor_user_id=user.id,
            can_change_ended_loan=user.role == UserRole.ADMIN.value,
            expected_updated_at=payload.expected_updated_at,
        )
    except LoanNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except LoanValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (LoanConflictError, StaleRecordError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    return _serialize_one(db, loan)


@router.get(
    "/loan-collateral-integrity",
    response_model=LoanCollateralIntegrityReport,
)
def read_loan_collateral_integrity(
    org: Organization = Depends(get_authorized_organization_or_404),
    db: Session = Depends(get_db),
):
    """Report invalid or orphaned loan-collateral relationships."""

    return check_loan_collateral_integrity(db, organization_id=org.id)
