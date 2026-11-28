"""A single climate screening run for one collateral asset."""

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Numeric,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from ccr.db.base import Base
from ccr.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class ClimateLocationScreening(
    UUIDPrimaryKeyMixin,
    TimestampMixin,
    Base,
):
    """Groups all hazard assessments produced by one screening run."""

    __tablename__ = "climate_location_screenings"

    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "collateral_id"],
            ["collaterals.organization_id", "collaterals.id"],
            name="fk_location_screenings_org_collateral",
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "organization_id",
            "collateral_id",
            "id",
            name="uq_location_screenings_org_collateral_id",
        ),
        Index(
            "ix_location_screenings_org_collateral_time",
            "organization_id",
            "collateral_id",
            "screened_at",
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        nullable=False,
    )

    collateral_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        nullable=False,
    )

    latitude: Mapped[Decimal] = mapped_column(
        Numeric(9, 6),
        nullable=False,
    )

    longitude: Mapped[Decimal] = mapped_column(
        Numeric(9, 6),
        nullable=False,
    )

    screened_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    retrieved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    is_synthetic: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
    )
