"""A bank sees that CCR acted, but not the personal name of CCR staff."""

import json
import uuid

from ccr.ai.dependencies import get_optional_ai_provider
from ccr.main import app
from ccr.models.user import PLATFORM_NAME
from tests.support import org_url
from tests.test_daily_brief import Model


def test_a_bank_never_sees_the_name_of_platform_staff(api_env):
    staff = api_env.user(api_env.bank(), "platform_admin")
    made = api_env.client.post(
        "/api/v1/platform-admin/organizations", headers=api_env.headers_for(staff),
        json={
            "name": "New Bank", "admin_full_name": "First Admin",
            "admin_email": "first@example.com",
        },
    )
    assert made.status_code == 201
    bank = uuid.UUID(made.json()["organization"]["id"])
    headers = api_env.headers(bank, "admin")
    own = api_env.client.post(
        org_url(bank, "/collaterals"), headers=headers,
        json={"external_ref": "C-1", "property_type": "villa", "country_code": "AE", "is_synthetic": True},
    )
    assert own.status_code == 201, own.text

    log = api_env.client.get(org_url(bank, "/audit-logs"), headers=headers).json()
    # The actions stay in the log, with the account that did them.
    by_staff = [e for e in log if e["actor_user_id"] == str(staff.id)]
    assert "organization.created" in {e["action"] for e in by_staff}
    assert {e["actor_name"] for e in by_staff} == {PLATFORM_NAME}
    # The bank's own staff keep their names.
    assert {e["actor_name"] for e in log} == {PLATFORM_NAME, "Test admin"}

    url = org_url(bank, "/guidance/audit-week")
    week = api_env.client.get(url, headers=headers).json()
    assert {p["name"] for p in week["people"]} == {PLATFORM_NAME, "Test admin"}
    assert staff.full_name not in json.dumps([log, week])

    app.dependency_overrides[get_optional_ai_provider] = lambda: Model("PERSON_A PERSON_B")
    try:
        text = api_env.client.post(f"{url}?language=ar", headers=headers).json()["text"]
    finally:
        app.dependency_overrides.pop(get_optional_ai_provider)
    assert "مسؤول منصة CCR" in text and "Test admin" in text
