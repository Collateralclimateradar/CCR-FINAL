"""Shared helpers for API tests that need organizations, users and records."""

import uuid
from datetime import date
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import ccr.models  # noqa: F401
from ccr.core.config import get_settings
from ccr.core.security import create_access_token, hash_password
from ccr.db.base import Base
from ccr.models import Collateral, Loan, LoanCollateral, Organization, User

TEST_DATABASES = ("ci_db",)


def require_test_database(url: str) -> None:
    """Stop unless this is a database that the tests may empty."""

    parts = make_url(url)
    if parts.get_backend_name() == "sqlite":
        return
    name = parts.database or ""
    if (
        parts.host not in ("localhost", "127.0.0.1")
        or parts.query
        or not (name in TEST_DATABASES or name.endswith("_e2e"))
    ):
        raise RuntimeError(
            "The tests delete everything in their database. DATABASE_URL must "
            "be a local test database: ci_db, or a name that ends in _e2e."
        )


PASSWORD = "Test-Password-2026!"
_PASSWORD_HASH = hash_password(PASSWORD)


class ApiEnv:
    """An isolated in-memory database plus an HTTP client bound to it."""

    def __init__(self, app, get_db):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)

        def override():
            with Session(self.engine, expire_on_commit=False) as session:
                yield session

        app.dependency_overrides[get_db] = override
        self.client = TestClient(app)

    def add(self, record):
        with Session(self.engine, expire_on_commit=False) as db:
            db.add(record)
            db.commit()
        return record

    def bank(self, name=None):
        return self.add(
            Organization(name=name or f"Bank {uuid.uuid4().hex}")
        ).id

    def user(self, organization_id, role="admin", **values):
        values.setdefault("email", f"{role}-{uuid.uuid4().hex}@example.com")
        return self.add(
            User(
                organization_id=organization_id,
                full_name=f"Test {role}",
                role=role,
                password_hash=_PASSWORD_HASH,
                **values,
            )
        )

    def headers(self, organization_id, role="admin"):
        user = self.user(organization_id, role)
        return self.headers_for(user)

    @staticmethod
    def headers_for(user):
        token = create_access_token(user.id, get_settings())
        return {"Authorization": f"Bearer {token}"}

    def collateral(self, organization_id, **values):
        defaults = {
            "external_ref": f"COL-{uuid.uuid4().hex[:10]}",
            "property_type": "villa",
            "country_code": "AE",
            "region": "Dubai",
            "city": "Dubai",
            "latitude": Decimal("25.204800"),
            "longitude": Decimal("55.270800"),
            "is_synthetic": True,
        }
        return self.add(
            Collateral(organization_id=organization_id, **{**defaults, **values})
        ).id

    def loan(self, organization_id, **values):
        defaults = {
            "external_ref": f"LOAN-{uuid.uuid4().hex[:10]}",
            "original_amount": Decimal("1000000.00"),
            "outstanding_balance": Decimal("800000.00"),
            "currency": "AED",
            "origination_date": date(2025, 1, 1),
            "status": "active",
            "is_synthetic": True,
        }
        return self.add(
            Loan(organization_id=organization_id, **{**defaults, **values})
        ).id

    def allocation(self, organization_id, loan_id, collateral_id, amount):
        return self.add(
            LoanCollateral(
                organization_id=organization_id,
                loan_id=loan_id,
                collateral_id=collateral_id,
                allocated_exposure_amount=Decimal(amount),
            )
        ).id


def org_url(organization_id, path=""):
    return f"/api/v1/organizations/{organization_id}{path}"
