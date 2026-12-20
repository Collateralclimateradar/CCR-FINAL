
"""Tests for reading climate screening policy settings."""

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
def policy_read_client():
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


def create_policy_user(client, engine, role):
    password = "Test-Climate-Policy-Read-2026!"
    email = f"{role}-{uuid.uuid4().hex}@example.com"

    with Session(engine) as db:
        organization = Organization(
            name=f"Read Policy Bank {uuid.uuid4().hex[:10]}",
            climate_screening_max_age_days=45,
        )
        db.add(organization)
        db.flush()

        organization_id = str(organization.id)

        user = User(
            organization_id=organization.id,
            email=email,
            full_name=f"Policy Read Test {role}",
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
        "Authorization": (
            f"Bearer {response.json()['access_token']}"
        )
    }

    return organization_id, headers


def policy_url(organization_id):
    return (
        f"/api/v1/organizations/{organization_id}"
        "/climate-screening-policy"
    )


@pytest.mark.parametrize(
    "role",
    ["admin", "analyst", "viewer"],
)
def test_authenticated_users_can_read_own_policy(
    policy_read_client,
    role,
):
    client, engine = policy_read_client

    organization_id, headers = create_policy_user(
        client,
        engine,
        role,
    )

    response = client.get(
        policy_url(organization_id),
        headers=headers,
    )

    assert response.status_code == 200, response.text
    assert response.json() == {
        "organization_id": organization_id,
        "max_age_days": 45,
    }


def test_read_policy_returns_null_when_not_configured(
    policy_read_client,
):
    client, engine = policy_read_client

    with Session(engine) as db:
        organization = Organization(
            name=f"Unconfigured Bank {uuid.uuid4().hex[:10]}",
            climate_screening_max_age_days=None,
        )
        db.add(organization)
        db.flush()

        organization_id = str(organization.id)

        user = User(
            organization_id=organization.id,
            email=f"admin-{uuid.uuid4().hex}@example.com",
            full_name="Policy Read Admin",
            role="admin",
            is_active=True,
            password_hash=hash_password(
                "Test-Climate-Policy-Read-2026!"
            ),
        )
        db.add(user)
        email = user.email
        db.commit()

    login = client.post(
        "/api/v1/auth/login",
        json={
            "email": email,
            "password": "Test-Climate-Policy-Read-2026!",
        },
    )
    assert login.status_code == 200, login.text

    headers = {
        "Authorization": (
            f"Bearer {login.json()['access_token']}"
        )
    }

    response = client.get(
        policy_url(organization_id),
        headers=headers,
    )

    assert response.status_code == 200, response.text
    assert response.json() == {
        "organization_id": organization_id,
        "max_age_days": None,
    }


def test_user_cannot_read_another_organization_policy(
    policy_read_client,
):
    client, engine = policy_read_client

    _, headers = create_policy_user(
        client,
        engine,
        "admin",
    )

    other_organization_id, _ = create_policy_user(
        client,
        engine,
        "admin",
    )

    response = client.get(
        policy_url(other_organization_id),
        headers=headers,
    )

    assert response.status_code == 404


def test_read_policy_requires_authentication(
    policy_read_client,
):
    client, engine = policy_read_client

    organization_id, _ = create_policy_user(
        client,
        engine,
        "admin",
    )

    response = client.get(policy_url(organization_id))

    assert response.status_code == 401
