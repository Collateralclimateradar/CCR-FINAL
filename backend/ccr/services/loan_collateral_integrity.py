"""Read-only consistency check of loan-to-collateral relationships.

New changes are validated when they are made. This report finds records that
were created before those rules existed or were loaded outside the API.
"""

import uuid
from decimal import Decimal

from sqlalchemy import select, true
from sqlalchemy.orm import Session

from ccr.models import Collateral, Loan, LoanCollateral
from ccr.schemas.loan import (
    LoanCollateralIntegrityIssue,
    LoanCollateralIntegrityReport,
)
from ccr.services.loan_register import ENDED_LOAN_STATUSES


def check_loan_collateral_integrity(
    db: Session,
    *,
    organization_id: uuid.UUID,
    loan_id: uuid.UUID | None = None,
) -> LoanCollateralIntegrityReport:
    """Check every loan of the organization, or one."""

    # Columns from one table at a time, linked here. Asked to link them,
    # PostgreSQL may compare every record with every other one while it has
    # not counted the records of a new bank yet.
    loans = db.execute(
        select(
            Loan.id, Loan.external_ref, Loan.status, Loan.outstanding_balance,
            Loan.is_synthetic,
        )
        .where(
            Loan.organization_id == organization_id,
            true() if loan_id is None else Loan.id == loan_id,
        )
        .order_by(Loan.external_ref, Loan.id)
    ).all()

    links_by_collateral: dict[uuid.UUID, list] = {}
    for link in db.execute(
        select(
            LoanCollateral.collateral_id, LoanCollateral.loan_id,
            LoanCollateral.allocated_exposure_amount,
        )
        .where(
            LoanCollateral.organization_id == organization_id,
            true() if loan_id is None else LoanCollateral.loan_id == loan_id,
        )
        .order_by(LoanCollateral.id)
    ):
        links_by_collateral.setdefault(link.collateral_id, []).append(link)

    collaterals = db.execute(
        select(
            Collateral.id, Collateral.external_ref, Collateral.is_archived,
            Collateral.is_synthetic,
        )
        .where(
            Collateral.organization_id == organization_id,
            true() if loan_id is None else Collateral.id.in_(links_by_collateral),
        )
        .order_by(Collateral.external_ref)
    ).all()

    links_by_loan: dict[uuid.UUID, list] = {}
    for collateral in collaterals:
        for link in links_by_collateral.get(collateral.id, ()):
            links_by_loan.setdefault(link.loan_id, []).append(
                (link, collateral)
            )

    issues: list[LoanCollateralIntegrityIssue] = []

    def report(code, severity, message, loan, collateral=None):
        issues.append(
            LoanCollateralIntegrityIssue(
                code=code,
                severity=severity,
                message=message,
                loan_id=loan.id,
                loan_reference=loan.external_ref,
                collateral_id=collateral.id if collateral else None,
                collateral_reference=(
                    collateral.external_ref if collateral else None
                ),
            )
        )

    for loan in loans:
        loan_links = links_by_loan.get(loan.id, [])
        allocated = sum(
            (
                Decimal(str(allocation.allocated_exposure_amount))
                for allocation, _ in loan_links
            ),
            Decimal("0"),
        )

        if loan.status in ENDED_LOAN_STATUSES:
            for _, collateral in loan_links:
                report(
                    "ALLOCATION_ON_ENDED_LOAN",
                    "error",
                    "A closed or paid-off loan still has allocated exposure.",
                    loan,
                    collateral,
                )
        elif allocated > loan.outstanding_balance:
            report(
                "LOAN_OVER_ALLOCATED",
                "error",
                "Allocated exposure exceeds the outstanding balance.",
                loan,
            )
        elif not loan_links:
            report(
                "ACTIVE_LOAN_WITHOUT_COLLATERAL",
                "warning",
                "This loan has no linked collateral.",
                loan,
            )

        for _, collateral in loan_links:
            if collateral.is_archived:
                report(
                    "ALLOCATION_ON_ARCHIVED_COLLATERAL",
                    "error",
                    "Exposure is allocated to an archived collateral.",
                    loan,
                    collateral,
                )
            if bool(collateral.is_synthetic) != bool(loan.is_synthetic):
                report(
                    "SYNTHETIC_MISMATCH",
                    "error",
                    "A synthetic record is linked to a real record.",
                    loan,
                    collateral,
                )

    return LoanCollateralIntegrityReport(
        organization_id=organization_id,
        loan_count=len(loans),
        allocation_count=sum(map(len, links_by_loan.values())),
        error_count=sum(issue.severity == "error" for issue in issues),
        warning_count=sum(issue.severity == "warning" for issue in issues),
        issues=issues,
    )
