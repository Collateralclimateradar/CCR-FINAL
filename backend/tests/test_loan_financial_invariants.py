
"""Tests for loan financial-state invariants."""

import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import ccr.models  # noqa: F401
from ccr.db.base import Base
from ccr.models import Loan, Organization


@pytest.fixture
def db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        yield session

    engine.dispose()


def create_loan(db, status, outstanding_balance):
    organization = Organization(
        name=f"Integrity Bank {uuid.uuid4().hex[:8]}"
    )
    db.add(organization)
    db.flush()

    loan = Loan(
        organization_id=organization.id,
        external_ref=f"LOAN-{uuid.uuid4().hex[:10]}",
        original_amount=Decimal("1000000.00"),
        outstanding_balance=Decimal(outstanding_balance),
        currency="AED",
        origination_date=date(2025, 1, 1),
        maturity_date=date(2030, 1, 1),
        status=status,
        is_synthetic=True,
    )
    db.add(loan)
    return loan


@pytest.mark.parametrize(
    ("status", "balance"),
    [
        ("active", "800000.00"),
        ("defaulted", "300000.00"),
        ("closed", "100000.00"),
        ("closed", "0.00"),
        ("paid_off", "0.00"),
    ],
)
def test_accepts_valid_loan_financial_state(db, status, balance):
    loan = create_loan(db, status, balance)
    db.flush()

    assert loan.id is not None


def test_rejects_paid_off_loan_with_remaining_balance(db):
    create_loan(db, "paid_off", "100000.00")

    with pytest.raises(IntegrityError):
        db.flush()
