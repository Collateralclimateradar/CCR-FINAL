"""Role-based access tests for climate location screening."""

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


class FakeClimateProvider:
    """Deterministic provider for role access tests."""

    name = "test-climate-provider"

    def __init__(self):
        self.calls = []

    def assess_location(self, *, latitude, longitude, hazards):
        self.calls.append(
            {
                "latitude": latitude,
                "longitude": longitude,
                "hazards": hazards,
            }
        )

        return [
            ClimateHazardResult(
                source=self.name,
                hazard=ClimateHazard.FLOOD,
                level=HazardLevel.HIGH,
                retrieved_at=datetime(
                    2026, 1, 15, tzinfo=timezone.utc
                ),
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
def role_client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)

    def override_db():
        with Session(engine) as session:
            yield session

    provider = FakeClimateProvider()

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
            name=f"Role Test Bank {uuid.uuid4().hex[:8]}"
        )
        db.add(organization)
        db.commit()
        db.refresh(organization)
        return str(organization.id)


def create_user(client, organization_id, role):
    password = "Test-Password-2026!"
    email = f"{role}-{uuid.uuid4().hex}@example.com"

    with Session(client.test_engine) as db:
        user = User(
            organization_id=uuid.UUID(organization_id),
            email=email,
            full_name=f"Climate Screening {role}",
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


def create_collateral(client, organization_id):
    with Session(client.test_engine) as db:
        collateral = Collateral(
            organization_id=uuid.UUID(organization_id),
            external_ref=f"ROLE-{uuid.uuid4().hex[:12]}",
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


def collateral_base_url(organization_id, collateral_id):
    return (
        f"/api/v1/organizations/{organization_id}"
        f"/collaterals/{collateral_id}"
    )


def screening_url(organization_id, collateral_id):
    return (
        collateral_base_url(organization_id, collateral_id)
        + "/climate-location-screening"
    )


def history_url(organization_id, collateral_id):
    return (
        collateral_base_url(organization_id, collateral_id)
        + "/climate-location-screenings"
    )


def status_url(organization_id, collateral_id):
    return (
        collateral_base_url(organization_id, collateral_id)
        + "/climate-location-screening-status"
    )


@pytest.mark.parametrize(
    "role",
    ["admin", "analyst", "platform_admin"],
)
def test_authorized_roles_can_start_screening(role_client, role):
    organization_id = create_bank(role_client)
    headers = create_user(role_client, organization_id, role)
    collateral_id = create_collateral(
        role_client, organization_id
    )

    response = role_client.post(
        screening_url(organization_id, collateral_id),
        headers=headers,
        json={"hazards": ["flood"]},
    )

    assert response.status_code == 200, response.text
    assert len(response.json()["results"]) == 1
    assert len(role_client.test_provider.calls) == 1

    with Session(role_client.test_engine) as db:
        screenings = db.scalars(
            select(ClimateLocationScreening).where(
                ClimateLocationScreening.organization_id
                == uuid.UUID(organization_id)
            )
        ).all()

        assert len(screenings) == 1


def test_viewer_cannot_start_screening(role_client):
    organization_id = create_bank(role_client)
    headers = create_user(
        role_client, organization_id, "viewer"
    )
    collateral_id = create_collateral(
        role_client, organization_id
    )

    response = role_client.post(
        screening_url(organization_id, collateral_id),
        headers=headers,
        json={"hazards": ["flood"]},
    )

    assert response.status_code == 403
    assert role_client.test_provider.calls == []

    with Session(role_client.test_engine) as db:
        screenings = db.scalars(
            select(ClimateLocationScreening).where(
                ClimateLocationScreening.organization_id
                == uuid.UUID(organization_id)
            )
        ).all()

        assert screenings == []


def test_viewer_can_read_screening_history_and_status(role_client):
    organization_id = create_bank(role_client)
    admin_headers = create_user(
        role_client, organization_id, "admin"
    )
    viewer_headers = create_user(
        role_client, organization_id, "viewer"
    )
    collateral_id = create_collateral(
        role_client, organization_id
    )

    screening_response = role_client.post(
        screening_url(organization_id, collateral_id),
        headers=admin_headers,
        json={"hazards": ["flood"]},
    )

    assert screening_response.status_code == 200
    assert len(role_client.test_provider.calls) == 1

    history_response = role_client.get(
        history_url(organization_id, collateral_id),
        headers=viewer_headers,
    )

    assert history_response.status_code == 200
    history = history_response.json()
    assert history["total"] == 1
    assert len(history["items"]) == 1
    assert history["items"][0]["results"][0]["hazard"] == "flood"

    status_response = role_client.get(
        status_url(organization_id, collateral_id),
        headers=viewer_headers,
    )

    assert status_response.status_code == 200
    status = status_response.json()
    assert status["has_screening"] is True
    # Only flood was screened, so the screening is still incomplete.
    assert status["needs_screening"] is True
    assert len(status["latest_results"]) == 1
    assert status["latest_results"][0]["hazard"] == "flood"

    # Reading saved data must not call the provider again.
    assert len(role_client.test_provider.calls) == 1


def test_platform_admin_cannot_screen_another_organizations_collateral(
    role_client,
):
    own_organization_id = create_bank(role_client)
    other_organization_id = create_bank(role_client)

    headers = create_user(
        role_client,
        own_organization_id,
        "platform_admin",
    )

    other_collateral_id = create_collateral(
        role_client,
        other_organization_id,
    )

    response = role_client.post(
        screening_url(
            other_organization_id,
            other_collateral_id,
        ),
        headers=headers,
        json={"hazards": ["flood"]},
    )

    assert response.status_code == 404
    assert role_client.test_provider.calls == []

    with Session(role_client.test_engine) as db:
        screenings = db.scalars(
            select(ClimateLocationScreening).where(
                ClimateLocationScreening.organization_id
                == uuid.UUID(other_organization_id)
            )
        ).all()

        assert screenings == []
