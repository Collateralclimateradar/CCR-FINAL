
"""Integration tests for climate location screening status API."""

import uuid
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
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
    Organization,
    User,
)


@pytest.fixture
def status_client():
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


def create_bank(client, name="Screening Status Test Bank"):
    with Session(client.test_engine) as db:
        organization = Organization(name=name)
        db.add(organization)
        db.commit()
        db.refresh(organization)
        return str(organization.id)


def create_user(client, organization_id):
    password = "Test-Password-2026!"
    email = f"status-{uuid.uuid4().hex}@example.com"

    with Session(client.test_engine) as db:
        user = User(
            organization_id=uuid.UUID(organization_id),
            email=email,
            full_name="Screening Status Test User",
            role="admin",
            is_active=True,
            password_hash=hash_password(password),
        )
        db.add(user)
        db.commit()

    response = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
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
    latitude=Decimal("25.204800"),
    longitude=Decimal("55.270800"),
):
    with Session(client.test_engine) as db:
        collateral = Collateral(
            organization_id=uuid.UUID(organization_id),
            external_ref=f"STATUS-{uuid.uuid4().hex[:12]}",
            property_type="villa",
            country_code="AE",
            region="Dubai",
            city="Dubai",
            latitude=latitude,
            longitude=longitude,
            is_synthetic=False,
        )
        db.add(collateral)
        db.commit()
        db.refresh(collateral)
        return str(collateral.id)


def status_url(organization_id, collateral_id):
    return (
        f"/api/v1/organizations/{organization_id}"
        f"/collaterals/{collateral_id}"
        "/climate-location-screening-status"
    )


def collateral_url(organization_id, collateral_id):
    return (
        f"/api/v1/organizations/{organization_id}"
        f"/collaterals/{collateral_id}"
    )


def create_saved_screening(
    client,
    organization_id,
    collateral_id,
    latitude=Decimal("25.204800"),
    longitude=Decimal("55.270800"),
):
    screened_at = datetime(
        2026, 2, 10, 12, 0, tzinfo=timezone.utc
    )

    with Session(client.test_engine) as db:
        screening = ClimateLocationScreening(
            organization_id=uuid.UUID(organization_id),
            collateral_id=uuid.UUID(collateral_id),
            latitude=latitude,
            longitude=longitude,
            screened_at=screened_at,
            retrieved_at=screened_at,
            is_synthetic=False,
        )
        db.add(screening)
        db.flush()

        result = ClimateLocationHazardResult(
            organization_id=uuid.UUID(organization_id),
            collateral_id=uuid.UUID(collateral_id),
            screening_id=screening.id,
            hazard="flood",
            level="high",
            source="test-climate-provider",
            retrieved_at=screened_at,
            latitude=latitude,
            longitude=longitude,
            raw_category="High",
            reference_url="https://example.com/climate-source",
            assessment_scope="administrative_area",
            administrative_area="Dubai",
            administrative_level="admin1",
        )
        db.add(result)
        db.commit()
        db.refresh(screening)

        return str(screening.id)


def test_status_requires_authentication(status_client):
    organization_id = create_bank(status_client)
    collateral_id = create_collateral(
        status_client, organization_id
    )

    response = status_client.get(
        status_url(organization_id, collateral_id)
    )

    assert response.status_code == 401


def test_status_without_previous_screening_requires_screening(
    status_client,
):
    organization_id = create_bank(status_client)
    headers = create_user(status_client, organization_id)
    collateral_id = create_collateral(
        status_client, organization_id
    )

    response = status_client.get(
        status_url(organization_id, collateral_id),
        headers=headers,
    )

    assert response.status_code == 200, response.text
    data = response.json()

    assert data["collateral_id"] == collateral_id
    assert data["has_screening"] is False
    assert data["location_available"] is True
    assert data["location_changed_since_last_screening"] is False
    assert data["needs_screening"] is True
    assert data["last_screened_at"] is None
    assert data["last_screened_latitude"] is None
    assert data["last_screened_longitude"] is None
    assert data["latest_results"] == []


def test_status_returns_latest_saved_results_without_provider_call(
    status_client,
):
    organization_id = create_bank(status_client)
    headers = create_user(status_client, organization_id)
    collateral_id = create_collateral(
        status_client, organization_id
    )

    screening_id = create_saved_screening(
        status_client, organization_id, collateral_id
    )

    response = status_client.get(
        status_url(organization_id, collateral_id),
        headers=headers,
    )

    assert response.status_code == 200, response.text
    data = response.json()

    assert data["has_screening"] is True
    assert data["location_available"] is True
    assert data["location_changed_since_last_screening"] is False
    assert data["needs_screening"] is True
    assert data["last_screened_latitude"] == 25.2048
    assert data["last_screened_longitude"] == 55.2708
    assert data["last_screened_at"] is not None

    assert len(data["latest_results"]) == 1
    result = data["latest_results"][0]

    assert result["hazard"] == "flood"
    assert result["level"] == "high"
    assert result["source"] == "test-climate-provider"
    assert result["assessment_scope"] == "administrative_area"
    assert result["administrative_area"] == "Dubai"
    assert result["administrative_level"] == "admin1"

    with Session(status_client.test_engine) as db:
        saved = db.execute(
            select(ClimateLocationScreening).where(
                ClimateLocationScreening.id
                == uuid.UUID(screening_id)
            )
        ).scalar_one()

        assert saved.collateral_id == uuid.UUID(collateral_id)


def test_status_is_complete_only_when_all_required_hazards_exist(
    status_client,
):
    organization_id = create_bank(status_client)
    headers = create_user(status_client, organization_id)
    collateral_id = create_collateral(
        status_client, organization_id
    )
    screening_id = create_saved_screening(
        status_client, organization_id, collateral_id
    )

    with Session(status_client.test_engine) as db:
        screening = db.get(
            ClimateLocationScreening,
            uuid.UUID(screening_id),
        )
        for hazard in ("coastal", "extreme_heat"):
            db.add(
                ClimateLocationHazardResult(
                    organization_id=uuid.UUID(organization_id),
                    collateral_id=uuid.UUID(collateral_id),
                    screening_id=screening.id,
                    hazard=hazard,
                    level="moderate",
                    source="test-climate-provider",
                    retrieved_at=screening.screened_at,
                    latitude=screening.latitude,
                    longitude=screening.longitude,
                    raw_category="Moderate",
                    reference_url="https://example.com/climate-source",
                    assessment_scope="administrative_area",
                    administrative_area="Dubai",
                    administrative_level="admin1",
                )
            )
        db.commit()

    response = status_client.get(
        status_url(organization_id, collateral_id),
        headers=headers,
    )

    assert response.status_code == 200, response.text
    data = response.json()
    assert data["needs_screening"] is False
    assert {item["hazard"] for item in data["latest_results"]} == {
        "flood",
        "coastal",
        "extreme_heat",
    }


def test_status_detects_changed_collateral_coordinates(status_client):
    organization_id = create_bank(status_client)
    headers = create_user(status_client, organization_id)
    collateral_id = create_collateral(
        status_client,
        organization_id,
        latitude=Decimal("25.300000"),
        longitude=Decimal("55.270800"),
    )

    create_saved_screening(
        status_client,
        organization_id,
        collateral_id,
        latitude=Decimal("25.204800"),
        longitude=Decimal("55.270800"),
    )

    response = status_client.get(
        status_url(organization_id, collateral_id),
        headers=headers,
    )

    assert response.status_code == 200, response.text
    data = response.json()

    assert data["has_screening"] is True
    assert data["location_available"] is True
    assert data["location_changed_since_last_screening"] is True
    assert data["needs_screening"] is True

    # The previous result remains available as historical context.
    assert len(data["latest_results"]) == 1
    assert data["latest_results"][0]["level"] == "high"


def test_location_update_via_api_requires_new_screening(status_client):
    organization_id = create_bank(status_client)
    headers = create_user(status_client, organization_id)
    collateral_id = create_collateral(
        status_client,
        organization_id,
        latitude=Decimal("25.204800"),
        longitude=Decimal("55.270800"),
    )

    create_saved_screening(
        status_client,
        organization_id,
        collateral_id,
        latitude=Decimal("25.204800"),
        longitude=Decimal("55.270800"),
    )

    update_response = status_client.patch(
        collateral_url(organization_id, collateral_id),
        headers=headers,
        json={
            "latitude": 25.300000,
            "longitude": 55.400000,
        },
    )

    assert update_response.status_code == 200, update_response.text
    updated = update_response.json()

    # Decimal coordinates are serialized as strings in the API response.
    assert updated["latitude"] == "25.300000"
    assert updated["longitude"] == "55.400000"

    status_response = status_client.get(
        status_url(organization_id, collateral_id),
        headers=headers,
    )

    assert status_response.status_code == 200, status_response.text
    data = status_response.json()

    assert data["has_screening"] is True
    assert data["location_available"] is True
    assert data["location_changed_since_last_screening"] is True
    assert data["needs_screening"] is True

    # The previous screening remains stored as historical context.
    assert len(data["latest_results"]) == 1
    assert data["latest_results"][0]["level"] == "high"


def test_status_does_not_expose_another_banks_collateral(
    status_client,
):
    bank_a = create_bank(status_client, "Status Bank A")
    bank_b = create_bank(status_client, "Status Bank B")
    headers_a = create_user(status_client, bank_a)

    collateral_b = create_collateral(status_client, bank_b)

    response = status_client.get(
        status_url(bank_b, collateral_b),
        headers=headers_a,
    )

    assert response.status_code == 404


def test_status_unknown_collateral_returns_404(status_client):
    organization_id = create_bank(status_client)
    headers = create_user(status_client, organization_id)

    response = status_client.get(
        status_url(organization_id, str(uuid.uuid4())),
        headers=headers,
    )

    assert response.status_code == 404


def test_status_archived_collateral_returns_404(status_client):
    organization_id = create_bank(status_client)
    headers = create_user(status_client, organization_id)
    collateral_id = create_collateral(
        status_client, organization_id
    )

    with Session(status_client.test_engine) as db:
        collateral = db.execute(
            select(Collateral).where(
                Collateral.id == uuid.UUID(collateral_id)
            )
        ).scalar_one()

        collateral.is_archived = True
        db.commit()

    response = status_client.get(
        status_url(organization_id, collateral_id),
        headers=headers,
    )

    assert response.status_code == 404
