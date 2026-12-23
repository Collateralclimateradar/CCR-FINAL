
"""API integration tests for organization-specific screening freshness."""

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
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
def policy_client():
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


def create_policy_bank(client, max_age_days=30):
    with Session(client.test_engine) as db:
        organization = Organization(
            name=f"Policy Bank {uuid.uuid4().hex[:8]}",
            climate_screening_max_age_days=max_age_days,
        )
        db.add(organization)
        db.commit()
        db.refresh(organization)
        return str(organization.id)


def create_policy_user(client, organization_id):
    password = "Test-Password-2026!"
    email = f"policy-{uuid.uuid4().hex}@example.com"

    with Session(client.test_engine) as db:
        user = User(
            organization_id=uuid.UUID(organization_id),
            email=email,
            full_name="Climate Policy Test User",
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


def create_policy_collateral(client, organization_id):
    with Session(client.test_engine) as db:
        collateral = Collateral(
            organization_id=uuid.UUID(organization_id),
            external_ref=f"POLICY-{uuid.uuid4().hex[:12]}",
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


def create_policy_screening(
    client,
    organization_id,
    collateral_id,
    age_days,
):
    screened_at = (
        datetime.now(timezone.utc)
        - timedelta(days=age_days)
    )

    with Session(client.test_engine) as db:
        screening = ClimateLocationScreening(
            organization_id=uuid.UUID(organization_id),
            collateral_id=uuid.UUID(collateral_id),
            latitude=Decimal("25.204800"),
            longitude=Decimal("55.270800"),
            screened_at=screened_at,
            retrieved_at=screened_at,
            is_synthetic=False,
        )
        db.add(screening)
        db.flush()

        # Cover every required hazard, so that only the age policy decides.
        for hazard in ("flood", "coastal", "extreme_heat"):
            db.add(
                ClimateLocationHazardResult(
                    organization_id=screening.organization_id,
                    collateral_id=screening.collateral_id,
                    screening_id=screening.id,
                    hazard=hazard,
                    level="low",
                    source="test",
                    retrieved_at=screened_at,
                    latitude=screening.latitude,
                    longitude=screening.longitude,
                )
            )

        db.commit()


def get_status(client, organization_id, collateral_id, headers):
    url = (
        f"/api/v1/organizations/{organization_id}"
        f"/collaterals/{collateral_id}"
        "/climate-location-screening-status"
    )
    return client.get(url, headers=headers)


@pytest.mark.parametrize(
    (
        "screening_age_days",
        "expected_freshness",
        "expected_needs_screening",
    ),
    [
        (31, "stale", True),
        (29, "fresh", False),
        (5, "fresh", False),
    ],
)
def test_status_uses_organization_screening_age_policy(
    policy_client,
    screening_age_days,
    expected_freshness,
    expected_needs_screening,
):
    organization_id = create_policy_bank(
        policy_client,
        max_age_days=30,
    )
    headers = create_policy_user(
        policy_client,
        organization_id,
    )
    collateral_id = create_policy_collateral(
        policy_client,
        organization_id,
    )

    create_policy_screening(
        policy_client,
        organization_id,
        collateral_id,
        age_days=screening_age_days,
    )

    response = get_status(
        policy_client,
        organization_id,
        collateral_id,
        headers,
    )

    assert response.status_code == 200, response.text
    data = response.json()

    assert data["freshness_status"] == expected_freshness
    assert data["needs_screening"] is expected_needs_screening
    assert data["screening_age_days"] == screening_age_days


def test_status_without_organization_policy_remains_unknown(
    policy_client,
):
    organization_id = create_policy_bank(
        policy_client,
        max_age_days=None,
    )
    headers = create_policy_user(
        policy_client,
        organization_id,
    )
    collateral_id = create_policy_collateral(
        policy_client,
        organization_id,
    )

    create_policy_screening(
        policy_client,
        organization_id,
        collateral_id,
        age_days=90,
    )

    response = get_status(
        policy_client,
        organization_id,
        collateral_id,
        headers,
    )

    assert response.status_code == 200, response.text
    data = response.json()

    assert data["freshness_status"] == "unknown"
    assert data["needs_screening"] is False
    assert data["screening_age_days"] == 90
