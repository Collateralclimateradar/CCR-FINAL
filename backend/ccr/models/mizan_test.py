"""Saved Mizan stress tests. The database refuses to change them."""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    JSON,
    String,
    Uuid,
)
from sqlalchemy.orm import Mapped, deferred, mapped_column

from ccr.db.base import Base
from ccr.models.mixins import UUIDPrimaryKeyMixin, utcnow


class MizanTest(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "mizan_tests"

    __table_args__ = (
        CheckConstraint(
            "hazard IN ('storm_surge', 'rainfall_flood')", name="valid_hazard"
        ),
        Index("ix_mizan_tests_org_created", "organization_id", "created_at"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    created_by_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    hazard: Mapped[str] = mapped_column(String(20), nullable=False)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, nullable=False)
    uses_demo_rates: Mapped[bool] = mapped_column(Boolean, nullable=False)
    method_version: Mapped[str] = mapped_column(String(20), nullable=False)
    # The same inputs always have the same fingerprint, and so the same result.
    input_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    result_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    # Amounts are text, so that no number loses a digit.
    summary: Mapped[dict] = mapped_column(JSON, nullable=False)
    rates: Mapped[list] = deferred(mapped_column(JSON, nullable=False))
    items: Mapped[list] = deferred(mapped_column(JSON, nullable=False))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
