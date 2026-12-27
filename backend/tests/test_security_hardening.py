"""Protection against overload, stolen sessions and weak passwords."""

import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from ccr.api.v1 import auth
from ccr.core import security
from ccr.main import app
from ccr.models import AuditLog, User
from ccr.services import user_management
from ccr.services.login_throttle import MAX_FAILURES
from tests.support import PASSWORD, org_url

AUTH = "/api/v1/auth"


def _actions(env, bank):
    with Session(env.engine) as db:
        return list(db.scalars(
            select(AuditLog.action).where(AuditLog.organization_id == bank)
            .order_by(AuditLog.created_at)
        ))


def _sign_in(env, email, password=PASSWORD):
    return env.client.post(
        f"{AUTH}/login", json={"email": email, "password": password}
    )


# ---------- Oversized requests ----------

def test_an_oversized_upload_is_refused_before_it_is_stored(api_env, monkeypatch):
    from starlette.datastructures import UploadFile

    stored = []
    write = UploadFile.write

    async def spy(self, data):
        stored.append(len(data))
        await write(self, data)

    monkeypatch.setattr(UploadFile, "write", spy)
    response = api_env.client.post(
        org_url(api_env.bank(), "/collaterals/import"),
        files={"file": ("a.csv", b"x" * 25_000_000)},
    )
    assert response.status_code == 413
    assert response.json()["detail"] == "File too large. Maximum size is 10 MB."
    assert response.headers["cache-control"] == "no-store"
    assert stored == []


def test_a_large_body_without_a_stated_size_is_refused(api_env):
    sent = []

    def chunks():
        for _ in range(100):
            sent.append(1)
            yield b" " * 100_000

    response = api_env.client.post(
        f"{AUTH}/login", content=chunks(),
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 413


def test_two_full_size_files_still_pass(api_env):
    """Mizan takes a portfolio and a rates file of up to 10 MB each."""

    bank = api_env.bank()
    response = api_env.client.post(
        org_url(bank, "/mizan-tests/preview"), headers=api_env.headers(bank),
        data={"hazard": "storm_surge", "is_synthetic": "true"},
        files={name: (f"{name}.csv", b"x" * 10 * 1024 * 1024)
               for name in ("portfolio", "rates")},
    )
    assert response.status_code == 422  # read, and refused for its content


# ---------- Many sign-ins at once ----------

def test_few_passwords_are_checked_at_the_same_moment(monkeypatch):
    """Each check needs 64 MB, so a flood of them would stop the server."""

    running, most, lock = 0, 0, threading.Lock()

    class SlowHasher:
        def verify(self, *_):
            nonlocal running, most
            with lock:
                running += 1
                most = max(most, running)
            time.sleep(0.02)
            with lock:
                running -= 1
            return True

        hash = verify

    monkeypatch.setattr(security, "_hasher", SlowHasher())
    threads = [
        threading.Thread(target=security.verify_password, args=("hash", "x"))
        for _ in range(8)
    ] + [threading.Thread(target=security.hash_password, args=("x",)) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert most <= 2


# ---------- Sessions ----------

def test_signing_out_ends_the_session_on_the_server(api_env):
    bank = api_env.bank()
    api_env.user(bank, email="a@example.com")
    token = _sign_in(api_env, "a@example.com").json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    assert api_env.client.post(f"{AUTH}/logout", headers=headers).status_code == 204
    assert api_env.client.get(f"{AUTH}/me", headers=headers).status_code == 401
    assert api_env.client.post(f"{AUTH}/logout", headers=headers).status_code == 401
    assert _sign_in(api_env, "a@example.com").status_code == 200


def test_sign_ins_are_in_the_audit_log_of_the_bank(api_env):
    bank = api_env.bank()
    api_env.user(bank, email="a@example.com")
    _sign_in(api_env, "a@example.com", "wrong")
    token = _sign_in(api_env, "a@example.com").json()["access_token"]
    api_env.client.post(
        f"{AUTH}/logout", headers={"Authorization": f"Bearer {token}"}
    )
    _sign_in(api_env, "nobody@example.com", "wrong")
    assert _actions(api_env, bank) == [
        "user.sign_in_failed", "user.signed_in", "user.signed_out",
    ]


def test_a_blocked_account_is_recorded_once_for_each_attempt_allowed(api_env):
    bank = api_env.bank()
    api_env.user(bank, email="a@example.com")
    for _ in range(MAX_FAILURES + 5):
        _sign_in(api_env, "a@example.com", "wrong")
    # Blocked attempts add nothing, so nobody can flood the log.
    assert _actions(api_env, bank) == ["user.sign_in_failed"] * MAX_FAILURES


def test_a_failed_sign_in_is_recorded_after_the_answer(api_env, monkeypatch):
    """Extra work before the answer would show that the address is known."""

    api_env.user(api_env.bank(), email="a@example.com")
    order = []
    record = auth.record_audit_event

    def spy(*args, **values):
        order.append("recorded")
        record(*args, **values)

    async def watched(scope, receive, send):
        async def watched_send(message):
            await send(message)
            if message["type"] == "http.response.body":
                if not message.get("more_body"):
                    order.append("answered")

        await app(scope, receive, watched_send)

    monkeypatch.setattr(auth, "record_audit_event", spy)
    client = TestClient(watched)
    known, unknown = (
        client.post(
            "/api/v1/auth/login", json={"email": email, "password": "wrong"}
        )
        for email in ("a@example.com", "nobody@example.com")
    )
    assert order == ["answered", "recorded", "answered"]
    assert known.status_code == unknown.status_code == 401
    assert known.content == unknown.content
    assert known.headers == unknown.headers


def test_the_weekly_summary_is_about_work_and_not_sign_ins(api_env):
    from ccr.services.guidance import audit_week

    bank = api_env.bank()
    api_env.user(bank, email="a@example.com")
    _sign_in(api_env, "a@example.com")
    with Session(api_env.engine) as db:
        assert audit_week(db, bank) == {"count": 0, "people": []}


# ---------- Passwords ----------

@pytest.mark.parametrize("password", [
    "Password1234", "Welcome@2026!", "Qwerty123456", "Mona.Saleh2026",
    "ClimateRadar1", "EmiratesDubai1",
])
def test_passwords_that_are_easy_to_guess_are_refused(password):
    user = User(email="mona.saleh@example.com", full_name="Mona Saleh")
    with pytest.raises(user_management.WeakPasswordError, match="easy to guess"):
        user_management.check_new_password(user, password)


@pytest.mark.parametrize("password", [
    "Orchard-Lantern-5530", "Strong-Pass-99887766", "قهوة الصباح مع البحر",
])
def test_long_unusual_passwords_are_accepted(password):
    user_management.check_new_password(User(email="a@example.com", full_name="A"), password)


# ---------- Build pipeline ----------

def test_build_steps_from_others_are_fixed_to_one_version():
    """A tag can be moved to other code, and some steps can reach bank data."""

    import re

    workflows = Path(__file__).parents[2] / ".github" / "workflows"
    used = [
        line.strip() for file in workflows.glob("*.yml")
        for line in file.read_text().splitlines() if "uses:" in line
    ]
    assert used
    assert [u for u in used if not re.search(r"@[0-9a-f]{40}\b", u)] == []
