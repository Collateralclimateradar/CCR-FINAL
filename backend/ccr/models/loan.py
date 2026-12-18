
"""Bank loan records used to calculate collateral-linked exposure."""

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    Date,
    ForeignKey,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from ccr.db.base import Base
from ccr.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class Loan(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A bank loan belonging to exactly one organization."""

    __tablename__ = "loans"

    __table_args__ = (
        UniqueConstraint(
            "organization_id",
            "external_ref",
            name="org_loan_external_ref",
        ),
        UniqueConstraint(
            "organization_id",
            "id",
            name="org_loan_id",
        ),
        CheckConstraint(
            "original_amount > 0",
            name="original_amount_positive",
        ),
        CheckConstraint(
            "outstanding_balance >= 0",
            name="outstanding_balance_not_negative",
        ),
        CheckConstraint(
            "outstanding_balance <= original_amount",
            name="outstanding_not_above_original",
        ),
        CheckConstraint(
            "length(currency) = 3 AND currency = upper(currency)",
            name="currency_iso_format",
        ),
        CheckConstraint(
            "status IN ('active', 'closed', 'defaulted', 'paid_off')",
            name="loan_status_valid",
        ),
        CheckConstraint(
            "maturity_date IS NULL OR maturity_date >= origination_date",
            name="loan_maturity_after_origination",
        ),
        CheckConstraint(
            "status != 'paid_off' OR outstanding_balance = 0",
            name="paid_off_balance_zero",
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    external_ref: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    borrower_reference: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    original_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 2),
        nullable=False,
    )

    outstanding_balance: Mapped[Decimal] = mapped_column(
        Numeric(18, 2),
        nullable=False,
    )

    currency: Mapped[str] = mapped_column(
        String(3),
        nullable=False,
    )

    origination_date: Mapped[date] = mapped_column(
        Date,
        nullable=False,
    )

    maturity_date: Mapped[date | None] = mapped_column(
        Date,
        nullable=True,
    )

    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="active",
        server_default="active",
    )

    is_synthetic: Mapped[bool] = mapped_column(
        nullable=False,
    )
