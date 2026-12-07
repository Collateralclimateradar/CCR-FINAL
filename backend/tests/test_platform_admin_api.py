
"""Security tests for the internal CCR platform administrator API."""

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
def platform_admin_client():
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


def create_authenticated_user(client, engine, role):
    password = "Test-Platform-Admin-2026!"
    email = f"{role}-{uuid.uuid4().hex}@example.com"

    with Session(engine) as db:
        organization = Organization(
            name=f"CCR Test Organization {uuid.uuid4().hex[:8]}"
        )
        db.add(organization)
        db.flush()

        user = User(
            organization_id=organization.id,
            email=email,
            full_name=f"Test {role}",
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

    return {
        "Authorization": f"Bearer {response.json()['access_token']}"
    }


def test_platform_admin_can_access_internal_admin_endpoint(
    platform_admin_client,
):
    client, engine = platform_admin_client

    headers = create_authenticated_user(
        client,
        engine,
        "platform_admin",
    )

    response = client.get(
        "/api/v1/platform-admin/me",
        headers=headers,
    )

    assert response.status_code == 200, response.text
    assert response.json()["role"] == "platform_admin"
    assert response.json()["email"].endswith("@example.com")


@pytest.mark.parametrize(
    "role",
    ["admin", "analyst", "viewer"],
)
def test_bank_users_cannot_access_internal_admin_endpoint(
    platform_admin_client,
    role,
):
    client, engine = platform_admin_client

    headers = create_authenticated_user(
        client,
        engine,
        role,
    )

    response = client.get(
        "/api/v1/platform-admin/me",
        headers=headers,
    )

    assert response.status_code == 403


def test_internal_admin_endpoint_requires_authentication(
    platform_admin_client,
):
    client, _ = platform_admin_client

    response = client.get("/api/v1/platform-admin/me")

    assert response.status_code == 401
