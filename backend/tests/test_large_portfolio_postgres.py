"""The reports of a large portfolio that was loaded a moment ago (PostgreSQL)."""

import os
import time
import uuid
from datetime import date, datetime, timezone

import pytest
from sqlalchemy import create_engine, insert, text
from sqlalchemy.orm import Session

from ccr.models import (
    ClimateLocationHazardResult,
    ClimateLocationScreening,
    Collateral,
    Loan,
    LoanCollateral,
    Organization,
    Valuation,
)
from ccr.services.collateral_climate_exposure import (
    get_collateral_climate_exposure_report,
)
from ccr.services.loan_collateral_integrity import (
    check_loan_collateral_integrity,
)

SIZE = 4000
TABLES = (
    "collaterals", "climate_location_screenings", "loans", "valuations",
    "climate_location_hazard_results", "loan_collaterals",
)


def add_bank(db):
    """Add a bank with one screened, valued and pledged collateral per loan."""

    org = uuid.uuid4()
    now = datetime.now(timezone.utc)
    place = {"latitude": 25.2, "longitude": 55.27}
    collaterals = [uuid.uuid4() for _ in range(SIZE)]
    screenings = [uuid.uuid4() for _ in range(SIZE)]
    loans = [uuid.uuid4() for _ in range(SIZE)]

    db.add(Organization(id=org, name=f"Large {org}"))
    db.flush()
    db.execute(insert(Collateral), [
        {"id": key, "organization_id": org, "external_ref": f"C{n:05}",
         "property_type": "villa", "is_synthetic": True, **place}
        for n, key in enumerate(collaterals)
    ])
    db.execute(insert(ClimateLocationScreening), [
        {"id": key, "organization_id": org, "collateral_id": collateral,
         "screened_at": now, "retrieved_at": now, "is_synthetic": True, **place}
        for key, collateral in zip(screenings, collaterals)
    ])
    db.execute(insert(ClimateLocationHazardResult), [
        {"organization_id": org, "collateral_id": collateral,
         "screening_id": key, "hazard": hazard, "level": "high",
         "source": "test", "retrieved_at": now,
         "assessment_scope": "administrative_area", **place}
        for key, collateral in zip(screenings, collaterals)
        for hazard in ("flood", "coastal", "extreme_heat")
    ])
    db.execute(insert(Valuation), [
        {"collateral_id": collateral, "value_amount": 100, "currency": "AED",
         "valuation_date": date(2026, 1, 1), "is_synthetic": True}
        for collateral in collaterals
    ])
    db.execute(insert(Loan), [
        {"id": key, "organization_id": org, "external_ref": f"L{n:05}",
         "original_amount": 50, "outstanding_balance": 50, "currency": "AED",
         "origination_date": date(2025, 1, 1), "status": "active",
         "is_synthetic": True}
        for n, key in enumerate(loans)
    ])
    db.execute(insert(LoanCollateral), [
        {"organization_id": org, "loan_id": loan, "collateral_id": collateral,
         "allocated_exposure_amount": 50}
        for loan, collateral in zip(loans, collaterals)
    ])
    db.commit()
    return org, collaterals


@pytest.fixture
def new_bank():
    """A bank that PostgreSQL has not counted yet, as just after an import.

    It counted the records when there was only another bank, so it expects to
    find nothing here. Wrong guesses like this are where slow queries start.
    """

    url = os.environ.get("DATABASE_URL", "")
    if "postgresql" not in url:
        pytest.skip("This test requires PostgreSQL.")

    engine = create_engine(url)
    with Session(engine) as db:
        for table in TABLES:
            db.execute(text(f"ALTER TABLE {table} SET (autovacuum_enabled = off)"))
        add_bank(db)
        for table in TABLES:
            db.execute(text(f"ANALYZE {table}"))
        yield db, *add_bank(db)
        db.rollback()
        for table in TABLES:
            db.execute(text(f"ALTER TABLE {table} RESET (autovacuum_enabled)"))
        db.commit()
    engine.dispose()


def test_reports_do_not_slow_down_before_the_records_are_counted(new_bank):
    db, org, collaterals = new_bank

    started = time.monotonic()
    report = get_collateral_climate_exposure_report(db, organization_id=org)
    assert time.monotonic() - started < 3

    assert report.complete_screening_count == SIZE
    assert all(len(item.hazards) == 3 for item in report.items)
    assert all(item.credit_linkage.exposure_to_value_pct == 50 for item in report.items)

    started = time.monotonic()
    assert not check_loan_collateral_integrity(db, organization_id=org).issues
    assert time.monotonic() - started < 3

    started = time.monotonic()
    one = get_collateral_climate_exposure_report(
        db, organization_id=org, collateral_id=collaterals[7]
    )
    assert time.monotonic() - started < 0.5
    assert one.items == (report.items[7],)
