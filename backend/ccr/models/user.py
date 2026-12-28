"""Users belong to exactly one organization.

Only an Argon2 hash of the password is stored (never the password itself).
A user with no hash cannot log in.
"""

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Uuid,
    case,
    false,
)
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import Mapped, mapped_column

from ccr.db.base import Base
from ccr.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class UserRole(str, enum.Enum):
    ADMIN = "admin"
    ANALYST = "analyst"
    VIEWER = "viewer"
    PLATFORM_ADMIN = "platform_admin"


# Shown to a bank instead of the personal name. The user id stays in the log.
PLATFORM_NAME = "CCR platform administrator"


class User(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "role IN ('admin', 'analyst', 'viewer', 'platform_admin')",
            name="role_valid",
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        index=True,
        nullable=False,
    )

    email: Mapped[str] = mapped_column(
        String(320),
        unique=True,
        nullable=False,
    )

    full_name: Mapped[str] = mapped_column(
        String(200),
        nullable=False,
    )

    role: Mapped[str] = mapped_column(
        String(20),
        default=UserRole.VIEWER.value,
        nullable=False,
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False,
    )

    password_hash: Mapped[str | None] = mapped_column(
        String(255),
    )

    # Increased to end every session that was issued before.
    token_version: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
    )

    # True while the user still has a temporary password.
    must_change_password: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=false(),
        nullable=False,
    )

    # After this, an administrator must issue a new temporary password.
    temporary_password_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )

    # Two-step sign-in. The secret is encrypted. It counts only once
    # mfa_enabled_at is set.
    mfa_secret: Mapped[str | None] = mapped_column(String(255))
    mfa_enabled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    # The last code that was used, so that no code works twice.
    mfa_last_step: Mapped[int | None] = mapped_column(BigInteger)
    mfa_recovery_hashes: Mapped[list[str] | None] = mapped_column(
        JSON(none_as_null=True)
    )

    @property
    def mfa_enabled(self) -> bool:
        return self.mfa_enabled_at is not None

    @hybrid_property
    def shown_name(self) -> str:
        """The name that a bank sees in its records."""

        if self.role == UserRole.PLATFORM_ADMIN.value:
            return PLATFORM_NAME
        return self.full_name

    @shown_name.inplace.expression
    @classmethod
    def _shown_name(cls):
        return case(
            (cls.role == UserRole.PLATFORM_ADMIN.value, PLATFORM_NAME),
            else_=cls.full_name,
        )
