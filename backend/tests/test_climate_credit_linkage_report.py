
"""Integration tests for valuation-to-credit linkage in CCR reports."""

import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import ccr.models  # noqa: F401
from ccr.db.base import Base
from ccr.models import (
    Collateral,
    Loan,
    LoanCollateral,
    Organization,
    Valuation,
)
from ccr.services.collateral_climate_exposure import (
    get_collateral_climate_exposure_report,
)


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


def create_organization(db):
    organization = Organization(
        name=f"Credit Linkage Bank {uuid.uuid4().hex[:8]}"
    )
    db.add(organization)
    db.flush()
    return organization


def create_collateral(db, organization):
    collateral = Collateral(
        organization_id=organization.id,
        external_ref=f"COL-{uuid.uuid4().hex[:10]}",
        property_type="villa",
        country_code="AE",
        region="Dubai",
        city="Dubai",
        latitude=Decimal("25.204800"),
        longitude=Decimal("55.270800"),
        is_synthetic=True,
        is_archived=False,
    )
    db.add(collateral)
    db.flush()
    return collateral


def create_loan(db, organization, currency="AED"):
    loan = Loan(
        organization_id=organization.id,
        external_ref=f"LOAN-{uuid.uuid4().hex[:10]}",
        original_amount=Decimal("600000.00"),
        outstanding_balance=Decimal("400000.00"),
        currency=currency,
        origination_date=date(2025, 1, 1),
        maturity_date=date(2030, 1, 1),
        status="active",
        is_synthetic=True,
    )
    db.add(loan)
    db.flush()
    return loan


def create_allocation(db, organization, loan, collateral, amount):
    allocation = LoanCollateral(
        organization_id=organization.id,
        loan_id=loan.id,
        collateral_id=collateral.id,
        allocated_exposure_amount=Decimal(amount),
    )
    db.add(allocation)
    db.flush()
    return allocation


def create_valuation(
    db,
    collateral,
    *,
    amount,
    currency="AED",
    valuation_date=date(2026, 1, 1),
):
    valuation = Valuation(
        collateral_id=collateral.id,
        value_amount=Decimal(amount),
        currency=currency,
        valuation_date=valuation_date,
        source="integration-test",
        is_synthetic=True,
    )
    db.add(valuation)
    db.flush()
    return valuation


def test_report_calculates_credit_linkage_for_matching_currency(db):
    organization = create_organization(db)
    collateral = create_collateral(db, organization)
    loan = create_loan(db, organization, currency="AED")

    create_allocation(
        db, organization, loan, collateral, "400000.00"
    )
    create_valuation(
        db,
        collateral,
        amount="1000000.00",
        currency="AED",
    )

    report = get_collateral_climate_exposure_report(
        db,
        organization_id=organization.id,
    )

    item = report.items[0]

    assert item.credit_linkage.status == "comparable"
    assert item.credit_linkage.currency == "AED"
    assert item.credit_linkage.valuation_amount == Decimal("1000000.00")
    assert item.credit_linkage.allocated_exposure_amount == Decimal("400000.00")
    assert item.credit_linkage.exposure_to_value_pct == Decimal("40.00")
    assert item.credit_linkage.collateral_coverage_multiple == Decimal("2.50")


def test_report_does_not_combine_different_currencies(db):
    organization = create_organization(db)
    collateral = create_collateral(db, organization)

    loan_aed = create_loan(db, organization, currency="AED")
    loan_usd = create_loan(db, organization, currency="USD")

    create_allocation(
        db, organization, loan_aed, collateral, "400000.00"
    )
    create_allocation(
        db, organization, loan_usd, collateral, "200000.00"
    )
    create_valuation(
        db,
        collateral,
        amount="1000000.00",
        currency="EUR",
    )

    report = get_collateral_climate_exposure_report(
        db,
        organization_id=organization.id,
    )

    linkage = report.items[0].credit_linkage

    assert linkage.status == "currency_mismatch"
    assert linkage.allocated_exposure_amount is None
    assert linkage.exposure_to_value_pct is None
    assert linkage.collateral_coverage_multiple is None


def test_report_uses_latest_valuation(db):
    organization = create_organization(db)
    collateral = create_collateral(db, organization)
    loan = create_loan(db, organization)

    create_allocation(
        db, organization, loan, collateral, "250000.00"
    )

    create_valuation(
        db,
        collateral,
        amount="800000.00",
        valuation_date=date(2025, 1, 1),
    )
    create_valuation(
        db,
        collateral,
        amount="1000000.00",
        valuation_date=date(2026, 1, 1),
    )

    report = get_collateral_climate_exposure_report(
        db,
        organization_id=organization.id,
    )

    linkage = report.items[0].credit_linkage

    assert linkage.valuation_amount == Decimal("1000000.00")
    assert linkage.exposure_to_value_pct == Decimal("25.00")
    assert linkage.collateral_coverage_multiple == Decimal("4.00")


def test_report_handles_missing_valuation_without_estimation(db):
    organization = create_organization(db)
    collateral = create_collateral(db, organization)
    loan = create_loan(db, organization)

    create_allocation(
        db, organization, loan, collateral, "400000.00"
    )

    report = get_collateral_climate_exposure_report(
        db,
        organization_id=organization.id,
    )

    linkage = report.items[0].credit_linkage

    assert linkage.status == "missing_valuation"
    assert linkage.valuation_amount is None
    assert linkage.exposure_to_value_pct is None
    assert linkage.collateral_coverage_multiple is None


def test_report_keeps_valuation_and_exposure_synthetic_flags(db):
    organization = create_organization(db)
    collateral = create_collateral(db, organization)
    loan = create_loan(db, organization)

    create_allocation(
        db, organization, loan, collateral, "300000.00"
    )
    create_valuation(
        db,
        collateral,
        amount="900000.00",
    )

    report = get_collateral_climate_exposure_report(
        db,
        organization_id=organization.id,
    )

    linkage = report.items[0].credit_linkage

    assert linkage.valuation_is_synthetic is True
