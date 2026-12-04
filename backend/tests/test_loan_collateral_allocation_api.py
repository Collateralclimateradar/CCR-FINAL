
"""Security and behavior tests for loan collateral allocation endpoints."""

import uuid
from datetime import date
from decimal import Decimal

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
    AuditLog,
    Collateral,
    Loan,
    LoanCollateral,
    Organization,
    User,
)


def setup_test_app():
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

    client = TestClient(app)
    client.test_engine = engine
    return client, engine


def cleanup_test_app(engine):
    app.dependency_overrides.clear()
    engine.dispose()


def create_user_headers(client, organization_id, role="admin"):
    """Create a user in an existing organization and return auth headers."""

    password = "Test-Password-2026!"
    email = f"allocation-{uuid.uuid4().hex}@example.com"

    with Session(client.test_engine) as db:
        user = User(
            organization_id=uuid.UUID(organization_id),
            email=email,
            full_name="Allocation API Test User",
            role=role,
            is_active=True,
            password_hash=hash_password(password),
        )
        db.add(user)
        db.commit()

    login = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert login.status_code == 200, login.text

    return {
        "Authorization": f"Bearer {login.json()['access_token']}"
    }


def create_bank(client, role="admin"):
    """Create a test bank user and return organization ID and auth headers."""

    response = client.post(
        "/api/v1/organizations",
        json={"name": f"Allocation Bank {uuid.uuid4().hex[:8]}"},
    )
    assert response.status_code == 201, response.text

    organization_id = response.json()["id"]
    headers = create_user_headers(
        client,
        organization_id,
        role=role,
    )
    return organization_id, headers


def create_loan_and_collateral(client, organization_id):
    """Seed a valid loan and collateral for an existing organization."""

    organization_uuid = uuid.UUID(organization_id)

    with Session(client.test_engine) as db:
        loan = Loan(
            organization_id=organization_uuid,
            external_ref=f"LOAN-{uuid.uuid4().hex[:10]}",
            borrower_reference="BORROWER-001",
            original_amount=Decimal("1000000.00"),
            outstanding_balance=Decimal("800000.00"),
            currency="AED",
            origination_date=date(2025, 1, 1),
            maturity_date=date(2030, 1, 1),
            status="active",
            is_synthetic=True,
        )

        collateral = Collateral(
            organization_id=organization_uuid,
            external_ref=f"COL-{uuid.uuid4().hex[:10]}",
            property_type="villa",
            country_code="AE",
            region="Dubai",
            city="Dubai",
            is_synthetic=True,
        )

        db.add_all([loan, collateral])
        db.commit()
        db.refresh(loan)
        db.refresh(collateral)

        return str(loan.id), str(collateral.id)


def allocation_url(organization_id, loan_id):
    return (
        f"/api/v1/organizations/{organization_id}"
        f"/loans/{loan_id}/collateral-allocations"
    )


def test_create_and_list_loan_collateral_allocation():
    client, engine = setup_test_app()

    try:
        with client:
            organization_id, headers = create_bank(client)
            loan_id, collateral_id = create_loan_and_collateral(
                client,
                organization_id,
            )

            url = allocation_url(organization_id, loan_id)

            response = client.post(
                url,
                json={
                    "collateral_id": collateral_id,
                    "allocated_exposure_amount": "250000.00",
                },
                headers=headers,
            )

            assert response.status_code == 201, response.text
            created = response.json()

            assert created["loan_id"] == loan_id
            assert created["collateral_id"] == collateral_id
            assert Decimal(
                created["allocated_exposure_amount"]
            ) == Decimal("250000.00")

            listed = client.get(url, headers=headers)

            assert listed.status_code == 200, listed.text
            assert len(listed.json()) == 1
            assert listed.json()[0]["id"] == created["id"]

    finally:
        cleanup_test_app(engine)


def test_update_allocation_and_record_audit_event():
    client, engine = setup_test_app()

    try:
        with client:
            organization_id, headers = create_bank(client)
            loan_id, collateral_id = create_loan_and_collateral(
                client,
                organization_id,
            )

            url = allocation_url(organization_id, loan_id)

            created = client.post(
                url,
                json={
                    "collateral_id": collateral_id,
                    "allocated_exposure_amount": "200000.00",
                },
                headers=headers,
            )
            assert created.status_code == 201, created.text

            allocation_id = created.json()["id"]

            updated = client.patch(
                f"{url}/{allocation_id}",
                json={"allocated_exposure_amount": "300000.00"},
                headers=headers,
            )

            assert updated.status_code == 200, updated.text
            assert Decimal(
                updated.json()["allocated_exposure_amount"]
            ) == Decimal("300000.00")

            with Session(engine) as db:
                events = db.scalars(
                    select(AuditLog).where(
                        AuditLog.organization_id
                        == uuid.UUID(organization_id),
                        AuditLog.action
                        == "loan_collateral.allocation_updated",
                    )
                ).all()

            assert len(events) == 1
            assert events[0].before_data[
                "allocated_exposure_amount"
            ] == "200000.00"

    finally:
        cleanup_test_app(engine)


def test_delete_allocation_and_preserve_audit_event():
    client, engine = setup_test_app()

    try:
        with client:
            organization_id, headers = create_bank(client)
            loan_id, collateral_id = create_loan_and_collateral(
                client,
                organization_id,
            )

            url = allocation_url(organization_id, loan_id)

            created = client.post(
                url,
                json={
                    "collateral_id": collateral_id,
                    "allocated_exposure_amount": "150000.00",
                },
                headers=headers,
            )
            assert created.status_code == 201, created.text

            allocation_id = created.json()["id"]

            deleted = client.delete(
                f"{url}/{allocation_id}",
                headers=headers,
            )

            assert deleted.status_code == 204

            listed = client.get(url, headers=headers)
            assert listed.status_code == 200
            assert listed.json() == []

            with Session(engine) as db:
                allocation = db.get(
                    LoanCollateral,
                    uuid.UUID(allocation_id),
                )
                events = db.scalars(
                    select(AuditLog).where(
                        AuditLog.organization_id
                        == uuid.UUID(organization_id),
                        AuditLog.action
                        == "loan_collateral.allocation_deleted",
                    )
                ).all()

            assert allocation is None
            assert len(events) == 1
            assert events[0].before_data[
                "allocated_exposure_amount"
            ] == "150000.00"

    finally:
        cleanup_test_app(engine)


def test_allocation_cannot_exceed_outstanding_loan_balance():
    client, engine = setup_test_app()

    try:
        with client:
            organization_id, headers = create_bank(client)
            loan_id, collateral_id = create_loan_and_collateral(
                client,
                organization_id,
            )

            response = client.post(
                allocation_url(organization_id, loan_id),
                json={
                    "collateral_id": collateral_id,
                    "allocated_exposure_amount": "800000.01",
                },
                headers=headers,
            )

            assert response.status_code == 422, response.text

            with Session(engine) as db:
                allocations = db.scalars(
                    select(LoanCollateral).where(
                        LoanCollateral.loan_id == uuid.UUID(loan_id)
                    )
                ).all()

            assert allocations == []

    finally:
        cleanup_test_app(engine)


def test_viewer_cannot_create_allocation():
    client, engine = setup_test_app()

    try:
        with client:
            organization_id, headers = create_bank(
                client,
                role="viewer",
            )
            loan_id, collateral_id = create_loan_and_collateral(
                client,
                organization_id,
            )

            response = client.post(
                allocation_url(organization_id, loan_id),
                json={
                    "collateral_id": collateral_id,
                    "allocated_exposure_amount": "100000.00",
                },
                headers=headers,
            )

            assert response.status_code == 403

    finally:
        cleanup_test_app(engine)


def test_viewer_cannot_update_or_delete_allocation():
    client, engine = setup_test_app()

    try:
        with client:
            organization_id, admin_headers = create_bank(client)
            loan_id, collateral_id = create_loan_and_collateral(
                client,
                organization_id,
            )

            url = allocation_url(organization_id, loan_id)

            created = client.post(
                url,
                json={
                    "collateral_id": collateral_id,
                    "allocated_exposure_amount": "100000.00",
                },
                headers=admin_headers,
            )
            assert created.status_code == 201, created.text

            allocation_id = created.json()["id"]
            viewer_headers = create_user_headers(
                client,
                organization_id,
                role="viewer",
            )

            updated = client.patch(
                f"{url}/{allocation_id}",
                json={"allocated_exposure_amount": "200000.00"},
                headers=viewer_headers,
            )
            assert updated.status_code == 403

            deleted = client.delete(
                f"{url}/{allocation_id}",
                headers=viewer_headers,
            )
            assert deleted.status_code == 403

            listed = client.get(url, headers=admin_headers)
            assert listed.status_code == 200
            assert len(listed.json()) == 1
            assert listed.json()[0]["id"] == allocation_id

    finally:
        cleanup_test_app(engine)


def test_update_rejects_allocation_belonging_to_another_loan():
    client, engine = setup_test_app()

    try:
        with client:
            organization_id, headers = create_bank(client)

            first_loan_id, first_collateral_id = (
                create_loan_and_collateral(client, organization_id)
            )
            second_loan_id, _ = create_loan_and_collateral(
                client,
                organization_id,
            )

            first_url = allocation_url(
                organization_id,
                first_loan_id,
            )
            second_url = allocation_url(
                organization_id,
                second_loan_id,
            )

            created = client.post(
                first_url,
                json={
                    "collateral_id": first_collateral_id,
                    "allocated_exposure_amount": "100000.00",
                },
                headers=headers,
            )
            assert created.status_code == 201, created.text

            allocation_id = created.json()["id"]

            response = client.patch(
                f"{second_url}/{allocation_id}",
                json={"allocated_exposure_amount": "200000.00"},
                headers=headers,
            )

            assert response.status_code == 404

            listed = client.get(first_url, headers=headers)
            assert listed.status_code == 200
            assert Decimal(
                listed.json()[0]["allocated_exposure_amount"]
            ) == Decimal("100000.00")

    finally:
        cleanup_test_app(engine)


def test_delete_rejects_allocation_belonging_to_another_loan():
    client, engine = setup_test_app()

    try:
        with client:
            organization_id, headers = create_bank(client)

            first_loan_id, first_collateral_id = (
                create_loan_and_collateral(client, organization_id)
            )
            second_loan_id, _ = create_loan_and_collateral(
                client,
                organization_id,
            )

            first_url = allocation_url(
                organization_id,
                first_loan_id,
            )
            second_url = allocation_url(
                organization_id,
                second_loan_id,
            )

            created = client.post(
                first_url,
                json={
                    "collateral_id": first_collateral_id,
                    "allocated_exposure_amount": "100000.00",
                },
                headers=headers,
            )
            assert created.status_code == 201, created.text

            allocation_id = created.json()["id"]

            response = client.delete(
                f"{second_url}/{allocation_id}",
                headers=headers,
            )

            assert response.status_code == 404

            listed = client.get(first_url, headers=headers)
            assert listed.status_code == 200
            assert len(listed.json()) == 1
            assert listed.json()[0]["id"] == allocation_id

    finally:
        cleanup_test_app(engine)


def test_bank_cannot_access_another_organizations_loan_allocations():
    client, engine = setup_test_app()

    try:
        with client:
            first_org, first_headers = create_bank(client)
            second_org, _ = create_bank(client)

            loan_id, _ = create_loan_and_collateral(
                client,
                first_org,
            )

            response = client.get(
                allocation_url(second_org, loan_id),
                headers=first_headers,
            )

            assert response.status_code == 404

    finally:
        cleanup_test_app(engine)
