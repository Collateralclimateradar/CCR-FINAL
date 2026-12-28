"""Temporary passwords that expire, and the audit log as a file."""

import csv
import io
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.orm import Session

from ccr.models import AuditLog, User
from tests.support import PASSWORD, org_url

BANKS = "/api/v1/platform-admin/organizations"
EXPIRED = "This temporary password has expired. Ask your administrator for a new one."


def _login(env, email, password):
    return env.client.post(
        "/api/v1/auth/login", json={"email": email, "password": password}
    )


def _new_user(env, bank, headers):
    return env.client.post(
        org_url(bank, "/users"), headers=headers,
        json={"email": "new@example.com", "full_name": "New", "role": "admin"},
    ).json()


def _age(env, user_id, **age):
    """Let time pass for this temporary password."""

    import uuid
    with Session(env.engine) as db:
        user = db.get(User, uuid.UUID(str(user_id)))
        user.temporary_password_expires_at -= timedelta(**age)
        db.commit()


# ---------- Temporary passwords ----------

def test_a_temporary_password_stops_working_after_three_days(api_env):
    bank = api_env.bank()
    headers = api_env.headers(bank)
    new = _new_user(api_env, bank, headers)
    user_id, password = new["user"]["id"], new["temporary_password"]

    _age(api_env, user_id, days=2, hours=23)
    assert _login(api_env, "new@example.com", password).status_code == 200
    _age(api_env, user_id, hours=2)
    refused = _login(api_env, "new@example.com", password)
    assert (refused.status_code, refused.json()["detail"]) == (401, EXPIRED)
    # Somebody who guesses learns nothing.
    assert _login(api_env, "new@example.com", "wrong").json()["detail"] != EXPIRED

    again = api_env.client.post(
        org_url(bank, f"/users/{user_id}/reset-password"), headers=headers
    ).json()
    assert _login(
        api_env, "new@example.com", again["temporary_password"]
    ).status_code == 200


def test_the_users_own_password_does_not_expire(api_env):
    bank = api_env.bank()
    new = _new_user(api_env, bank, api_env.headers(bank))
    token = _login(
        api_env, "new@example.com", new["temporary_password"]
    ).json()["access_token"]
    changed = api_env.client.post(
        "/api/v1/auth/change-password",
        headers={"Authorization": f"Bearer {token}"},
        json={"current_password": new["temporary_password"],
              "new_password": "quiet-Lantern-73-orbit"},
    )
    assert changed.status_code == 200, changed.text
    with Session(api_env.engine) as db:
        user = db.query(User).filter_by(email="new@example.com").one()
        assert user.temporary_password_expires_at is None


@pytest.fixture
def onboarded(api_env):
    internal = api_env.bank("CCR Internal")
    headers = api_env.headers(internal, "platform_admin")
    body = api_env.client.post(BANKS, headers=headers, json={
        "name": "New Bank", "admin_full_name": "First",
        "admin_email": "first@example.com",
    }).json()
    return headers, body["organization"]["id"], body["admin"]


def _renew(env, headers, bank, email):
    return env.client.post(
        f"{BANKS}/{bank}/admins/renew-temporary-password",
        headers=headers, json={"email": email},
    )


def test_the_first_administrator_of_a_bank_can_get_a_new_one(api_env, onboarded):
    headers, bank, first = onboarded
    _age(api_env, first["user"]["id"], days=4)

    renewed = _renew(api_env, headers, bank, "First@Example.com")
    assert renewed.status_code == 200, renewed.text
    assert _login(
        api_env, "first@example.com", first["temporary_password"]
    ).status_code == 401
    assert _login(
        api_env, "first@example.com", renewed.json()["temporary_password"]
    ).status_code == 200
    with Session(api_env.engine) as db:
        actions = [row.action for row in db.query(AuditLog)]
    assert "user.password_reset" in actions


def test_ccr_cannot_take_over_an_administrator_with_their_own_password(
    api_env, onboarded
):
    headers, bank, _ = onboarded
    import uuid
    api_env.user(uuid.UUID(bank), "admin", email="settled@example.com")
    api_env.user(
        uuid.UUID(bank), "analyst", email="staff@example.com",
        must_change_password=True,
    )
    for email in ("settled@example.com", "staff@example.com", "none@example.com"):
        assert _renew(api_env, headers, bank, email).status_code == 404
    assert _login(api_env, "settled@example.com", PASSWORD).status_code == 200


# ---------- The audit log as a file ----------

def _rows(response):
    return list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))


def _event(env, bank, action, **values):
    with Session(env.engine) as db:
        db.add(AuditLog(
            organization_id=bank, action=action, entity_type="loan",
            entity_id="1", **values,
        ))
        db.commit()


def test_the_audit_log_downloads_with_its_filters(api_env):
    bank, other = api_env.bank(), api_env.bank("Other")
    now = datetime.now(timezone.utc)
    _event(api_env, bank, "loan.updated", created_at=now,
           before_data={"note": "=1+1", "token": "hide-me"},
           after_data={"note": "جديد"})
    _event(api_env, bank, "loan.created", created_at=now - timedelta(days=9))
    _event(api_env, other, "loan.updated", created_at=now)
    headers = api_env.headers(bank)
    path = org_url(bank, "/audit-logs/export")

    everything = api_env.client.get(path, headers=headers)
    assert everything.status_code == 200, everything.text
    assert everything.headers["content-type"].startswith("text/csv")
    assert "attachment" in everything.headers["content-disposition"]
    header, *rows = _rows(everything)
    assert header[:4] == ["time_utc", "user", "user_id", "action"]
    assert [row[3] for row in rows] == ["loan.updated", "loan.created"]
    assert "جديد" in everything.content.decode("utf-8-sig")
    assert "hide-me" not in everything.text

    recent = api_env.client.get(path, headers=headers, params={
        "created_from": (now - timedelta(days=1)).isoformat(),
        "action": "loan.updated",
    })
    assert len(_rows(recent)) == 2

    # The download is in the log too.
    log = api_env.client.get(org_url(bank, "/audit-logs"), headers=headers).json()
    assert log[0]["action"] == "audit_log.exported"
    assert log[0]["after_data"]["event_count"] == 1


def test_a_name_cannot_become_a_formula_in_the_file(api_env):
    bank = api_env.bank()
    user = api_env.user(bank, "admin")
    with Session(api_env.engine) as db:
        db.get(User, user.id).full_name = "=HYPERLINK(1)"
        db.commit()
    _event(api_env, bank, "loan.updated", actor_user_id=user.id)
    rows = _rows(api_env.client.get(
        org_url(bank, "/audit-logs/export"), headers=api_env.headers_for(user)
    ))
    assert rows[1][1] == "'=HYPERLINK(1)"


def test_a_file_that_would_be_cut_short_is_refused(api_env, monkeypatch):
    monkeypatch.setattr("ccr.api.v1.audit.MAX_EXPORT_EVENTS", 1)
    bank = api_env.bank()
    _event(api_env, bank, "loan.updated")
    _event(api_env, bank, "loan.updated")
    answer = api_env.client.get(
        org_url(bank, "/audit-logs/export"), headers=api_env.headers(bank)
    )
    assert answer.status_code == 422
    assert answer.json()["detail"] == "Choose a shorter period for this file."


@pytest.mark.parametrize("role", ["analyst", "viewer"])
def test_only_administrators_download_the_audit_log(api_env, role):
    bank = api_env.bank()
    assert api_env.client.get(
        org_url(bank, "/audit-logs/export"), headers=api_env.headers(bank, role)
    ).status_code == 403
