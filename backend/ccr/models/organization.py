
"""Organization = one bank (or financial institution). Each has its own data."""

from sqlalchemy import Boolean, CheckConstraint, Integer, String, false
from sqlalchemy.orm import Mapped, mapped_column

from ccr.db.base import Base
from ccr.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class Organization(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "organizations"

    __table_args__ = (
        CheckConstraint(
            "climate_screening_max_age_days IS NULL "
            "OR climate_screening_max_age_days >= 1",
            name="climate_screening_max_age_days_positive",
        ),
    )

    name: Mapped[str] = mapped_column(
        String(200),
        unique=True,
        nullable=False,
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False,
    )

    # Administrators always need two-step sign-in. This adds everybody else.
    require_two_step: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=false(),
        nullable=False,
    )

    climate_screening_max_age_days: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        default=None,
    )
