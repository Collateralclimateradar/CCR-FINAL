"""Values that PostgreSQL cannot store are a wrong request, not a server fault."""

import logging
import os
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from ccr.core.config import get_settings
from ccr.core.security import create_access_token
from ccr.db.session import dispose_engine, get_engine
from ccr.main import app
from ccr.models import Organization, User


@pytest.fixture
def bank():
    if "postgresql" not in os.environ.get("DATABASE_URL", ""):
        pytest.skip("This test requires PostgreSQL.")
    organization = Organization(id=uuid.uuid4(), name=f"Input {uuid.uuid4()}")
    with Session(get_engine(), expire_on_commit=False) as db:
        db.add(organization)
        db.flush()
        user = User(
            organization_id=organization.id, email=f"{uuid.uuid4()}@example.com",
            full_name="Tester", role="admin",
        )
        db.add(user)
        db.commit()
    client = TestClient(app, raise_server_exceptions=False)
    client.headers["Authorization"] = (
        f"Bearer {create_access_token(user.id, get_settings())}"
    )
    yield client, f"/api/v1/organizations/{organization.id}"
    dispose_engine()


@pytest.mark.parametrize("path", [
    "/collaterals?q=a%00b", "/loans?q=a%00b", "/audit-logs?action=a%00b",
    "/collaterals?offset=9223372036854775808",
])
def test_a_value_that_cannot_be_stored_is_refused(bank, path, caplog):
    client, base = bank
    with caplog.at_level(logging.WARNING):
        response = client.get(base + path)
    assert response.status_code == 422
    assert response.json()["detail"] == "A value in this request cannot be used."
    assert "a\x00b" not in caplog.text and "\\x00" not in caplog.text


def test_database_errors_do_not_repeat_the_record(bank):
    assert get_engine().hide_parameters is True
