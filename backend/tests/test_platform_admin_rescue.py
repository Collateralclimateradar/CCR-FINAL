"""The way back in for a platform administrator who lost their phone."""

from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from ccr.db.base import Base
from ccr.models import AuditLog, Organization, User
from scripts import reset_platform_admin_two_step as rescue


@pytest.fixture
def database(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path}/ccr.db"
    engine = create_engine(url)
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        bank = Organization(name="Bank")
        db.add(bank)
        db.flush()
        for role in ("platform_admin", "admin"):
            db.add(User(
                organization_id=bank.id, email=f"{role}@example.com",
                full_name="X", role=role, mfa_secret="sealed",
                mfa_recovery_hashes=["x"], mfa_enabled_at=datetime.now(timezone.utc),
            ))
        db.commit()
    monkeypatch.setenv("DATABASE_URL", url)
    yield engine
    engine.dispose()


def _user(engine, email):
    with Session(engine) as db:
        return db.scalars(select(User).where(User.email == email)).one()


def test_it_clears_the_phone_and_ends_the_sessions(database, monkeypatch):
    monkeypatch.setenv("CCR_PLATFORM_ADMIN_EMAIL", " Platform_Admin@example.com ")
    rescue.main()
    user = _user(database, "platform_admin@example.com")
    assert (user.mfa_enabled, user.mfa_secret, user.token_version) == (False, None, 1)
    with Session(database) as db:
        assert db.scalars(select(AuditLog.action)).all() == ["user.two_step_reset"]


def test_it_never_touches_the_staff_of_a_bank(database, monkeypatch):
    monkeypatch.setenv("CCR_PLATFORM_ADMIN_EMAIL", "admin@example.com")
    with pytest.raises(RuntimeError):
        rescue.main()
    assert _user(database, "admin@example.com").mfa_enabled
