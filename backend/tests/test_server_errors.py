"""An unexpected failure is answered, not dropped, and gives nothing away."""

from fastapi.testclient import TestClient

from ccr.core.config import get_settings
from ccr.main import create_app
from tests.support import org_url


def test_a_failure_reaches_the_web_app_as_a_server_error(monkeypatch):
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", "https://bank.example")
    get_settings.cache_clear()
    try:
        app = create_app()
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()

    @app.get("/api/v1/broken")
    def broken():
        raise RuntimeError("secret-detail-123")

    response = TestClient(app).get(
        "/api/v1/broken", headers={"Origin": "https://bank.example"}
    )
    assert response.status_code == 500
    assert response.json() == {"detail": "Something went wrong. Try again."}
    # Without this header, a browser reports a lost connection instead.
    assert response.headers["access-control-allow-origin"] == "https://bank.example"
    assert response.headers["cache-control"] == "no-store"


def test_a_version_at_the_edge_of_time_is_stale(api_env):
    bank = api_env.bank()
    item = api_env.collateral(bank)
    response = api_env.client.patch(
        org_url(bank, f"/collaterals/{item}"), headers=api_env.headers(bank),
        json={"city": "Dubai", "expected_updated_at": "0001-01-01T00:00:00+14:00"},
    )
    assert response.status_code == 409


def test_an_assessment_with_a_blank_source_is_refused(api_env):
    bank = api_env.bank()
    item = api_env.collateral(bank)
    response = api_env.client.post(
        org_url(bank, "/climate-assessments"), headers=api_env.headers(bank),
        json={"collateral_id": str(item), "hazard_type": "flood", "risk_score": "5",
              "assessment_date": "2025-01-01", "source": "  "},
    )
    assert response.status_code == 422


def test_a_file_sent_to_the_wrong_place_is_refused(api_env):
    bank = api_env.bank()
    item = api_env.collateral(bank)
    response = api_env.client.patch(
        org_url(bank, f"/collaterals/{item}"), headers=api_env.headers(bank),
        files={"file": ("a.xlsx", b"PK\xff\xfe\x00")},
    )
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body"]
