
"""The login-free development routes must be closed unless explicitly enabled."""

import pytest
from fastapi.testclient import TestClient

from ccr.core.config import get_settings
from ccr.main import create_app


@pytest.fixture
def make_client(monkeypatch):
    def _make(environment, flag):
        monkeypatch.setenv("ENVIRONMENT", environment)

        if flag is None:
            monkeypatch.delenv("ENABLE_DEV_ROUTES", raising=False)
        else:
            monkeypatch.setenv("ENABLE_DEV_ROUTES", flag)

        get_settings.cache_clear()
        return TestClient(create_app())

    yield _make
    get_settings.cache_clear()


def test_dev_routes_are_closed_by_default(make_client):
    client = make_client("development", None)

    response = client.post(
        "/api/v1/organizations",
        json={"name": "X"},
    )

    assert response.status_code == 404


def test_dev_routes_open_only_when_explicitly_enabled(make_client):
    client = make_client("development", "true")

    response = client.post(
        "/api/v1/organizations",
        json={},
    )

    assert response.status_code == 422


def test_dev_routes_stay_closed_in_production_even_if_enabled(make_client):
    client = make_client("production", "true")

    response = client.post(
        "/api/v1/organizations",
        json={"name": "X"},
    )

    assert response.status_code == 404


def test_health_is_available_with_dev_routes_closed(make_client):
    client = make_client("production", None)

    response = client.get("/api/v1/health")

    assert response.status_code in (200, 503)


def test_collateral_routes_remain_available_in_production(make_client):
    """Collateral routes are mounted in production but still require auth."""
    client = make_client("production", None)

    response = client.get(
        "/api/v1/organizations/"
        "00000000-0000-0000-0000-000000000001/collaterals"
    )

    assert response.status_code == 401


def test_organization_creation_remains_unavailable_in_production(make_client):
    """Organization onboarding remains a development-only route."""
    client = make_client("production", None)

    response = client.post(
        "/api/v1/organizations",
        json={"name": "Production Bank"},
    )

    assert response.status_code == 404
