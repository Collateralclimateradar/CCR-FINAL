
"""Organization-scoped allocation of loans to collateral assets."""

import uuid
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    ForeignKeyConstraint,
    Index,
    Numeric,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from ccr.db.base import Base
from ccr.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class LoanCollateral(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Allocate part of a loan's outstanding exposure to one collateral."""

    __tablename__ = "loan_collaterals"

    __table_args__ = (
        UniqueConstraint(
            "organization_id",
            "loan_id",
            "collateral_id",
            name="uq_loan_collateral_allocation",
        ),
        CheckConstraint(
            "allocated_exposure_amount > 0",
            name="allocated_exposure_positive",
        ),
        ForeignKeyConstraint(
            ["organization_id", "loan_id"],
            ["loans.organization_id", "loans.id"],
            name="fk_loan_collateral_loan_org",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["organization_id", "collateral_id"],
            ["collaterals.organization_id", "collaterals.id"],
            name="fk_loan_collateral_collateral_org",
            ondelete="RESTRICT",
        ),
        Index(
            "ix_loan_collaterals_org_loan",
            "organization_id",
            "loan_id",
        ),
        Index(
            "ix_loan_collaterals_org_collateral",
            "organization_id",
            "collateral_id",
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        nullable=False,
    )

    loan_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        nullable=False,
    )

    collateral_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        nullable=False,
    )

    allocated_exposure_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 2),
        nullable=False,
    )
