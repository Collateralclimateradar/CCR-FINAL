"""The daily brief of a bank, and the tasks its staff put aside."""

import uuid
from datetime import date

from sqlalchemy import JSON, Date, ForeignKey, String, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from ccr.db.base import Base
from ccr.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class DailyBrief(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """What the first brief of a day found, and what the model wrote."""

    __tablename__ = "daily_briefs"

    __table_args__ = (
        UniqueConstraint(
            "organization_id", "brief_date", name="uq_daily_briefs_org_date"
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    brief_date: Mapped[date] = mapped_column(Date, nullable=False)
    # Task code -> short keys of its records.
    snapshot: Mapped[dict] = mapped_column(JSON, nullable=False)
    # Language -> text, fingerprint of the facts, and number of model calls.
    narratives: Mapped[dict] = mapped_column(JSON, nullable=False)


class HiddenBriefTask(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "hidden_brief_tasks"

    __table_args__ = (
        UniqueConstraint(
            "organization_id", "code", name="uq_hidden_brief_tasks_org_code"
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    # The first day on which the task is shown again.
    hidden_until: Mapped[date] = mapped_column(Date, nullable=False)
    # A record that is not among these brings the task back at once.
    keys: Mapped[list] = mapped_column(JSON, nullable=False)
