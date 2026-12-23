"""Failed sign-in attempts, shared by every application instance."""

from datetime import datetime

from sqlalchemy import DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from ccr.db.base import Base


class LoginThrottle(Base):
    __tablename__ = "login_throttles"

    # SHA-256 of the lower-case email, so no address is stored here.
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False)
    window_started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
