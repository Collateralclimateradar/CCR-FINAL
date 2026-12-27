"""Login throttling, response headers and startup checks."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ccr.models import LoginThrottle
from ccr.services.login_throttle import MAX_FAILURES
from tests.support import PASSWORD

LOGIN = "/api/v1/auth/login"


def attempt(env, email, password="wrong"):
    return env.client.post(LOGIN, json={"email": email, "password": password})


@pytest.mark.parametrize("known", [True, False])
def test_repeated_failures_are_blocked_for_known_and_unknown_emails(api_env, known):
    if known:
        api_env.user(api_env.bank(), email="target@example.com")
    for _ in range(MAX_FAILURES):
        assert attempt(api_env, "target@example.com").status_code == 401

    blocked = attempt(api_env, "TARGET@example.com", PASSWORD)
    assert blocked.status_code == 429
    assert 0 < int(blocked.headers["retry-after"]) <= 900


def test_other_accounts_are_not_affected(api_env):
    bank = api_env.bank()
    api_env.user(bank, email="other@example.com")
    for _ in range(MAX_FAILURES + 1):
        attempt(api_env, "target@example.com")
    assert attempt(api_env, "other@example.com", PASSWORD).status_code == 200


def test_success_clears_earlier_failures(api_env):
    api_env.user(api_env.bank(), email="target@example.com")
    for _ in range(3):
        for _ in range(MAX_FAILURES - 1):
            assert attempt(api_env, "target@example.com").status_code == 401
        assert attempt(api_env, "target@example.com", PASSWORD).status_code == 200


def test_block_expires_and_old_rows_are_removed(api_env):
    api_env.user(api_env.bank(), email="target@example.com")
    for _ in range(MAX_FAILURES):
        attempt(api_env, "target@example.com")
    with Session(api_env.engine) as db:
        db.execute(update(LoginThrottle).values(
            window_started_at=datetime.now(timezone.utc) - timedelta(minutes=16)
        ))
        db.commit()
    assert attempt(api_env, "target@example.com", PASSWORD).status_code == 200
    with Session(api_env.engine) as db:
        assert db.scalars(select(LoginThrottle)).all() == []


def test_emails_are_not_stored_in_plain_text(api_env):
    attempt(api_env, "target@example.com")
    with Session(api_env.engine) as db:
        assert "target" not in db.scalars(select(LoginThrottle)).one().key


def test_guessing_the_current_password_is_throttled(api_env):
    user = api_env.user(api_env.bank())
    headers = api_env.headers_for(user)
    body = {"current_password": "wrong", "new_password": "a-much-better-secret-1"}
    codes = [
        api_env.client.post("/api/v1/auth/change-password", headers=headers, json=body).status_code
        for _ in range(MAX_FAILURES + 1)
    ]
    assert codes == [400] * MAX_FAILURES + [429]


def test_api_responses_carry_security_headers(api_env):
    response = api_env.client.get("/api/v1/auth/me")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["cache-control"] == "no-store"
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]


def test_production_without_a_jwt_secret_is_reported():
    from ccr.core.config import Settings
    from ccr.main import find_configuration_problems

    def problems(**values):
        return find_configuration_problems(
            Settings(_env_file=None, database_url="sqlite://", **values)
        )

    assert any("JWT_SECRET" in p for p in problems(
        environment="production", jwt_secret="short", cors_allowed_origins="https://x"))
    assert any("CORS" in p for p in problems(
        environment="production", jwt_secret="x" * 32, cors_allowed_origins=""))
    assert problems(
        environment="production", jwt_secret="x" * 32, cors_allowed_origins="https://x",
        mfa_encryption_key="x" * 32) == []
    assert any("MFA_ENCRYPTION_KEY" in p for p in problems(
        environment="production", mfa_encryption_key="short"))


def test_bootstrap_script_expects_the_current_migration_head():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    from scripts.bootstrap_platform_admin import expected_database_revision

    assert expected_database_revision() == ScriptDirectory.from_config(
        Config("alembic.ini")
    ).get_current_head()


def test_ai_analysis_language_is_passed_to_the_model():
    import asyncio
    import uuid
    from types import SimpleNamespace

    from ccr.ai.services.climate_analysis import (
        ClimateHazardFinding,
        analyze_climate_screening,
    )

    seen = []

    class Provider:
        async def generate(self, request):
            seen.append(request.messages[0].content)
            return SimpleNamespace()

    finding = ClimateHazardFinding(
        hazard="flood", level="high", source="s",
        assessment_scope="administrative_area", retrieved_at="2026-01-01",
    )
    for language in ("en", "ar"):
        asyncio.run(analyze_climate_screening(
            Provider(), collateral_id=uuid.uuid4(), screening_id=uuid.uuid4(),
            screened_at="2026-01-01", findings=[finding], language=language,
        ))
    assert "Modern Standard Arabic" not in seen[0]
    assert "Modern Standard Arabic" in seen[1]
