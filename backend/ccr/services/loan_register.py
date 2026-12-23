"""Transactional loan register operations.

A loan's outstanding balance is the ceiling for the exposure allocated to its
collateral, so every balance or status change locks the loan row first. This is
the same lock taken when allocations are created, changed or released.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ccr.models import Loan, LoanCollateral
from ccr.services.audit import record_audit_event
from ccr.services.concurrency import ensure_not_stale


ENDED_LOAN_STATUSES = frozenset({"closed", "paid_off"})

AUDIT_FIELDS = (
    "external_ref",
    "borrower_reference",
    "original_amount",
    "outstanding_balance",
    "currency",
    "origination_date",
    "maturity_date",
    "status",
    "is_synthetic",
)


class LoanError(Exception):
    """Base exception for loan register operations."""


class LoanNotFoundError(LoanError):
    """The loan does not exist in this organization."""


class LoanConflictError(LoanError):
    """The change conflicts with allocations or existing records."""


class LoanValidationError(LoanError):
    """The resulting loan would break a financial rule."""


@dataclass(frozen=True)
class LoanAllocationSummary:
    amount: Decimal
    count: int


def _money(value: Any) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"))


def _snapshot(loan: Loan) -> dict[str, Any]:
    # Money is stored as text so the audit trail never loses precision.
    return {
        field: str(value) if isinstance(value, Decimal) else value
        for field in AUDIT_FIELDS
        for value in (getattr(loan, field),)
    }


def get_allocation_summaries(
    db: Session,
    *,
    organization_id: uuid.UUID,
    loan_ids: list[uuid.UUID],
) -> dict[uuid.UUID, LoanAllocationSummary]:
    """Return allocated totals for the given organization-owned loans."""

    summaries = {
        loan_id: LoanAllocationSummary(Decimal("0.00"), 0)
        for loan_id in loan_ids
    }

    if loan_ids:
        rows = db.execute(
            select(
                LoanCollateral.loan_id,
                func.sum(LoanCollateral.allocated_exposure_amount),
                func.count(LoanCollateral.id),
            )
            .where(
                LoanCollateral.organization_id == organization_id,
                LoanCollateral.loan_id.in_(loan_ids),
            )
            .group_by(LoanCollateral.loan_id)
        )
        for loan_id, amount, count in rows:
            summaries[loan_id] = LoanAllocationSummary(_money(amount), count)

    return summaries


def list_loans(
    db: Session,
    *,
    organization_id: uuid.UUID,
    limit: int,
    offset: int,
    status: str | None = None,
    query: str | None = None,
) -> tuple[list[Loan], int]:
    """Return one page of loans and the total number of matches."""

    conditions = [Loan.organization_id == organization_id]

    if status is not None:
        conditions.append(Loan.status == status)

    if query and query.strip():
        term = query.strip()
        conditions.append(
            or_(
                Loan.external_ref.icontains(term, autoescape=True),
                Loan.borrower_reference.icontains(term, autoescape=True),
            )
        )

    total = db.scalar(select(func.count(Loan.id)).where(*conditions)) or 0
    loans = db.scalars(
        select(Loan)
        .where(*conditions)
        .order_by(Loan.external_ref, Loan.id)
        .limit(limit)
        .offset(offset)
    ).all()

    return list(loans), total


def get_loan(
    db: Session,
    *,
    organization_id: uuid.UUID,
    loan_id: uuid.UUID,
) -> Loan:
    loan = db.scalars(
        select(Loan).where(
            Loan.id == loan_id,
            Loan.organization_id == organization_id,
        )
    ).one_or_none()

    if loan is None:
        raise LoanNotFoundError("Loan not found.")

    return loan


def create_loan(
    db: Session,
    *,
    organization_id: uuid.UUID,
    values: dict[str, Any],
    actor_user_id: uuid.UUID | None,
) -> Loan:
    """Create a loan and its audit event in one transaction."""

    loan = Loan(organization_id=organization_id, **values)
    db.add(loan)

    try:
        db.flush()
        record_audit_event(
            db,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="loan.created",
            entity_type="loan",
            entity_id=loan.id,
            after_data=_snapshot(loan),
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise LoanConflictError(
            "A loan with this external_ref already exists in this organization."
        ) from exc
    except Exception:
        db.rollback()
        raise

    db.refresh(loan)
    return loan


def update_loan(
    db: Session,
    *,
    organization_id: uuid.UUID,
    loan_id: uuid.UUID,
    changes: dict[str, Any],
    actor_user_id: uuid.UUID | None,
    can_change_ended_loan: bool,
    expected_updated_at: datetime | None = None,
) -> Loan:
    """Update a loan without invalidating its collateral allocations."""

    if not changes:
        raise LoanValidationError("At least one field must be provided.")

    try:
        loan = db.scalars(
            select(Loan)
            .where(
                Loan.id == loan_id,
                Loan.organization_id == organization_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        ).one_or_none()

        if loan is None:
            raise LoanNotFoundError("Loan not found.")

        ensure_not_stale(loan, expected_updated_at)

        if loan.status in ENDED_LOAN_STATUSES and not can_change_ended_loan:
            raise LoanConflictError(
                "Only an administrator can change a closed or paid-off loan."
            )

        merged = {
            field: changes.get(field, getattr(loan, field))
            for field in (
                "original_amount",
                "outstanding_balance",
                "maturity_date",
                "status",
            )
        }

        if merged["outstanding_balance"] > merged["original_amount"]:
            raise LoanValidationError(
                "The outstanding balance cannot exceed the original amount."
            )

        if (
            merged["maturity_date"] is not None
            and merged["maturity_date"] < loan.origination_date
        ):
            raise LoanValidationError(
                "The maturity date cannot precede the origination date."
            )

        allocated = get_allocation_summaries(
            db,
            organization_id=organization_id,
            loan_ids=[loan.id],
        )[loan.id]

        if merged["status"] in ENDED_LOAN_STATUSES and allocated.count:
            raise LoanConflictError(
                "Release this loan's collateral allocations before closing it."
            )

        if (
            merged["status"] == "paid_off"
            and merged["outstanding_balance"] != 0
        ):
            raise LoanValidationError(
                "A paid-off loan must have a zero outstanding balance."
            )

        if merged["outstanding_balance"] < allocated.amount:
            raise LoanConflictError(
                "The outstanding balance cannot be lower than the exposure "
                f"already allocated to collateral ({allocated.amount} "
                f"{loan.currency}). Reduce the allocations first."
            )

        before_data = _snapshot(loan)

        for field, value in changes.items():
            setattr(loan, field, value)

        db.flush()

        record_audit_event(
            db,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="loan.updated",
            entity_type="loan",
            entity_id=loan.id,
            before_data=before_data,
            after_data=_snapshot(loan),
        )
        db.commit()

    except IntegrityError as exc:
        db.rollback()
        raise LoanConflictError(
            "The update conflicts with an existing loan in this organization."
        ) from exc
    except Exception:
        db.rollback()
        raise

    db.refresh(loan)
    return loan
