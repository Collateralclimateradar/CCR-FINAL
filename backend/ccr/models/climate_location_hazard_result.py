
"""Persist individual hazard results from a climate location screening."""

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from ccr.db.base import Base
from ccr.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class ClimateLocationHazardResult(
    UUIDPrimaryKeyMixin,
    TimestampMixin,
    Base,
):
    """One provider classification for one hazard in a screening run."""

    __tablename__ = "climate_location_hazard_results"

    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "collateral_id", "screening_id"],
            [
                "climate_location_screenings.organization_id",
                "climate_location_screenings.collateral_id",
                "climate_location_screenings.id",
            ],
            name="fk_location_hazard_results_screening",
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "screening_id",
            "hazard",
            name="uq_location_hazard_result_screening_hazard",
        ),
        CheckConstraint(
            "hazard IN ('flood', 'coastal', 'extreme_heat')",
            name="valid_hazard",
        ),
        CheckConstraint(
            "level IN ('low', 'moderate', 'high', 'very_high', 'unknown')",
            name="valid_level",
        ),
        CheckConstraint(
            "assessment_scope IN "
            "('unspecified', 'point', 'administrative_area')",
            name="valid_assessment_scope",
        ),
        Index(
            "ix_location_hazard_results_org_hazard_time",
            "organization_id",
            "hazard",
            "retrieved_at",
        ),
        Index(
            "ix_location_hazard_results_screening",
            "screening_id",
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

    hazard: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    level: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    source: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    retrieved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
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

    raw_category: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    reference_url: Mapped[str | None] = mapped_column(
        String(2048),
        nullable=True,
    )

    assessment_scope: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="unspecified",
    )

    administrative_area: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    administrative_level: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
    )
