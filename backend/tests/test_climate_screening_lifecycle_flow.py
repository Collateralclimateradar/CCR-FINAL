
"""End-to-end tests for the collateral climate screening lifecycle."""

import uuid
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import ccr.models  # noqa: F401
from ccr.api.v1.climate_location_screening import (
    get_climate_data_provider,
)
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
from ccr.services.climate_data_provider import (
    ClimateHazard,
    ClimateHazardResult,
    HazardLevel,
)


class LifecycleFakeProvider:
    """Return deterministic results while recording requested coordinates."""

    name = "lifecycle-test-provider"

    def __init__(self):
        self.calls = []

    def assess_location(self, *, latitude, longitude, hazards):
        self.calls.append({
            "latitude": latitude,
            "longitude": longitude,
            "hazards": hazards,
        })

        return [
            ClimateHazardResult(
                source=self.name,
                hazard=ClimateHazard.FLOOD,
                level=HazardLevel.HIGH,
                retrieved_at=datetime.now(timezone.utc),
                latitude=latitude,
                longitude=longitude,
                raw_category="High",
                reference_url="https://example.com/climate-source",
                assessment_scope="administrative_area",
                administrative_area="Dubai",
                administrative_level="admin1",
            )
        ]


@pytest.fixture
def lifecycle_client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)

    def override_db():
        with Session(engine) as session:
            yield session

    provider = LifecycleFakeProvider()

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_climate_data_provider] = (
        lambda: provider
    )

    client = TestClient(app)
    client.test_engine = engine
    client.test_provider = provider

    yield client

    app.dependency_overrides.clear()
    engine.dispose()


def create_bank(client):
    with Session(client.test_engine) as db:
        organization = Organization(
            name=f"Lifecycle Bank {uuid.uuid4().hex[:8]}"
        )
        db.add(organization)
        db.commit()
        db.refresh(organization)
        return str(organization.id)


def create_user(client, organization_id):
    password = "Test-Password-2026!"
    email = f"lifecycle-{uuid.uuid4().hex}@example.com"

    with Session(client.test_engine) as db:
        user = User(
            organization_id=uuid.UUID(organization_id),
            email=email,
            full_name="Lifecycle Test User",
            role="admin",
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


def create_collateral(client, organization_id):
    with Session(client.test_engine) as db:
        collateral = Collateral(
            organization_id=uuid.UUID(organization_id),
            external_ref=f"LIFECYCLE-{uuid.uuid4().hex[:12]}",
            property_type="villa",
            country_code="AE",
            region="Dubai",
            city="Dubai",
            latitude=Decimal("25.204800"),
            longitude=Decimal("55.270800"),
            is_synthetic=False,
        )
        db.add(collateral)
        db.commit()
        db.refresh(collateral)
        return str(collateral.id)


def collateral_url(organization_id, collateral_id):
    return (
        f"/api/v1/organizations/{organization_id}"
        f"/collaterals/{collateral_id}"
    )


def screening_url(organization_id, collateral_id):
    return (
        collateral_url(organization_id, collateral_id)
        + "/climate-location-screening"
    )


def status_url(organization_id, collateral_id):
    return (
        collateral_url(organization_id, collateral_id)
        + "/climate-location-screening-status"
    )


def history_url(organization_id, collateral_id):
    return (
        collateral_url(organization_id, collateral_id)
        + "/climate-location-screenings"
    )


def test_complete_screening_lifecycle_after_location_update(
    lifecycle_client,
):
    organization_id = create_bank(lifecycle_client)
    headers = create_user(lifecycle_client, organization_id)
    collateral_id = create_collateral(
        lifecycle_client,
        organization_id,
    )

    # Step 1: Perform the initial screening at the original location.
    first_screening_response = lifecycle_client.post(
        screening_url(organization_id, collateral_id),
        headers=headers,
        json={"hazards": ["flood"]},
    )

    assert first_screening_response.status_code == 200, (
        first_screening_response.text
    )

    first_screening = first_screening_response.json()

    assert first_screening["screening_id"]
    assert first_screening["collateral_id"] == collateral_id
    assert len(first_screening["results"]) == 1

    assert lifecycle_client.test_provider.calls[0]["latitude"] == (
        pytest.approx(25.2048)
    )
    assert lifecycle_client.test_provider.calls[0]["longitude"] == (
        pytest.approx(55.2708)
    )

    # Step 2: Change the collateral coordinates through the real API.
    update_response = lifecycle_client.patch(
        collateral_url(organization_id, collateral_id),
        headers=headers,
        json={
            "latitude": 25.300000,
            "longitude": 55.400000,
        },
    )

    assert update_response.status_code == 200, update_response.text

    updated_collateral = update_response.json()

    assert updated_collateral["latitude"] == "25.300000"
    assert updated_collateral["longitude"] == "55.400000"

    # Step 3: The old screening must no longer match the current location.
    pending_status_response = lifecycle_client.get(
        status_url(organization_id, collateral_id),
        headers=headers,
    )

    assert pending_status_response.status_code == 200
    pending_status = pending_status_response.json()

    assert pending_status["has_screening"] is True
    assert pending_status["location_available"] is True
    assert pending_status["location_changed_since_last_screening"] is True
    assert pending_status["needs_screening"] is True

    # Step 4: Perform a new screening at the updated location.
    second_screening_response = lifecycle_client.post(
        screening_url(organization_id, collateral_id),
        headers=headers,
        json={"hazards": ["flood"]},
    )

    assert second_screening_response.status_code == 200, (
        second_screening_response.text
    )

    second_screening = second_screening_response.json()

    assert second_screening["screening_id"]
    assert second_screening["screening_id"] != (
        first_screening["screening_id"]
    )
    assert second_screening["collateral_id"] == collateral_id
    assert len(second_screening["results"]) == 1

    # The provider must have been called once for each location.
    assert len(lifecycle_client.test_provider.calls) == 2

    second_call = lifecycle_client.test_provider.calls[1]

    assert second_call["latitude"] == pytest.approx(25.3)
    assert second_call["longitude"] == pytest.approx(55.4)

    # Step 5: The latest screening now matches the current coordinates.
    completed_status_response = lifecycle_client.get(
        status_url(organization_id, collateral_id),
        headers=headers,
    )

    assert completed_status_response.status_code == 200
    completed_status = completed_status_response.json()

    assert completed_status["has_screening"] is True
    assert completed_status["location_available"] is True
    assert completed_status["location_changed_since_last_screening"] is False
    assert completed_status["needs_screening"] is False

    assert completed_status["last_screened_latitude"] == pytest.approx(
        25.3
    )
    assert completed_status["last_screened_longitude"] == pytest.approx(
        55.4
    )

    assert len(completed_status["latest_results"]) == 1
    assert completed_status["latest_results"][0]["level"] == "high"
    assert completed_status["latest_results"][0]["latitude"] == (
        pytest.approx(25.3)
    )
    assert completed_status["latest_results"][0]["longitude"] == (
        pytest.approx(55.4)
    )

    # Step 6: Both screenings must remain available in history.
    history_response = lifecycle_client.get(
        history_url(organization_id, collateral_id),
        headers=headers,
    )

    assert history_response.status_code == 200, history_response.text

    history = history_response.json()

    assert history["total"] == 2
    assert len(history["items"]) == 2

    # History is ordered newest first.
    newest = history["items"][0]
    oldest = history["items"][1]

    assert newest["screening_id"] == second_screening["screening_id"]
    assert newest["latitude"] == pytest.approx(25.3)
    assert newest["longitude"] == pytest.approx(55.4)

    assert oldest["screening_id"] == first_screening["screening_id"]
    assert oldest["latitude"] == pytest.approx(25.2048)
    assert oldest["longitude"] == pytest.approx(55.2708)

    # Step 7: Verify both screenings and their hazard results were persisted.
    with Session(lifecycle_client.test_engine) as db:
        screenings = db.scalars(
            select(ClimateLocationScreening).where(
                ClimateLocationScreening.organization_id
                == uuid.UUID(organization_id),
                ClimateLocationScreening.collateral_id
                == uuid.UUID(collateral_id),
            )
        ).all()

        results = db.scalars(
            select(ClimateLocationHazardResult).where(
                ClimateLocationHazardResult.organization_id
                == uuid.UUID(organization_id),
                ClimateLocationHazardResult.collateral_id
                == uuid.UUID(collateral_id),
            )
        ).all()

        assert len(screenings) == 2
        assert len(results) == 2

        assert {
            str(screening.id) for screening in screenings
        } == {
            first_screening["screening_id"],
            second_screening["screening_id"],
        }
