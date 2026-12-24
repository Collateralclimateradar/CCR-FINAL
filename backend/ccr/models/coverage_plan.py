"""Plans that say which uncovered loans of a Mizan test to review first."""

import uuid
from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Index, Integer, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from ccr.db.base import Base
from ccr.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class CoveragePlan(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "coverage_plans"

    __table_args__ = (
        Index("ix_coverage_plans_org_test", "organization_id", "mizan_test_id"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    mizan_test_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("mizan_tests.id", ondelete="RESTRICT"), nullable=False
    )
    created_by_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    goal: Mapped[dict] = mapped_column(JSON, nullable=False)
    # Amounts are text, as in the test.
    result: Mapped[dict] = mapped_column(JSON, nullable=False)
    memo: Mapped[str] = mapped_column(Text, nullable=False)
    # What staff recorded for each loan, by its rank in the plan.
    reviews: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    ai_calls: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # Set once. The plan cannot be changed after that.
    approved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="RESTRICT")
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
