
"""API tests for organization-scoped collateral climate exposure reports."""

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import ccr.models  # noqa: F401
from ccr.core.security import hash_password
from ccr.db.base import Base
from ccr.db.session import get_db
from ccr.main import app
from ccr.models import (
    ClimateLocationHazardResult,
    ClimateLocationScreening,
    Collateral,
    Loan,
    LoanCollateral,
    Organization,
    User,
)


@pytest.fixture
def exposure_api_client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)

    def override_db():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db] = override_db

    client = TestClient(app)
    client.test_engine = engine

    yield client

    app.dependency_overrides.clear()
    engine.dispose()


def create_bank(client, name="Exposure API Bank"):
    with Session(client.test_engine) as db:
        organization = Organization(
            name=f"{name}-{uuid.uuid4().hex[:8]}"
        )
        db.add(organization)
        db.commit()
        db.refresh(organization)
        return str(organization.id)


def create_user_and_login(
    client,
    organization_id,
    *,
    role="admin",
):
    password = "Test-Password-2026!"
    email = f"exposure-{uuid.uuid4().hex}@example.com"

    with Session(client.test_engine) as db:
        user = User(
            organization_id=uuid.UUID(organization_id),
            email=email,
            full_name="Exposure API Test User",
            role=role,
            is_active=True,
            password_hash=hash_password(password),
        )
        db.add(user)
        db.commit()

    response = client.post(
        "/api/v1/auth/login",
        json={
            "email": email,
            "password": password,
        },
    )
    assert response.status_code == 200, response.text

    return {
        "Authorization": (
            f"Bearer {response.json()['access_token']}"
        )
    }


def create_collateral(
    client,
    organization_id,
    *,
    is_archived=False,
):
    with Session(client.test_engine) as db:
        collateral = Collateral(
            organization_id=uuid.UUID(organization_id),
            external_ref=f"COL-{uuid.uuid4().hex[:10]}",
            property_type="villa",
            country_code="AE",
            region="Dubai",
            city="Dubai",
            latitude=Decimal("25.204800"),
            longitude=Decimal("55.270800"),
            is_synthetic=False,
            is_archived=is_archived,
        )
        db.add(collateral)
        db.commit()
        db.refresh(collateral)
        return str(collateral.id)


def create_exposure_records(
    client,
    organization_id,
    collateral_id,
):
    organization_uuid = uuid.UUID(organization_id)
    collateral_uuid = uuid.UUID(collateral_id)

    with Session(client.test_engine) as db:
        loan = Loan(
            organization_id=organization_uuid,
            external_ref=f"LOAN-{uuid.uuid4().hex[:10]}",
            borrower_reference="BORROWER-API-001",
            original_amount=Decimal("500000.00"),
            outstanding_balance=Decimal("400000.00"),
            currency="AED",
            origination_date=date(2025, 1, 1),
            maturity_date=date(2030, 1, 1),
            status="active",
            is_synthetic=False,
        )
        db.add(loan)
        db.flush()

        allocation = LoanCollateral(
            organization_id=organization_uuid,
            loan_id=loan.id,
            collateral_id=collateral_uuid,
            allocated_exposure_amount=Decimal("125000.00"),
        )
        db.add(allocation)

        screened_at = datetime(
            2026,
            6,
            1,
            tzinfo=timezone.utc,
        )

        screening = ClimateLocationScreening(
            organization_id=organization_uuid,
            collateral_id=collateral_uuid,
            latitude=Decimal("25.204800"),
            longitude=Decimal("55.270800"),
            screened_at=screened_at,
            retrieved_at=screened_at,
            is_synthetic=False,
        )
        db.add(screening)
        db.flush()

        hazard = ClimateLocationHazardResult(
            organization_id=organization_uuid,
            collateral_id=collateral_uuid,
            screening_id=screening.id,
            hazard="flood",
            level="high",
            source="test-provider",
            retrieved_at=screened_at,
            latitude=Decimal("25.204800"),
            longitude=Decimal("55.270800"),
            raw_category="HIGH",
            reference_url="https://example.com/climate",
            assessment_scope="administrative_area",
            administrative_area="Dubai",
            administrative_level="admin1",
        )
        db.add(hazard)
        db.commit()


def report_url(organization_id):
    return (
        f"/api/v1/organizations/{organization_id}"
        "/collateral-climate-exposure"
    )


def test_exposure_report_requires_authentication(
    exposure_api_client,
):
    organization_id = create_bank(exposure_api_client)

    response = exposure_api_client.get(
        report_url(organization_id)
    )

    assert response.status_code == 401


def test_exposure_report_returns_collateral_loan_and_hazard_data(
    exposure_api_client,
):
    organization_id = create_bank(exposure_api_client)
    headers = create_user_and_login(
        exposure_api_client,
        organization_id,
    )
    collateral_id = create_collateral(
        exposure_api_client,
        organization_id,
    )

    create_exposure_records(
        exposure_api_client,
        organization_id,
        collateral_id,
    )

    response = exposure_api_client.get(
        report_url(organization_id),
        headers=headers,
    )

    assert response.status_code == 200, response.text

    report = response.json()

    assert report["organization_id"] == organization_id
    assert report["collateral_count"] == 1
    assert report["screened_collateral_count"] == 1
    # The saved screening covers flood only.
    assert report["collaterals_needing_screening"] == 1

    assert Decimal(
        report["allocated_exposure_by_currency"]["AED"]
    ) == Decimal("125000.00")

    assert len(report["items"]) == 1

    item = report["items"][0]

    assert item["collateral_id"] == collateral_id
    assert item["external_reference"].startswith("COL-")
    assert item["property_type"] == "villa"
    assert item["has_climate_screening"] is True
    assert item["needs_climate_screening"] is True
    assert item["has_elevated_climate_hazard"] is True

    assert len(item["hazards"]) == 1
    assert item["hazards"][0]["hazard"] == "flood"
    assert item["hazards"][0]["level"] == "high"
    assert item["hazards"][0]["assessment_scope"] == (
        "administrative_area"
    )

    assert len(item["loan_allocations"]) == 1
    allocation = item["loan_allocations"][0]

    assert allocation["loan_reference"].startswith("LOAN-")
    assert allocation["loan_status"] == "active"
    assert allocation["currency"] == "AED"

    assert Decimal(
        allocation["allocated_exposure_amount"]
    ) == Decimal("125000.00")

    assert Decimal(
        allocation["outstanding_balance"]
    ) == Decimal("400000.00")

    assert report["assessment_notice"]


def test_exposure_report_rejects_cross_organization_access(
    exposure_api_client,
):
    bank_a = create_bank(
        exposure_api_client,
        "Exposure Bank A",
    )
    bank_b = create_bank(
        exposure_api_client,
        "Exposure Bank B",
    )

    headers_a = create_user_and_login(
        exposure_api_client,
        bank_a,
    )

    response = exposure_api_client.get(
        report_url(bank_b),
        headers=headers_a,
    )

    assert response.status_code == 404


def test_exposure_report_excludes_other_organizations_data(
    exposure_api_client,
):
    bank_a = create_bank(
        exposure_api_client,
        "Exposure Isolation Bank A",
    )
    bank_b = create_bank(
        exposure_api_client,
        "Exposure Isolation Bank B",
    )

    headers_a = create_user_and_login(
        exposure_api_client,
        bank_a,
    )

    collateral_a = create_collateral(
        exposure_api_client,
        bank_a,
    )
    collateral_b = create_collateral(
        exposure_api_client,
        bank_b,
    )

    create_exposure_records(
        exposure_api_client,
        bank_a,
        collateral_a,
    )
    create_exposure_records(
        exposure_api_client,
        bank_b,
        collateral_b,
    )

    response = exposure_api_client.get(
        report_url(bank_a),
        headers=headers_a,
    )

    assert response.status_code == 200, response.text

    report = response.json()

    assert report["organization_id"] == bank_a
    assert report["collateral_count"] == 1
    assert len(report["items"]) == 1

    returned_collateral_ids = {
        item["collateral_id"]
        for item in report["items"]
    }

    assert returned_collateral_ids == {collateral_a}
    assert collateral_b not in returned_collateral_ids

    assert Decimal(
        report["allocated_exposure_by_currency"]["AED"]
    ) == Decimal("125000.00")


def test_viewer_can_read_exposure_report(
    exposure_api_client,
):
    organization_id = create_bank(exposure_api_client)
    headers = create_user_and_login(
        exposure_api_client,
        organization_id,
        role="viewer",
    )

    response = exposure_api_client.get(
        report_url(organization_id),
        headers=headers,
    )

    assert response.status_code == 200, response.text
    assert response.json()["organization_id"] == organization_id


def test_exposure_report_excludes_archived_collateral(
    exposure_api_client,
):
    organization_id = create_bank(exposure_api_client)
    headers = create_user_and_login(
        exposure_api_client,
        organization_id,
    )

    create_collateral(
        exposure_api_client,
        organization_id,
        is_archived=True,
    )

    response = exposure_api_client.get(
        report_url(organization_id),
        headers=headers,
    )

    assert response.status_code == 200, response.text
    assert response.json()["collateral_count"] == 0
    assert response.json()["items"] == []


def test_exposure_report_is_read_only(
    exposure_api_client,
):
    organization_id = create_bank(exposure_api_client)
    headers = create_user_and_login(
        exposure_api_client,
        organization_id,
    )
    collateral_id = create_collateral(
        exposure_api_client,
        organization_id,
    )

    create_exposure_records(
        exposure_api_client,
        organization_id,
        collateral_id,
    )

    with Session(exposure_api_client.test_engine) as db:
        before = {
            "screenings": db.scalar(
                select(func.count()).select_from(
                    ClimateLocationScreening
                )
            ),
            "hazards": db.scalar(
                select(func.count()).select_from(
                    ClimateLocationHazardResult
                )
            ),
            "allocations": db.scalar(
                select(func.count()).select_from(
                    LoanCollateral
                )
            ),
        }

    response = exposure_api_client.get(
        report_url(organization_id),
        headers=headers,
    )

    assert response.status_code == 200, response.text

    with Session(exposure_api_client.test_engine) as db:
        after = {
            "screenings": db.scalar(
                select(func.count()).select_from(
                    ClimateLocationScreening
                )
            ),
            "hazards": db.scalar(
                select(func.count()).select_from(
                    ClimateLocationHazardResult
                )
            ),
            "allocations": db.scalar(
                select(func.count()).select_from(
                    LoanCollateral
                )
            ),
        }

    assert after == before
