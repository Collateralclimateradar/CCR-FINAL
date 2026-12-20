
"""Security and behavior tests for bank climate screening policy settings."""

import uuid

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
from ccr.models import Organization, User


@pytest.fixture
def policy_settings_client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)

    def override_get_db():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db

    try:
        with TestClient(app) as client:
            yield client, engine
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def create_user(
    client,
    engine,
    role,
    organization_id=None,
):
    password = "Test-Climate-Policy-2026!"
    email = f"{role}-{uuid.uuid4().hex}@example.com"

    with Session(engine) as db:
        if organization_id is None:
            organization = Organization(
                name=f"Policy Bank {uuid.uuid4().hex[:10]}",
                climate_screening_max_age_days=None,
            )
            db.add(organization)
            db.flush()
            organization_id = str(organization.id)
        else:
            organization_id = str(organization_id)
            organization = db.get(
                Organization,
                uuid.UUID(organization_id),
            )
            assert organization is not None

        user = User(
            organization_id=organization.id,
            email=email,
            full_name=f"Policy Test {role}",
            role=role,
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

    headers = {
        "Authorization": f"Bearer {response.json()['access_token']}"
    }
    return organization_id, headers


def policy_url(organization_id):
    return (
        f"/api/v1/organizations/{organization_id}"
        "/climate-screening-policy"
    )


def test_bank_admin_can_configure_screening_max_age(
    policy_settings_client,
):
    client, engine = policy_settings_client
    organization_id, headers = create_user(
        client,
        engine,
        "admin",
    )

    response = client.patch(
        policy_url(organization_id),
        json={"max_age_days": 45},
        headers=headers,
    )

    assert response.status_code == 200, response.text
    assert response.json() == {
        "organization_id": organization_id,
        "max_age_days": 45,
    }

    with Session(engine) as db:
        organization = db.get(
            Organization,
            uuid.UUID(organization_id),
        )
        assert organization.climate_screening_max_age_days == 45


def test_bank_admin_can_disable_age_based_freshness_policy(
    policy_settings_client,
):
    client, engine = policy_settings_client

    with Session(engine) as db:
        organization = Organization(
            name=f"Policy Bank {uuid.uuid4().hex[:10]}",
            climate_screening_max_age_days=30,
        )
        db.add(organization)
        db.commit()
        organization_id = str(organization.id)

    organization_id, headers = create_user(
        client,
        engine,
        "admin",
        organization_id=organization_id,
    )

    response = client.patch(
        policy_url(organization_id),
        json={"max_age_days": None},
        headers=headers,
    )

    assert response.status_code == 200, response.text
    assert response.json() == {
        "organization_id": organization_id,
        "max_age_days": None,
    }

    with Session(engine) as db:
        updated = db.get(
            Organization,
            uuid.UUID(organization_id),
        )
        assert updated.climate_screening_max_age_days is None


@pytest.mark.parametrize(
    "role",
    ["analyst", "viewer"],
)
def test_non_admin_bank_users_cannot_change_policy(
    policy_settings_client,
    role,
):
    client, engine = policy_settings_client
    organization_id, headers = create_user(
        client,
        engine,
        role,
    )

    response = client.patch(
        policy_url(organization_id),
        json={"max_age_days": 60},
        headers=headers,
    )

    assert response.status_code == 403


def test_user_cannot_change_another_organization_policy(
    policy_settings_client,
):
    client, engine = policy_settings_client

    _, headers = create_user(
        client,
        engine,
        "admin",
    )

    other_organization_id, _ = create_user(
        client,
        engine,
        "admin",
    )

    response = client.patch(
        policy_url(other_organization_id),
        json={"max_age_days": 60},
        headers=headers,
    )

    assert response.status_code == 404

    with Session(engine) as db:
        other_organization = db.get(
            Organization,
            uuid.UUID(other_organization_id),
        )
        assert other_organization.climate_screening_max_age_days is None


def test_policy_update_requires_authentication(
    policy_settings_client,
):
    client, engine = policy_settings_client
    organization_id, _ = create_user(
        client,
        engine,
        "admin",
    )

    response = client.patch(
        policy_url(organization_id),
        json={"max_age_days": 45},
    )

    assert response.status_code == 401


@pytest.mark.parametrize(
    "invalid_value",
    [0, -1, -30],
)
def test_policy_rejects_non_positive_max_age(
    policy_settings_client,
    invalid_value,
):
    client, engine = policy_settings_client
    organization_id, headers = create_user(
        client,
        engine,
        "admin",
    )

    response = client.patch(
        policy_url(organization_id),
        json={"max_age_days": invalid_value},
        headers=headers,
    )

    assert response.status_code == 422

    with Session(engine) as db:
        organization = db.get(
            Organization,
            uuid.UUID(organization_id),
        )
        assert organization.climate_screening_max_age_days is None


def test_policy_rejects_boolean_max_age(
    policy_settings_client,
):
    client, engine = policy_settings_client
    organization_id, headers = create_user(
        client,
        engine,
        "admin",
    )

    response = client.patch(
        policy_url(organization_id),
        json={"max_age_days": True},
        headers=headers,
    )

    assert response.status_code == 422


def test_policy_rejects_unknown_request_fields(
    policy_settings_client,
):
    client, engine = policy_settings_client
    organization_id, headers = create_user(
        client,
        engine,
        "admin",
    )

    response = client.patch(
        policy_url(organization_id),
        json={
            "max_age_days": 45,
            "organization_id": str(uuid.uuid4()),
        },
        headers=headers,
    )

    assert response.status_code == 422
