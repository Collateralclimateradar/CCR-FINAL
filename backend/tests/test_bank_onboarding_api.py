"""Bank onboarding by internal CCR platform administrators."""

import pytest

from tests.support import PASSWORD, org_url

BASE = "/api/v1/platform-admin/organizations"


@pytest.fixture
def platform(api_env):
    internal = api_env.bank("CCR Internal")
    return internal, api_env.headers(internal, "platform_admin")


def onboard(env, headers, **values):
    body = {"name": "New Bank", "admin_email": "a@newbank.example", "admin_full_name": "Bank Admin"}
    return env.client.post(BASE, headers=headers, json={**body, **values})


def test_onboarding_creates_the_bank_with_its_first_admin(api_env, platform):
    _, headers = platform
    response = onboard(api_env, headers)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["organization"]["name"] == "New Bank"
    assert body["admin"]["user"]["role"] == "admin"

    signed_in = api_env.client.post(
        "/api/v1/auth/login",
        json={"email": "a@newbank.example", "password": body["admin"]["temporary_password"]},
    )
    assert signed_in.status_code == 200


def test_a_failed_onboarding_leaves_nothing_behind(api_env, platform):
    internal, headers = platform
    api_env.user(internal, "viewer", email="a@newbank.example")
    assert onboard(api_env, headers).status_code == 409
    names = [o["name"] for o in api_env.client.get(BASE, headers=headers).json()]
    assert names == ["CCR Internal"]


def test_duplicate_bank_name_is_rejected(api_env, platform):
    _, headers = platform
    onboard(api_env, headers)
    assert onboard(api_env, headers, name=" new bank ", admin_email="b@x.example").status_code == 409


@pytest.mark.parametrize("role", ["admin", "analyst", "viewer"])
def test_bank_users_cannot_onboard_or_list_banks(api_env, role):
    headers = api_env.headers(api_env.bank(), role)
    assert onboard(api_env, headers).status_code == 403
    assert api_env.client.get(BASE, headers=headers).status_code == 403


def test_suspending_a_bank_blocks_its_users(api_env, platform):
    internal, headers = platform
    bank = api_env.bank("Old Bank")
    user = api_env.user(bank, "admin", email="old@example.com")
    user_headers = api_env.headers_for(user)

    response = api_env.client.patch(f"{BASE}/{bank}", headers=headers, json={"is_active": False})
    assert response.status_code == 200, response.text
    assert api_env.client.get("/api/v1/auth/me", headers=user_headers).status_code == 401
    assert api_env.client.post(
        "/api/v1/auth/login", json={"email": "old@example.com", "password": PASSWORD}
    ).status_code == 401

    # The platform administrator cannot lock CCR itself out.
    assert api_env.client.patch(
        f"{BASE}/{internal}", headers=headers, json={"is_active": False}
    ).status_code == 409


def test_platform_admin_can_add_a_recovery_admin(api_env, platform):
    _, headers = platform
    bank = api_env.bank("Old Bank")
    response = api_env.client.post(
        f"{BASE}/{bank}/admins", headers=headers,
        json={"email": "recovery@example.com", "full_name": "Recovery"},
    )
    assert response.status_code == 201, response.text
    assert response.json()["user"]["role"] == "admin"
    # The bank sees who was added in its own audit trail.
    log = api_env.client.get(
        org_url(bank, "/audit-logs"), headers=api_env.headers(bank)
    ).json()
    assert log[0]["action"] == "user.created"


def test_platform_admin_still_cannot_read_bank_data(api_env, platform):
    _, headers = platform
    bank = api_env.bank("Old Bank")
    for path in ("/collaterals", "/loans", "/audit-logs", "/users"):
        assert api_env.client.get(org_url(bank, path), headers=headers).status_code == 404
