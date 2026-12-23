"""Organization user management by bank administrators."""

import pytest

from tests.support import PASSWORD, org_url

LOGIN = "/api/v1/auth/login"


def login(env, email, password=PASSWORD):
    return env.client.post(LOGIN, json={"email": email, "password": password})


def bearer(response):
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture
def bank(api_env):
    org = api_env.bank("Bank One")
    admin = api_env.user(org, "admin", email="boss@example.com")
    return org, admin, api_env.headers_for(admin)


def create(env, org, headers, **values):
    body = {"email": "New.User@example.com", "full_name": "New User", "role": "analyst"}
    return env.client.post(org_url(org, "/users"), headers=headers, json={**body, **values})


def test_admin_creates_a_user_who_must_change_the_temporary_password(api_env, bank):
    org, _, headers = bank
    response = create(api_env, org, headers)
    assert response.status_code == 201, response.text
    body = response.json()
    temporary = body["temporary_password"]
    assert body["user"]["email"] == "new.user@example.com"
    assert body["user"]["must_change_password"] is True
    assert "password_hash" not in response.text

    signed_in = login(api_env, "new.user@example.com", temporary)
    user_headers = bearer(signed_in)
    me = api_env.client.get("/api/v1/auth/me", headers=user_headers).json()
    assert me["must_change_password"] is True
    assert me["organization_name"] == "Bank One"

    # Nothing else works until the temporary password is replaced.
    blocked = api_env.client.get(org_url(org, "/collaterals"), headers=user_headers)
    assert (blocked.status_code, blocked.json()["detail"]) == (
        403, "Password change required."
    )

    changed = api_env.client.post(
        "/api/v1/auth/change-password", headers=user_headers,
        json={"current_password": temporary, "new_password": "a-much-better-secret-1"},
    )
    assert changed.status_code == 200, changed.text
    assert api_env.client.get(
        org_url(org, "/collaterals"), headers=bearer(changed)
    ).status_code == 200
    # The token from before the change no longer works.
    assert api_env.client.get("/api/v1/auth/me", headers=user_headers).status_code == 401
    assert login(api_env, "new.user@example.com", temporary).status_code == 401


def test_the_temporary_password_is_never_listed_or_audited(api_env, bank):
    org, _, headers = bank
    temporary = create(api_env, org, headers).json()["temporary_password"]
    listing = api_env.client.get(org_url(org, "/users"), headers=headers)
    audit = api_env.client.get(org_url(org, "/audit-logs"), headers=headers)
    assert [u["email"] for u in listing.json()] == ["boss@example.com", "new.user@example.com"]
    assert audit.json()[0]["action"] == "user.created"
    assert temporary not in listing.text + audit.text
    assert "password_hash" not in listing.text


@pytest.mark.parametrize("role", ["analyst", "viewer"])
def test_only_admins_manage_users(api_env, bank, role):
    org, admin, _ = bank
    headers = api_env.headers(org, role)
    assert api_env.client.get(org_url(org, "/users"), headers=headers).status_code == 403
    assert create(api_env, org, headers).status_code == 403
    assert api_env.client.patch(
        org_url(org, f"/users/{admin.id}"), headers=headers, json={"role": "viewer"}
    ).status_code == 403


def test_users_of_another_bank_are_invisible(api_env, bank):
    org, admin, headers = bank
    other = api_env.bank()
    stranger = api_env.user(other, "viewer")
    assert api_env.client.get(org_url(other, "/users"), headers=headers).status_code == 404
    for path in (f"/users/{stranger.id}", f"/users/{stranger.id}/reset-password"):
        method = "patch" if not path.endswith("password") else "post"
        response = getattr(api_env.client, method)(
            org_url(org, path), headers=headers, **({"json": {"role": "admin"}} if method == "patch" else {})
        )
        assert response.status_code == 404


def test_bank_admin_cannot_grant_or_touch_platform_admin(api_env, bank):
    org, _, headers = bank
    assert create(api_env, org, headers, role="platform_admin").status_code == 422
    internal = api_env.user(org, "platform_admin")
    assert api_env.client.patch(
        org_url(org, f"/users/{internal.id}"), headers=headers, json={"is_active": False}
    ).status_code == 404
    assert api_env.client.post(
        org_url(org, f"/users/{internal.id}/reset-password"), headers=headers
    ).status_code == 404


def test_duplicate_email_is_rejected_regardless_of_case(api_env, bank):
    org, _, headers = bank
    assert create(api_env, org, headers, email="BOSS@example.com").status_code == 409


def test_admin_cannot_change_own_role_or_deactivate_self(api_env, bank):
    org, admin, headers = bank
    url = org_url(org, f"/users/{admin.id}")
    assert api_env.client.patch(url, headers=headers, json={"role": "viewer"}).status_code == 409
    assert api_env.client.patch(url, headers=headers, json={"is_active": False}).status_code == 409
    assert api_env.client.patch(url, headers=headers, json={"full_name": "Boss"}).status_code == 200


def test_role_change_and_deactivation_apply_immediately(api_env, bank):
    org, _, headers = bank
    analyst = api_env.user(org, "analyst")
    analyst_headers = api_env.headers_for(analyst)
    url = org_url(org, f"/users/{analyst.id}")
    collateral = {"external_ref": "A", "property_type": "villa", "is_synthetic": True}

    assert api_env.client.patch(url, headers=headers, json={"role": "viewer"}).status_code == 200
    assert api_env.client.post(
        org_url(org, "/collaterals"), headers=analyst_headers, json=collateral
    ).status_code == 403

    assert api_env.client.patch(url, headers=headers, json={"is_active": False}).status_code == 200
    assert api_env.client.get("/api/v1/auth/me", headers=analyst_headers).status_code == 401

    log = api_env.client.get(
        org_url(org, "/audit-logs?action=user.updated"), headers=headers
    ).json()
    assert log[0]["before_data"]["is_active"] is True
    assert log[0]["after_data"]["is_active"] is False


def test_reactivation_does_not_revive_old_tokens(api_env, bank):
    org, _, headers = bank
    viewer = api_env.user(org, "viewer")
    old = api_env.headers_for(viewer)
    url = org_url(org, f"/users/{viewer.id}")
    api_env.client.patch(url, headers=headers, json={"is_active": False})
    api_env.client.patch(url, headers=headers, json={"is_active": True})
    assert api_env.client.get("/api/v1/auth/me", headers=old).status_code == 401


def test_password_reset_ends_sessions_and_issues_a_temporary_password(api_env, bank):
    org, _, headers = bank
    viewer = api_env.user(org, "viewer", email="v@example.com")
    old = api_env.headers_for(viewer)
    response = api_env.client.post(
        org_url(org, f"/users/{viewer.id}/reset-password"), headers=headers
    )
    assert response.status_code == 200, response.text
    assert api_env.client.get("/api/v1/auth/me", headers=old).status_code == 401
    assert login(api_env, "v@example.com").status_code == 401
    assert login(api_env, "v@example.com", response.json()["temporary_password"]).status_code == 200


@pytest.mark.parametrize(
    "new_password", ["short", PASSWORD, "boss@example.com", "aaaaaaaaaaaaaaaa"]
)
def test_weak_or_reused_passwords_are_rejected(api_env, bank, new_password):
    _, _, headers = bank
    response = api_env.client.post(
        "/api/v1/auth/change-password", headers=headers,
        json={"current_password": PASSWORD, "new_password": new_password},
    )
    assert response.status_code == 422


def test_change_password_needs_the_current_password(api_env, bank):
    _, _, headers = bank
    response = api_env.client.post(
        "/api/v1/auth/change-password", headers=headers,
        json={"current_password": "wrong", "new_password": "a-much-better-secret-1"},
    )
    assert response.status_code == 400
