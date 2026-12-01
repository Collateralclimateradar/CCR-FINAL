
"""Role and tenant-isolation tests for collateral CSV imports."""

import uuid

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
from ccr.models import AuditLog, Collateral, Organization, User


CSV_CONTENT = (
    b"external_ref,property_type,is_synthetic\n"
    b"ROLE-CSV-001,villa,true\n"
)


@pytest.fixture
def csv_role_client():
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


def create_organization(engine, label):
    with Session(engine) as db:
        organization = Organization(
            name=f"{label} {uuid.uuid4().hex[:8]}"
        )
        db.add(organization)
        db.commit()
        db.refresh(organization)
        return str(organization.id)


def create_user(client, engine, organization_id, role):
    password = "Test-Password-2026!"
    email = f"{role}-{uuid.uuid4().hex}@example.com"

    with Session(engine) as db:
        user = User(
            organization_id=uuid.UUID(organization_id),
            email=email,
            full_name=f"CSV Role Test {role}",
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


def preview_url(organization_id):
    return (
        f"/api/v1/organizations/{organization_id}"
        "/collaterals/import/preview"
    )


def import_url(organization_id):
    return (
        f"/api/v1/organizations/{organization_id}"
        "/collaterals/import"
    )


def upload_csv(client, url, headers):
    return client.post(
        url,
        files={
            "file": (
                "collaterals.csv",
                CSV_CONTENT,
                "text/csv",
            )
        },
        headers=headers,
    )


def count_collaterals(engine, organization_id=None):
    with Session(engine) as db:
        statement = select(func.count()).select_from(Collateral)

        if organization_id is not None:
            statement = statement.where(
                Collateral.organization_id
                == uuid.UUID(organization_id)
            )

        return db.scalar(statement)


def count_import_audits(engine, organization_id):
    with Session(engine) as db:
        return db.scalar(
            select(func.count()).select_from(AuditLog).where(
                AuditLog.organization_id
                == uuid.UUID(organization_id),
                AuditLog.action == "collateral.imported",
            )
        )


@pytest.mark.parametrize("role", ["admin", "analyst"])
def test_admin_and_analyst_can_preview_and_import_csv(
    csv_role_client,
    role,
):
    client, engine = csv_role_client

    organization_id = create_organization(
        engine,
        f"{role} CSV Bank",
    )
    headers = create_user(
        client,
        engine,
        organization_id,
        role,
    )

    preview_response = upload_csv(
        client,
        preview_url(organization_id),
        headers,
    )

    assert preview_response.status_code == 200, (
        preview_response.text
    )
    assert preview_response.json()["valid_rows"] == 1

    # Preview must not persist any collateral.
    assert count_collaterals(engine, organization_id) == 0

    import_response = upload_csv(
        client,
        import_url(organization_id),
        headers,
    )

    assert import_response.status_code == 200, (
        import_response.text
    )

    report = import_response.json()

    assert report["total_rows"] == 1
    assert report["imported_rows"] == 1
    assert report["skipped_rows"] == 0
    assert report["failed_rows"] == 0

    assert count_collaterals(engine, organization_id) == 1
    assert count_import_audits(engine, organization_id) == 1


def test_viewer_cannot_preview_or_import_csv(
    csv_role_client,
):
    client, engine = csv_role_client

    organization_id = create_organization(
        engine,
        "Viewer CSV Bank",
    )
    headers = create_user(
        client,
        engine,
        organization_id,
        "viewer",
    )

    preview_response = upload_csv(
        client,
        preview_url(organization_id),
        headers,
    )

    import_response = upload_csv(
        client,
        import_url(organization_id),
        headers,
    )

    assert preview_response.status_code == 403
    assert import_response.status_code == 403

    # A rejected import must not write collateral or audit records.
    assert count_collaterals(engine, organization_id) == 0
    assert count_import_audits(engine, organization_id) == 0


def test_user_cannot_import_into_another_organization(
    csv_role_client,
):
    client, engine = csv_role_client

    first_organization = create_organization(
        engine,
        "First CSV Bank",
    )
    second_organization = create_organization(
        engine,
        "Second CSV Bank",
    )

    first_headers = create_user(
        client,
        engine,
        first_organization,
        "admin",
    )

    # The first bank's user attempts to target the second bank.
    preview_response = upload_csv(
        client,
        preview_url(second_organization),
        first_headers,
    )

    import_response = upload_csv(
        client,
        import_url(second_organization),
        first_headers,
    )

    assert preview_response.status_code == 404
    assert import_response.status_code == 404

    assert count_collaterals(engine, first_organization) == 0
    assert count_collaterals(engine, second_organization) == 0

    assert count_import_audits(engine, first_organization) == 0
    assert count_import_audits(engine, second_organization) == 0


def test_imported_collateral_is_not_visible_to_another_bank(
    csv_role_client,
):
    client, engine = csv_role_client

    first_organization = create_organization(
        engine,
        "Owner CSV Bank",
    )
    second_organization = create_organization(
        engine,
        "Other CSV Bank",
    )

    first_headers = create_user(
        client,
        engine,
        first_organization,
        "admin",
    )
    second_headers = create_user(
        client,
        engine,
        second_organization,
        "admin",
    )

    import_response = upload_csv(
        client,
        import_url(first_organization),
        first_headers,
    )

    assert import_response.status_code == 200
    assert import_response.json()["imported_rows"] == 1

    other_bank_response = client.get(
        (
            f"/api/v1/organizations/{second_organization}"
            "/collaterals"
        ),
        headers=second_headers,
    )

    assert other_bank_response.status_code == 200
    assert other_bank_response.json() == []

    assert count_collaterals(engine, first_organization) == 1
    assert count_collaterals(engine, second_organization) == 0
