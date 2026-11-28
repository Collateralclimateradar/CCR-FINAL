
"""Persisted geographic climate screening results for bank collateral."""

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    Text,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from ccr.db.base import Base
from ccr.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class ClimateLocationAssessment(
    UUIDPrimaryKeyMixin,
    TimestampMixin,
    Base,
):
    """One provider hazard classification from a collateral screening."""

    __tablename__ = "climate_location_assessments"

    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "collateral_id"],
            ["collaterals.organization_id", "collaterals.id"],
            name="fk_climate_location_assessments_org_collateral",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "hazard_type IN ('flood', 'coastal', 'extreme_heat')",
            name="valid_location_assessment_hazard",
        ),
        CheckConstraint(
            "hazard_level IN "
            "('low', 'moderate', 'high', 'very_high', 'unknown')",
            name="valid_location_assessment_level",
        ),
        CheckConstraint(
            "assessment_scope IN "
            "('unspecified', 'point', 'administrative_area')",
            name="valid_location_assessment_scope",
        ),
        CheckConstraint(
            "latitude BETWEEN -90 AND 90",
            name="location_assessment_latitude_range",
        ),
        CheckConstraint(
            "longitude BETWEEN -180 AND 180",
            name="location_assessment_longitude_range",
        ),
        Index(
            "ix_location_assessments_org_collateral",
            "organization_id",
            "collateral_id",
        ),
        Index(
            "ix_location_assessments_screening_id",
            "screening_id",
        ),
        Index(
            "ix_location_assessments_org_hazard_time",
            "organization_id",
            "hazard_type",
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

    screening_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        nullable=False,
    )

    provider: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    hazard_type: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    hazard_level: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    raw_category: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    reference_url: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    latitude: Mapped[Decimal] = mapped_column(
        Numeric(9, 6),
        nullable=False,
    )

    longitude: Mapped[Decimal] = mapped_column(
        Numeric(9, 6),
        nullable=False,
    )

    assessment_scope: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    administrative_area: Mapped[str | None] = mapped_column(
        String(150),
        nullable=True,
    )

    administrative_level: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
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
