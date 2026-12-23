
"""Integration tests for collateral climate and loan exposure reporting."""

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import ccr.models  # noqa: F401
from ccr.db.base import Base
from ccr.models import (
    ClimateLocationHazardResult,
    ClimateLocationScreening,
    Collateral,
    Loan,
    LoanCollateral,
    Organization,
)
from ccr.services.collateral_climate_exposure import (
    ASSESSMENT_NOTICE,
    get_collateral_climate_exposure_report,
)


@pytest.fixture
def exposure_db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        yield session

    engine.dispose()


def create_organization(db, name="Exposure Test Bank"):
    organization = Organization(name=f"{name}-{uuid.uuid4().hex[:8]}")
    db.add(organization)
    db.flush()
    return organization


def create_collateral(
    db,
    organization,
    *,
    external_ref=None,
    latitude="25.204800",
    longitude="55.270800",
    is_synthetic=False,
    is_archived=False,
):
    collateral = Collateral(
        organization_id=organization.id,
        external_ref=external_ref or f"COL-{uuid.uuid4().hex[:10]}",
        property_type="villa",
        country_code="AE",
        region="Dubai",
        city="Dubai",
        latitude=(
            Decimal(latitude) if latitude is not None else None
        ),
        longitude=(
            Decimal(longitude) if longitude is not None else None
        ),
        is_synthetic=is_synthetic,
        is_archived=is_archived,
    )
    db.add(collateral)
    db.flush()
    return collateral


def create_loan(
    db,
    organization,
    *,
    external_ref=None,
    currency="AED",
    outstanding_balance="100000.00",
    is_synthetic=False,
):
    loan = Loan(
        organization_id=organization.id,
        external_ref=external_ref or f"LOAN-{uuid.uuid4().hex[:10]}",
        original_amount=Decimal("200000.00"),
        outstanding_balance=Decimal(outstanding_balance),
        currency=currency,
        origination_date=date(2025, 1, 1),
        maturity_date=date(2030, 1, 1),
        status="active",
        is_synthetic=is_synthetic,
    )
    db.add(loan)
    db.flush()
    return loan


def create_allocation(
    db,
    organization,
    loan,
    collateral,
    amount,
):
    allocation = LoanCollateral(
        organization_id=organization.id,
        loan_id=loan.id,
        collateral_id=collateral.id,
        allocated_exposure_amount=Decimal(amount),
    )
    db.add(allocation)
    db.flush()
    return allocation


def create_screening(
    db,
    organization,
    collateral,
    *,
    screened_at,
    screening_id=None,
    latitude="25.204800",
    longitude="55.270800",
    is_synthetic=False,
):
    screening = ClimateLocationScreening(
        id=screening_id or uuid.uuid4(),
        organization_id=organization.id,
        collateral_id=collateral.id,
        latitude=Decimal(latitude),
        longitude=Decimal(longitude),
        screened_at=screened_at,
        retrieved_at=screened_at,
        is_synthetic=is_synthetic,
    )
    db.add(screening)
    db.flush()
    return screening


def create_hazard(
    db,
    organization,
    collateral,
    screening,
    *,
    hazard="flood",
    level="high",
):
    result = ClimateLocationHazardResult(
        organization_id=organization.id,
        collateral_id=collateral.id,
        screening_id=screening.id,
        hazard=hazard,
        level=level,
        source="test-provider",
        retrieved_at=screening.screened_at,
        latitude=screening.latitude,
        longitude=screening.longitude,
        raw_category=level,
        reference_url="https://example.com/climate",
        assessment_scope="administrative_area",
        administrative_area="Dubai",
        administrative_level="admin1",
    )
    db.add(result)
    db.flush()
    return result


def test_empty_organization_returns_empty_report(exposure_db):
    organization = create_organization(exposure_db)

    report = get_collateral_climate_exposure_report(
        exposure_db,
        organization_id=organization.id,
    )

    assert report.organization_id == organization.id
    assert report.collateral_count == 0
    assert report.screened_collateral_count == 0
    assert report.collaterals_needing_screening == 0
    assert report.allocated_exposure_by_currency == {}
    assert report.items == ()
    assert report.assessment_notice == ASSESSMENT_NOTICE


def test_report_uses_only_latest_screening_and_its_hazards(
    exposure_db,
):
    organization = create_organization(exposure_db)
    collateral = create_collateral(exposure_db, organization)

    older = create_screening(
        exposure_db,
        organization,
        collateral,
        screened_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )
    create_hazard(
        exposure_db,
        organization,
        collateral,
        older,
        hazard="flood",
        level="very_high",
    )

    newer = create_screening(
        exposure_db,
        organization,
        collateral,
        screened_at=datetime(2026, 2, 1, tzinfo=timezone.utc),
    )
    create_hazard(
        exposure_db,
        organization,
        collateral,
        newer,
        hazard="coastal",
        level="moderate",
    )

    report = get_collateral_climate_exposure_report(
        exposure_db,
        organization_id=organization.id,
    )

    item = report.items[0]

    assert item.has_climate_screening is True
    # The newest screening covers coastal only.
    assert item.needs_climate_screening is True
    assert item.last_screened_at == newer.screened_at
    assert len(item.hazards) == 1
    assert item.hazards[0].hazard == "coastal"
    assert item.hazards[0].level == "moderate"
    assert item.has_elevated_climate_hazard is False


def test_latest_screening_uses_id_as_tiebreaker(exposure_db):
    organization = create_organization(exposure_db)
    collateral = create_collateral(exposure_db, organization)
    screened_at = datetime(2026, 3, 1, tzinfo=timezone.utc)

    lower_id = uuid.UUID("00000000-0000-0000-0000-000000000001")
    higher_id = uuid.UUID("00000000-0000-0000-0000-000000000002")

    older = create_screening(
        exposure_db,
        organization,
        collateral,
        screened_at=screened_at,
        screening_id=lower_id,
    )
    create_hazard(
        exposure_db,
        organization,
        collateral,
        older,
        hazard="flood",
        level="high",
    )

    newer = create_screening(
        exposure_db,
        organization,
        collateral,
        screened_at=screened_at,
        screening_id=higher_id,
    )
    create_hazard(
        exposure_db,
        organization,
        collateral,
        newer,
        hazard="extreme_heat",
        level="low",
    )

    report = get_collateral_climate_exposure_report(
        exposure_db,
        organization_id=organization.id,
    )

    assert len(report.items[0].hazards) == 1
    assert report.items[0].hazards[0].hazard == "extreme_heat"


def test_allocations_are_summed_separately_by_currency(exposure_db):
    organization = create_organization(exposure_db)
    collateral = create_collateral(exposure_db, organization)

    loan_aed = create_loan(
        exposure_db,
        organization,
        currency="AED",
        external_ref="LOAN-AED",
    )
    loan_usd = create_loan(
        exposure_db,
        organization,
        currency="USD",
        external_ref="LOAN-USD",
    )
    loan_aed_2 = create_loan(
        exposure_db,
        organization,
        currency="AED",
        external_ref="LOAN-AED-2",
    )

    create_allocation(
        exposure_db,
        organization,
        loan_aed,
        collateral,
        "1000.00",
    )
    create_allocation(
        exposure_db,
        organization,
        loan_usd,
        collateral,
        "500.00",
    )
    create_allocation(
        exposure_db,
        organization,
        loan_aed_2,
        collateral,
        "250.00",
    )

    report = get_collateral_climate_exposure_report(
        exposure_db,
        organization_id=organization.id,
    )

    expected = {
        "AED": Decimal("1250.00"),
        "USD": Decimal("500.00"),
    }

    assert report.allocated_exposure_by_currency == expected
    assert report.items[0].allocated_exposure_by_currency == expected
    assert len(report.items[0].loan_allocations) == 3


def test_report_aggregates_allocations_across_multiple_collaterals(
    exposure_db,
):
    organization = create_organization(exposure_db)

    collateral_a = create_collateral(
        exposure_db,
        organization,
        external_ref="MULTI-COLLATERAL-A",
    )
    collateral_b = create_collateral(
        exposure_db,
        organization,
        external_ref="MULTI-COLLATERAL-B",
    )

    loan_aed_a = create_loan(
        exposure_db,
        organization,
        currency="AED",
        external_ref="MULTI-LOAN-AED-A",
    )
    loan_aed_b = create_loan(
        exposure_db,
        organization,
        currency="AED",
        external_ref="MULTI-LOAN-AED-B",
    )
    loan_usd = create_loan(
        exposure_db,
        organization,
        currency="USD",
        external_ref="MULTI-LOAN-USD",
    )

    create_allocation(
        exposure_db,
        organization,
        loan_aed_a,
        collateral_a,
        "1000.00",
    )
    create_allocation(
        exposure_db,
        organization,
        loan_aed_b,
        collateral_b,
        "2000.00",
    )
    create_allocation(
        exposure_db,
        organization,
        loan_usd,
        collateral_b,
        "500.00",
    )

    report = get_collateral_climate_exposure_report(
        exposure_db,
        organization_id=organization.id,
    )

    expected_report_total = {
        "AED": Decimal("3000.00"),
        "USD": Decimal("500.00"),
    }

    assert report.collateral_count == 2
    assert report.allocated_exposure_by_currency == (
        expected_report_total
    )

    items_by_reference = {
        item.external_reference: item
        for item in report.items
    }

    assert set(items_by_reference) == {
        "MULTI-COLLATERAL-A",
        "MULTI-COLLATERAL-B",
    }

    assert (
        items_by_reference[
            "MULTI-COLLATERAL-A"
        ].allocated_exposure_by_currency
        == {
            "AED": Decimal("1000.00"),
        }
    )

    assert (
        items_by_reference[
            "MULTI-COLLATERAL-B"
        ].allocated_exposure_by_currency
        == {
            "AED": Decimal("2000.00"),
            "USD": Decimal("500.00"),
        }
    )


def test_multiple_hazards_and_elevated_levels_are_reported(
    exposure_db,
):
    organization = create_organization(exposure_db)
    collateral = create_collateral(exposure_db, organization)

    screening = create_screening(
        exposure_db,
        organization,
        collateral,
        screened_at=datetime(2026, 4, 1, tzinfo=timezone.utc),
    )

    create_hazard(
        exposure_db,
        organization,
        collateral,
        screening,
        hazard="flood",
        level="high",
    )
    create_hazard(
        exposure_db,
        organization,
        collateral,
        screening,
        hazard="coastal",
        level="very_high",
    )
    create_hazard(
        exposure_db,
        organization,
        collateral,
        screening,
        hazard="extreme_heat",
        level="low",
    )

    report = get_collateral_climate_exposure_report(
        exposure_db,
        organization_id=organization.id,
    )

    item = report.items[0]

    assert len(item.hazards) == 3
    assert item.has_elevated_climate_hazard is True
    assert {
        hazard.hazard
        for hazard in item.hazards
        if hazard.is_elevated
    } == {"flood", "coastal"}


def test_missing_screening_requires_screening(exposure_db):
    organization = create_organization(exposure_db)
    create_collateral(exposure_db, organization)

    report = get_collateral_climate_exposure_report(
        exposure_db,
        organization_id=organization.id,
    )

    item = report.items[0]

    assert item.has_climate_screening is False
    assert item.needs_climate_screening is True
    assert item.location_available is True
    assert item.location_changed_since_screening is False
    assert item.last_screened_at is None
    assert item.screening_is_synthetic is None
    assert report.collaterals_needing_screening == 1


def test_changed_coordinates_require_new_screening(exposure_db):
    organization = create_organization(exposure_db)
    collateral = create_collateral(exposure_db, organization)

    create_screening(
        exposure_db,
        organization,
        collateral,
        screened_at=datetime(2026, 5, 1, tzinfo=timezone.utc),
        latitude="25.204800",
        longitude="55.270800",
    )

    collateral.latitude = Decimal("25.300000")
    exposure_db.flush()

    report = get_collateral_climate_exposure_report(
        exposure_db,
        organization_id=organization.id,
    )

    item = report.items[0]

    assert item.has_climate_screening is True
    assert item.needs_climate_screening is True
    assert item.location_changed_since_screening is True
    assert report.screened_collateral_count == 1
    assert report.collaterals_needing_screening == 1


def test_missing_coordinates_require_screening(exposure_db):
    organization = create_organization(exposure_db)
    collateral = create_collateral(
        exposure_db,
        organization,
        latitude=None,
        longitude=None,
    )

    create_screening(
        exposure_db,
        organization,
        collateral,
        screened_at=datetime(2026, 6, 1, tzinfo=timezone.utc),
    )

    report = get_collateral_climate_exposure_report(
        exposure_db,
        organization_id=organization.id,
    )

    item = report.items[0]

    assert item.location_available is False
    assert item.needs_climate_screening is True
    assert item.location_changed_since_screening is True


def test_report_is_tenant_isolated_and_excludes_archived_collateral(
    exposure_db,
):
    bank_a = create_organization(exposure_db, "Bank A")
    bank_b = create_organization(exposure_db, "Bank B")

    active_a = create_collateral(
        exposure_db,
        bank_a,
        external_ref="A-ACTIVE",
    )
    create_collateral(
        exposure_db,
        bank_a,
        external_ref="A-ARCHIVED",
        is_archived=True,
    )
    collateral_b = create_collateral(
        exposure_db,
        bank_b,
        external_ref="B-ACTIVE",
    )

    loan_a = create_loan(exposure_db, bank_a)
    loan_b = create_loan(exposure_db, bank_b)

    create_allocation(
        exposure_db,
        bank_a,
        loan_a,
        active_a,
        "100.00",
    )
    create_allocation(
        exposure_db,
        bank_b,
        loan_b,
        collateral_b,
        "900.00",
    )

    report = get_collateral_climate_exposure_report(
        exposure_db,
        organization_id=bank_a.id,
    )

    assert report.collateral_count == 1
    assert [item.external_reference for item in report.items] == [
        "A-ACTIVE"
    ]
    assert report.allocated_exposure_by_currency == {
        "AED": Decimal("100.00")
    }


def test_synthetic_flags_are_preserved(exposure_db):
    organization = create_organization(exposure_db)
    collateral = create_collateral(
        exposure_db,
        organization,
        is_synthetic=True,
    )
    loan = create_loan(
        exposure_db,
        organization,
        is_synthetic=True,
    )
    create_allocation(
        exposure_db,
        organization,
        loan,
        collateral,
        "300.00",
    )
    screening = create_screening(
        exposure_db,
        organization,
        collateral,
        screened_at=datetime(2026, 7, 1, tzinfo=timezone.utc),
        is_synthetic=True,
    )
    create_hazard(
        exposure_db,
        organization,
        collateral,
        screening,
    )

    report = get_collateral_climate_exposure_report(
        exposure_db,
        organization_id=organization.id,
    )

    item = report.items[0]

    assert item.is_synthetic is True
    assert item.screening_is_synthetic is True
    assert item.loan_allocations[0].is_synthetic is True


def test_report_does_not_write_to_database(exposure_db):
    organization = create_organization(exposure_db)
    collateral = create_collateral(exposure_db, organization)
    loan = create_loan(exposure_db, organization)

    create_allocation(
        exposure_db,
        organization,
        loan,
        collateral,
        "700.00",
    )
    screening = create_screening(
        exposure_db,
        organization,
        collateral,
        screened_at=datetime(2026, 8, 1, tzinfo=timezone.utc),
    )
    create_hazard(
        exposure_db,
        organization,
        collateral,
        screening,
    )
    exposure_db.commit()

    before = {
        "collaterals": exposure_db.scalar(
            select(func.count()).select_from(Collateral)
        ),
        "loans": exposure_db.scalar(
            select(func.count()).select_from(Loan)
        ),
        "allocations": exposure_db.scalar(
            select(func.count()).select_from(LoanCollateral)
        ),
        "screenings": exposure_db.scalar(
            select(func.count()).select_from(ClimateLocationScreening)
        ),
        "hazards": exposure_db.scalar(
            select(func.count()).select_from(
                ClimateLocationHazardResult
            )
        ),
    }

    report = get_collateral_climate_exposure_report(
        exposure_db,
        organization_id=organization.id,
    )
    exposure_db.flush()

    after = {
        "collaterals": exposure_db.scalar(
            select(func.count()).select_from(Collateral)
        ),
        "loans": exposure_db.scalar(
            select(func.count()).select_from(Loan)
        ),
        "allocations": exposure_db.scalar(
            select(func.count()).select_from(LoanCollateral)
        ),
        "screenings": exposure_db.scalar(
            select(func.count()).select_from(ClimateLocationScreening)
        ),
        "hazards": exposure_db.scalar(
            select(func.count()).select_from(
                ClimateLocationHazardResult
            )
        ),
    }

    assert report.collateral_count == 1
    assert after == before
