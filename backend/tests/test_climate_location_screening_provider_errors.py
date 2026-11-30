
"""Tests for climate provider failures at the screening API boundary."""

import uuid
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from sqlalchemy import create_engine

from ccr.api.v1.climate_location_screening import (
    get_climate_data_provider,
)
from ccr.core.security import hash_password
from ccr.db.base import Base
from ccr.db.session import get_db
from ccr.main import app
from ccr.models import (
    AuditLog,
    ClimateLocationHazardResult,
    ClimateLocationScreening,
    Collateral,
    Organization,
    User,
)
from ccr.services.climate_data_provider import (
    ClimateDataUnavailableError,
    ClimateDataValidationError,
)


class FailingClimateProvider:
    """Provider double that raises a configured failure."""

    name = "failing-test-provider"

    def __init__(self, error):
        self.error = error
        self.calls = 0

    def assess_location(self, *, latitude, longitude, hazards):
        self.calls += 1
        raise self.error


@pytest.fixture
def failing_screening_client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)

    def override_db():
        with Session(engine) as session:
            yield session

    provider = FailingClimateProvider(
        ClimateDataUnavailableError("Provider unavailable.")
    )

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


def create_screening_context(client):
    """Create an organization, authenticated user, and collateral."""

    password = "Test-Password-2026!"
    email = f"provider-error-{uuid.uuid4().hex}@example.com"

    with Session(client.test_engine) as db:
        organization = Organization(
            name="Provider Error Test Bank"
        )
        db.add(organization)
        db.flush()

        user = User(
            organization_id=organization.id,
            email=email,
            full_name="Provider Error Test User",
            role="admin",
            is_active=True,
            password_hash=hash_password(password),
        )
        db.add(user)

        collateral = Collateral(
            organization_id=organization.id,
            external_ref=f"PROVIDER-{uuid.uuid4().hex[:12]}",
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

        organization_id = str(organization.id)
        collateral_id = str(collateral.id)

    login = client.post(
        "/api/v1/auth/login",
        json={
            "email": email,
            "password": password,
        },
    )
    assert login.status_code == 200, login.text

    headers = {
        "Authorization": f"Bearer {login.json()['access_token']}"
    }

    url = (
        f"/api/v1/organizations/{organization_id}"
        f"/collaterals/{collateral_id}"
        "/climate-location-screening"
    )

    return organization_id, collateral_id, headers, url


@pytest.mark.parametrize(
    ("provider_error", "expected_status"),
    [
        (
            ClimateDataUnavailableError(
                "Provider connection timed out."
            ),
            503,
        ),
        (
            ClimateDataValidationError(
                "Provider response was malformed."
            ),
            502,
        ),
    ],
)
def test_provider_failures_return_safe_http_errors_without_persistence(
    failing_screening_client,
    provider_error,
    expected_status,
):
    client = failing_screening_client
    client.test_provider.error = provider_error

    organization_id, collateral_id, headers, url = (
        create_screening_context(client)
    )

    response = client.post(
        url,
        headers=headers,
        json={"hazards": ["flood"]},
    )

    assert response.status_code == expected_status

    if expected_status == 503:
        assert response.json()["detail"] == (
            "Climate data is temporarily unavailable."
        )
    else:
        assert response.json()["detail"] == (
            "The climate data provider returned invalid data."
        )

    assert client.test_provider.calls == 1

    with Session(client.test_engine) as db:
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

        audit_events = db.scalars(
            select(AuditLog).where(
                AuditLog.organization_id
                == uuid.UUID(organization_id),
                AuditLog.action
                == "collateral.climate_location_screened",
                AuditLog.entity_id == uuid.UUID(collateral_id),
            )
        ).all()

        assert screenings == []
        assert results == []
        assert audit_events == []
