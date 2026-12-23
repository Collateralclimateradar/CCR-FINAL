"""Portfolio-wide climate screening runs and their per-collateral outcomes."""

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from ccr.db.base import Base
from ccr.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class ClimateScreeningRun(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One request to screen many collaterals of one organization."""

    __tablename__ = "climate_screening_runs"

    __table_args__ = (
        UniqueConstraint(
            "organization_id",
            "id",
            name="uq_climate_screening_runs_org_id",
        ),
        CheckConstraint("scope IN ('needing', 'all')", name="valid_scope"),
        CheckConstraint(
            "status IN ('active', 'completed', 'cancelled')",
            name="valid_status",
        ),
        # At most one active run per organization.
        Index(
            "uq_climate_screening_runs_one_active",
            "organization_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
            sqlite_where=text("status = 'active'"),
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    requested_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    scope: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="active"
    )
    total_count: Mapped[int] = mapped_column(Integer, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class ClimateScreeningRunItem(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """The outcome for one collateral. Every eligible collateral has one."""

    __tablename__ = "climate_screening_run_items"

    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "run_id"],
            [
                "climate_screening_runs.organization_id",
                "climate_screening_runs.id",
            ],
            name="fk_screening_run_items_run",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "collateral_id"],
            ["collaterals.organization_id", "collaterals.id"],
            name="fk_screening_run_items_collateral",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["organization_id", "collateral_id", "screening_id"],
            [
                "climate_location_screenings.organization_id",
                "climate_location_screenings.collateral_id",
                "climate_location_screenings.id",
            ],
            name="fk_screening_run_items_screening",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "run_id",
            "collateral_id",
            name="uq_screening_run_items_run_collateral",
        ),
        CheckConstraint(
            "status IN "
            "('pending', 'processing', 'succeeded', 'failed', 'skipped')",
            name="valid_status",
        ),
        Index("ix_screening_run_items_run_status", "run_id", "status"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    run_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    collateral_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="pending"
    )
    reason_code: Mapped[str | None] = mapped_column(String(50), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    claimed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    screening_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
