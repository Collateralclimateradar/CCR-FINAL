
"""Transactional loan-to-collateral exposure allocation service."""

import uuid
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ccr.models import Collateral, Loan, LoanCollateral
from ccr.services.audit import record_audit_event


ZERO_AMOUNT = Decimal("0.00")


class LoanAllocationError(Exception):
    """Base exception for loan allocation operations."""


class LoanAllocationNotFoundError(LoanAllocationError):
    """Requested loan or allocation was not found."""


class LoanAllocationConflictError(LoanAllocationError):
    """Requested allocation conflicts with current financial records."""


class LoanAllocationValidationError(LoanAllocationError):
    """Requested allocation violates a business rule."""


def _lock_loan(
    db: Session,
    *,
    organization_id: uuid.UUID,
    loan_id: uuid.UUID,
) -> Loan:
    """Lock the organization-owned loan before changing its allocations."""

    statement = (
        select(Loan)
        .where(
            Loan.id == loan_id,
            Loan.organization_id == organization_id,
        )
        .with_for_update()
        # The API may already have loaded this loan without a lock. Always
        # use the values that are current once the lock is held.
        .execution_options(populate_existing=True)
    )

    loan = db.execute(statement).scalar_one_or_none()

    if loan is None:
        raise LoanAllocationNotFoundError(
            "Loan not found for this organization."
        )

    if loan.status in ("closed", "paid_off"):
        raise LoanAllocationValidationError(
            "Allocations cannot be changed for a closed or paid-off loan."
        )

    return loan


def _validate_amount(amount: Decimal) -> None:
    """Reject invalid monetary allocation amounts."""

    if not isinstance(amount, Decimal):
        raise LoanAllocationValidationError(
            "Allocation amount must be a Decimal value."
        )

    if not amount.is_finite() or amount <= ZERO_AMOUNT:
        raise LoanAllocationValidationError(
            "Allocation amount must be a positive finite value."
        )

    if amount.as_tuple().exponent < -2:
        raise LoanAllocationValidationError(
            "Allocation amount cannot have more than two decimal places."
        )

    if len(amount.as_tuple().digits) > 18:
        raise LoanAllocationValidationError(
            "Allocation amount exceeds the supported precision."
        )

    if amount.adjusted() > 15:
        raise LoanAllocationValidationError(
            "Allocation amount exceeds the maximum supported value."
        )


def _get_active_collateral(
    db: Session,
    *,
    organization_id: uuid.UUID,
    collateral_id: uuid.UUID,
) -> Collateral:
    """Lock and return a non-archived collateral of the organization.

    The lock stops the collateral from being archived while exposure is
    being allocated to it. Locks are always taken loan first, then collateral.
    """

    statement = (
        select(Collateral)
        .where(
            Collateral.id == collateral_id,
            Collateral.organization_id == organization_id,
            Collateral.is_archived.is_(False),
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    collateral = db.execute(statement).scalar_one_or_none()

    if collateral is None:
        raise LoanAllocationNotFoundError(
            "Active collateral not found for this organization."
        )

    return collateral


def _get_allocated_total(
    db: Session,
    *,
    organization_id: uuid.UUID,
    loan_id: uuid.UUID,
    exclude_allocation_id: uuid.UUID | None = None,
) -> Decimal:
    """Calculate the total exposure already allocated to a loan."""

    statement = select(
        func.coalesce(
            func.sum(LoanCollateral.allocated_exposure_amount),
            ZERO_AMOUNT,
        )
    ).where(
        LoanCollateral.organization_id == organization_id,
        LoanCollateral.loan_id == loan_id,
    )

    if exclude_allocation_id is not None:
        statement = statement.where(
            LoanCollateral.id != exclude_allocation_id
        )

    total = db.execute(statement).scalar_one()

    return Decimal(str(total))


def create_loan_collateral_allocation(
    db: Session,
    *,
    organization_id: uuid.UUID,
    loan_id: uuid.UUID,
    collateral_id: uuid.UUID,
    allocated_exposure_amount: Decimal,
    actor_user_id: uuid.UUID | None,
) -> LoanCollateral:
    """Allocate part of a loan's outstanding balance to one collateral."""

    _validate_amount(allocated_exposure_amount)

    try:
        loan = _lock_loan(
            db,
            organization_id=organization_id,
            loan_id=loan_id,
        )

        collateral = _get_active_collateral(
            db,
            organization_id=organization_id,
            collateral_id=collateral_id,
        )

        if bool(collateral.is_synthetic) != bool(loan.is_synthetic):
            raise LoanAllocationValidationError(
                "A synthetic record cannot be linked to a real record."
            )

        allocated_total = _get_allocated_total(
            db,
            organization_id=organization_id,
            loan_id=loan.id,
        )

        new_total = allocated_total + allocated_exposure_amount

        if new_total > loan.outstanding_balance:
            remaining = loan.outstanding_balance - allocated_total
            raise LoanAllocationValidationError(
                "Allocation exceeds the remaining unallocated loan balance. "
                f"Remaining amount: {remaining} {loan.currency}."
            )

        allocation = LoanCollateral(
            organization_id=organization_id,
            loan_id=loan.id,
            collateral_id=collateral.id,
            allocated_exposure_amount=allocated_exposure_amount,
        )

        db.add(allocation)
        db.flush()

        record_audit_event(
            db,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="loan_collateral.allocation_created",
            entity_type="loan_collateral",
            entity_id=allocation.id,
            after_data={
                "loan_id": str(loan.id),
                "collateral_id": str(collateral.id),
                "allocated_exposure_amount": str(
                    allocation.allocated_exposure_amount
                ),
                "currency": loan.currency,
                "total_allocated_after": str(new_total),
                "outstanding_balance": str(loan.outstanding_balance),
            },
        )

        db.commit()
        db.refresh(allocation)

        return allocation

    except IntegrityError as exc:
        db.rollback()
        raise LoanAllocationConflictError(
            "This loan and collateral allocation already exists, "
            "or the requested records conflict with database constraints."
        ) from exc

    except Exception:
        db.rollback()
        raise


def update_loan_collateral_allocation(
    db: Session,
    *,
    organization_id: uuid.UUID,
    allocation_id: uuid.UUID,
    allocated_exposure_amount: Decimal,
    actor_user_id: uuid.UUID | None,
) -> LoanCollateral:
    """Change an allocation without exceeding the loan's outstanding balance."""

    _validate_amount(allocated_exposure_amount)

    initial_statement = select(LoanCollateral).where(
        LoanCollateral.id == allocation_id,
        LoanCollateral.organization_id == organization_id,
    )

    initial_allocation = db.execute(
        initial_statement
    ).scalar_one_or_none()

    if initial_allocation is None:
        raise LoanAllocationNotFoundError(
            "Allocation not found for this organization."
        )

    try:
        loan = _lock_loan(
            db,
            organization_id=organization_id,
            loan_id=initial_allocation.loan_id,
        )

        allocation_statement = (
            select(LoanCollateral)
            .where(
                LoanCollateral.id == allocation_id,
                LoanCollateral.organization_id == organization_id,
                LoanCollateral.loan_id == loan.id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )

        allocation = db.execute(
            allocation_statement
        ).scalar_one_or_none()

        if allocation is None:
            raise LoanAllocationNotFoundError(
                "Allocation not found for this organization."
            )

        _get_active_collateral(
            db,
            organization_id=organization_id,
            collateral_id=allocation.collateral_id,
        )

        allocated_total = _get_allocated_total(
            db,
            organization_id=organization_id,
            loan_id=loan.id,
            exclude_allocation_id=allocation.id,
        )

        new_total = allocated_total + allocated_exposure_amount

        if new_total > loan.outstanding_balance:
            remaining = loan.outstanding_balance - allocated_total
            raise LoanAllocationValidationError(
                "Updated allocation exceeds the remaining unallocated "
                f"loan balance. Remaining amount: {remaining} "
                f"{loan.currency}."
            )

        previous_amount = allocation.allocated_exposure_amount
        allocation.allocated_exposure_amount = (
            allocated_exposure_amount
        )

        db.flush()

        record_audit_event(
            db,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="loan_collateral.allocation_updated",
            entity_type="loan_collateral",
            entity_id=allocation.id,
            before_data={
                "allocated_exposure_amount": str(previous_amount),
            },
            after_data={
                "loan_id": str(loan.id),
                "collateral_id": str(allocation.collateral_id),
                "allocated_exposure_amount": str(
                    allocation.allocated_exposure_amount
                ),
                "total_allocated_after": str(new_total),
                "outstanding_balance": str(loan.outstanding_balance),
                "currency": loan.currency,
            },
        )

        db.commit()
        db.refresh(allocation)

        return allocation

    except Exception:
        db.rollback()
        raise


def delete_loan_collateral_allocation(
    db: Session,
    *,
    organization_id: uuid.UUID,
    allocation_id: uuid.UUID,
    actor_user_id: uuid.UUID | None,
) -> None:
    """Remove an allocation while retaining its audit history."""

    initial_statement = select(LoanCollateral).where(
        LoanCollateral.id == allocation_id,
        LoanCollateral.organization_id == organization_id,
    )

    initial_allocation = db.execute(
        initial_statement
    ).scalar_one_or_none()

    if initial_allocation is None:
        raise LoanAllocationNotFoundError(
            "Allocation not found for this organization."
        )

    try:
        loan = _lock_loan(
            db,
            organization_id=organization_id,
            loan_id=initial_allocation.loan_id,
        )

        allocation_statement = (
            select(LoanCollateral)
            .where(
                LoanCollateral.id == allocation_id,
                LoanCollateral.organization_id == organization_id,
                LoanCollateral.loan_id == loan.id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )

        allocation = db.execute(
            allocation_statement
        ).scalar_one_or_none()

        if allocation is None:
            raise LoanAllocationNotFoundError(
                "Allocation not found for this organization."
            )

        before_data = {
            "loan_id": str(allocation.loan_id),
            "collateral_id": str(allocation.collateral_id),
            "allocated_exposure_amount": str(
                allocation.allocated_exposure_amount
            ),
            "currency": loan.currency,
        }

        record_audit_event(
            db,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="loan_collateral.allocation_deleted",
            entity_type="loan_collateral",
            entity_id=allocation.id,
            before_data=before_data,
        )

        db.delete(allocation)
        db.commit()

    except Exception:
        db.rollback()
        raise
