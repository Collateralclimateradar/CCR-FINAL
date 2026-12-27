"""Two-step sign-in: a code from the phone after the password."""

import re
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from ccr.core.config import get_settings
from ccr.models import AuditLog, Organization, User
from ccr.services import two_step
from ccr.services.login_throttle import MAX_FAILURES
from tests.support import PASSWORD, org_url

AUTH = "/api/v1/auth"
START = 1_800_000_000
CODE_NEEDED = "Enter the code from your authenticator app."
WRONG_CODE = "The code is incorrect or was already used."
SETUP_NEEDED = "Two-step sign-in setup required."


@pytest.fixture
def clock(monkeypatch):
    """Two-step sign-in is configured, and the time stands still."""

    class Clock:
        now = START

    monkeypatch.setattr(two_step, "_now", lambda: Clock.now)
    monkeypatch.setattr(get_settings(), "mfa_encryption_key", "k" * 40)
    return Clock


def _login(env, email, code=None, password=PASSWORD):
    body = {"email": email, "password": password}
    if code is not None:
        body["code"] = code
    return env.client.post(f"{AUTH}/login", json=body)


def _code(secret, clock, steps=0):
    return two_step.code_at(secret, clock.now // 30 + steps)


def _enrol(env, clock, user):
    """Turn it on. Returns the secret, the recovery codes and new headers."""

    headers = env.headers_for(user)
    setup = env.client.post(
        f"{AUTH}/two-step/setup", headers=headers,
        json={"current_password": PASSWORD},
    )
    assert setup.status_code == 200, setup.text
    secret = setup.json()["secret"]
    enabled = env.client.post(
        f"{AUTH}/two-step/enable", headers=headers,
        json={"code": _code(secret, clock)},
    )
    assert enabled.status_code == 200, enabled.text
    # A code works once, so go on with the next one.
    clock.now += 30
    body = enabled.json()
    return secret, body["recovery_codes"], {
        "Authorization": f"Bearer {body['access_token']}"
    }


def _stored(env, user):
    with Session(env.engine) as db:
        return db.get(User, user.id)


def _actions(env, bank):
    with Session(env.engine) as db:
        return list(db.scalars(
            select(AuditLog.action).where(AuditLog.organization_id == bank)
            .order_by(AuditLog.created_at)
        ))


# ---------- The code itself ----------

@pytest.mark.parametrize("seconds,expected", [
    (59, "287082"), (1111111109, "081804"), (1111111111, "050471"),
    (1234567890, "005924"), (2000000000, "279037"), (20000000000, "353130"),
])
def test_codes_match_the_published_standard(seconds, expected):
    """RFC 6238, appendix B, so that every authenticator app agrees."""

    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    assert two_step.code_at(secret, seconds // 30) == expected


# ---------- Turning it on ----------

def test_an_account_without_it_signs_in_as_before(api_env, clock):
    api_env.user(api_env.bank(), "viewer", email="a@example.com")
    assert _login(api_env, "a@example.com").status_code == 200


def test_setup_needs_the_password(api_env, clock):
    user = api_env.user(api_env.bank())
    answer = api_env.client.post(
        f"{AUTH}/two-step/setup", headers=api_env.headers_for(user),
        json={"current_password": "wrong"},
    )
    assert answer.status_code == 400
    assert _stored(api_env, user).mfa_secret is None


def test_setup_shows_the_secret_as_text_link_and_picture(api_env, clock):
    user = api_env.user(api_env.bank(), email="a@example.com")
    body = api_env.client.post(
        f"{AUTH}/two-step/setup", headers=api_env.headers_for(user),
        json={"current_password": PASSWORD},
    ).json()
    assert re.fullmatch(r"[A-Z2-7]{32}", body["secret"])
    assert body["uri"].startswith("otpauth://totp/CCR:a%40example.com?")
    assert f"secret={body['secret']}" in body["uri"]
    assert body["qr"].startswith("data:image/svg+xml")


def test_it_starts_only_after_a_correct_code(api_env, clock):
    user = api_env.user(api_env.bank(), "viewer", email="a@example.com")
    headers = api_env.headers_for(user)
    secret = api_env.client.post(
        f"{AUTH}/two-step/setup", headers=headers,
        json={"current_password": PASSWORD},
    ).json()["secret"]
    wrong = f"{(int(_code(secret, clock)) + 1) % 1000000:06d}"
    refused = api_env.client.post(
        f"{AUTH}/two-step/enable", headers=headers, json={"code": wrong}
    )
    assert refused.status_code == 400
    # A phone that was never confirmed must not lock anybody out.
    assert _login(api_env, "a@example.com").status_code == 200


def test_turning_it_on_ends_the_other_sessions(api_env, clock):
    user = api_env.user(api_env.bank())
    before = api_env.headers_for(user)
    _, _, after = _enrol(api_env, clock, user)
    assert api_env.client.get(f"{AUTH}/me", headers=before).status_code == 401
    me = api_env.client.get(f"{AUTH}/me", headers=after).json()
    assert me["mfa_enabled"] is True
    assert me["recovery_codes_left"] == 10


def test_a_stolen_session_cannot_replace_the_phone(api_env, clock):
    user = api_env.user(api_env.bank())
    _, _, headers = _enrol(api_env, clock, user)
    answer = api_env.client.post(
        f"{AUTH}/two-step/setup", headers=headers,
        json={"current_password": PASSWORD},
    )
    assert answer.status_code == 409


def test_the_database_holds_no_readable_secret(api_env, clock):
    user = api_env.user(api_env.bank())
    secret, codes, _ = _enrol(api_env, clock, user)
    stored = _stored(api_env, user)
    assert secret not in stored.mfa_secret
    assert not set(codes) & set(stored.mfa_recovery_hashes)
    assert len(set(stored.mfa_recovery_hashes)) == 10


def test_a_secret_cannot_be_moved_to_another_account(api_env, clock):
    bank = api_env.bank()
    attacker = api_env.user(bank)
    victim = api_env.user(bank, email="victim@example.com")
    secret, _, _ = _enrol(api_env, clock, attacker)
    _enrol(api_env, clock, victim)
    with Session(api_env.engine) as db:
        db.get(User, victim.id).mfa_secret = db.get(User, attacker.id).mfa_secret
        db.commit()
    answer = _login(api_env, "victim@example.com", _code(secret, clock))
    assert answer.status_code == 503


# ---------- Signing in ----------

def test_the_password_alone_is_not_enough(api_env, clock):
    user = api_env.user(api_env.bank(), email="a@example.com")
    secret, _, _ = _enrol(api_env, clock, user)

    asked = _login(api_env, "a@example.com")
    assert asked.status_code == 401
    assert asked.json() == {"detail": CODE_NEEDED}
    assert _login(api_env, "a@example.com", _code(secret, clock)).status_code == 200


def test_a_wrong_password_never_mentions_the_code(api_env, clock):
    user = api_env.user(api_env.bank(), email="a@example.com")
    secret, _, _ = _enrol(api_env, clock, user)
    for code in (None, _code(secret, clock)):
        answer = _login(api_env, "a@example.com", code, password="wrong")
        assert answer.json() == {"detail": "Invalid email or password."}


def test_a_code_works_once(api_env, clock):
    user = api_env.user(api_env.bank(), email="a@example.com")
    secret, _, _ = _enrol(api_env, clock, user)
    code = _code(secret, clock)
    assert _login(api_env, "a@example.com", code).status_code == 200
    again = _login(api_env, "a@example.com", code)
    assert again.status_code == 401
    assert again.json() == {"detail": WRONG_CODE}


@pytest.mark.parametrize("steps,status", [(-2, 401), (-1, 200), (1, 200), (2, 401)])
def test_a_clock_may_be_half_a_minute_off(api_env, clock, steps, status):
    user = api_env.user(api_env.bank(), email="a@example.com")
    secret, _, _ = _enrol(api_env, clock, user)
    clock.now += 300
    answer = _login(api_env, "a@example.com", _code(secret, clock, steps))
    assert answer.status_code == status


@pytest.mark.parametrize("write", [
    lambda code: f"{code[:3]} {code[3:]}",
    lambda code: code.translate({ord("0") + n: 0x0660 + n for n in range(10)}),
])
def test_spaces_and_arabic_digits_are_accepted(api_env, clock, write):
    user = api_env.user(api_env.bank(), email="a@example.com")
    secret, _, _ = _enrol(api_env, clock, user)
    code = write(_code(secret, clock))
    assert _login(api_env, "a@example.com", code).status_code == 200


def test_a_recovery_code_works_once(api_env, clock):
    bank = api_env.bank()
    user = api_env.user(bank, email="a@example.com")
    _, codes, _ = _enrol(api_env, clock, user)
    first = _login(api_env, "a@example.com", codes[3].lower())
    assert first.status_code == 200
    me = api_env.client.get(f"{AUTH}/me", headers={
        "Authorization": f"Bearer {first.json()['access_token']}"
    }).json()
    assert me["recovery_codes_left"] == 9
    assert _login(api_env, "a@example.com", codes[3]).status_code == 401
    assert "user.recovery_code_used" in _actions(api_env, bank)


def test_codes_cannot_be_guessed_without_limit(api_env, clock):
    """The right password does not start the count again."""

    bank = api_env.bank()
    user = api_env.user(bank, email="a@example.com")
    secret, _, _ = _enrol(api_env, clock, user)
    for number in range(MAX_FAILURES):
        code = "ABCDEFGHJK" if number % 2 else None
        assert _login(api_env, "a@example.com", code).status_code == 401
    assert _login(api_env, "a@example.com", _code(secret, clock)).status_code == 429
    assert _actions(api_env, bank).count("user.code_failed") == MAX_FAILURES // 2


def test_a_missing_key_never_opens_a_protected_account(
    api_env, clock, monkeypatch
):
    user = api_env.user(api_env.bank(), email="a@example.com")
    secret, _, _ = _enrol(api_env, clock, user)
    monkeypatch.setattr(get_settings(), "mfa_encryption_key", "")
    assert _login(api_env, "a@example.com", _code(secret, clock)).status_code == 503
    assert _login(api_env, "a@example.com").status_code == 401


# ---------- Who needs it ----------

def test_administrators_must_set_it_up_first(api_env, clock):
    bank = api_env.bank()
    for role in ("admin", "platform_admin"):
        user = api_env.user(bank, role)
        headers = api_env.headers_for(user)
        assert api_env.client.get(f"{AUTH}/me", headers=headers).json()[
            "mfa_setup_required"
        ] is True
        refused = api_env.client.get(org_url(bank, "/loans"), headers=headers)
        assert refused.status_code == 403
        assert refused.json() == {"detail": SETUP_NEEDED}
        _, _, headers = _enrol(api_env, clock, user)
        assert api_env.client.get(
            org_url(bank, "/loans"), headers=headers
        ).status_code == 200


def test_nothing_is_required_until_the_server_has_a_key(api_env):
    """The first deployment must not lock the administrators out."""

    bank = api_env.bank()
    user = api_env.user(bank)
    headers = api_env.headers_for(user)
    assert api_env.client.get(
        org_url(bank, "/loans"), headers=headers
    ).status_code == 200
    me = api_env.client.get(f"{AUTH}/me", headers=headers).json()
    assert (me["mfa_available"], me["mfa_setup_required"]) == (False, False)
    assert api_env.client.post(
        f"{AUTH}/two-step/setup", headers=headers,
        json={"current_password": PASSWORD},
    ).status_code == 503


def test_a_bank_can_require_it_from_all_staff(api_env, clock):
    bank = api_env.bank()
    admin = api_env.user(bank)
    _, _, headers = _enrol(api_env, clock, admin)
    viewer = api_env.headers(bank, "viewer")
    url = org_url(bank, "/sign-in-policy")

    assert api_env.client.get(org_url(bank, "/loans"), headers=viewer).status_code == 200
    assert api_env.client.patch(
        url, headers=viewer, json={"require_two_step": True}
    ).status_code == 403
    changed = api_env.client.patch(
        url, headers=headers, json={"require_two_step": True}
    )
    assert changed.json() == {"require_two_step": True}
    assert api_env.client.get(org_url(bank, "/loans"), headers=viewer).status_code == 403
    with Session(api_env.engine) as db:
        assert db.get(Organization, bank).require_two_step is True
    assert "organization.sign_in_policy_updated" in _actions(api_env, bank)


# ---------- Changing or losing the phone ----------

def test_turning_it_off_needs_password_and_code(api_env, clock):
    bank = api_env.bank()
    user = api_env.user(bank)
    secret, _, headers = _enrol(api_env, clock, user)
    url = f"{AUTH}/two-step/disable"
    good = {"current_password": PASSWORD, "code": _code(secret, clock)}
    for bad in ({"code": "000000x"}, {"current_password": "wrong"}):
        assert api_env.client.post(
            url, headers=headers, json={**good, **bad}
        ).status_code == 400
    assert _stored(api_env, user).mfa_enabled
    assert api_env.client.post(url, headers=headers, json=good).status_code == 204
    stored = _stored(api_env, user)
    assert (stored.mfa_secret, stored.mfa_recovery_hashes) == (None, None)
    # An administrator goes straight to setting up the new phone.
    assert api_env.client.get(
        org_url(bank, "/loans"), headers=headers
    ).json() == {"detail": SETUP_NEEDED}


def test_an_administrator_resets_it_for_a_colleague(api_env, clock):
    bank = api_env.bank()
    admin = api_env.user(bank)
    _, _, headers = _enrol(api_env, clock, admin)
    member = api_env.user(bank, "analyst", email="a@example.com")
    _, _, session = _enrol(api_env, clock, member)

    listed = api_env.client.get(org_url(bank, "/users"), headers=headers).json()
    assert all(user["mfa_enabled"] for user in listed)
    done = api_env.client.post(
        org_url(bank, f"/users/{member.id}/reset-two-step"), headers=headers
    )
    assert done.status_code == 200
    assert done.json()["mfa_enabled"] is False
    assert api_env.client.get(f"{AUTH}/me", headers=session).status_code == 401
    assert _login(api_env, "a@example.com").status_code == 200
    assert "user.two_step_reset" in _actions(api_env, bank)


def test_nobody_resets_their_own_or_another_banks(api_env, clock):
    bank = api_env.bank()
    admin = api_env.user(bank)
    _, _, headers = _enrol(api_env, clock, admin)
    stranger = api_env.user(api_env.bank())
    _enrol(api_env, clock, stranger)
    for user_id, status in ((admin.id, 409), (stranger.id, 404)):
        assert api_env.client.post(
            org_url(bank, f"/users/{user_id}/reset-two-step"), headers=headers
        ).status_code == status
    assert _stored(api_env, stranger).mfa_enabled


def test_the_platform_helps_a_bank_whose_administrator_lost_the_phone(
    api_env, clock
):
    platform = api_env.user(api_env.bank(), "platform_admin")
    _, _, headers = _enrol(api_env, clock, platform)
    bank = api_env.bank()
    admin = api_env.user(bank, email="admin@example.com")
    member = api_env.user(bank, "viewer", email="viewer@example.com")
    _enrol(api_env, clock, admin)
    _enrol(api_env, clock, member)
    url = f"/api/v1/platform-admin/organizations/{bank}/admins/reset-two-step"

    # Only administrators. They help the other staff of their bank.
    for email, status in (
        ("viewer@example.com", 404), ("nobody@example.com", 404),
        ("Admin@example.com", 204),
    ):
        assert api_env.client.post(
            url, headers=headers, json={"email": email}
        ).status_code == status
    assert not _stored(api_env, admin).mfa_enabled
    assert _stored(api_env, member).mfa_enabled
    assert _actions(api_env, bank)[-1] == "user.two_step_reset"
    other = f"/api/v1/platform-admin/organizations/{uuid.uuid4()}/admins/reset-two-step"
    assert api_env.client.post(
        other, headers=headers, json={"email": "admin@example.com"}
    ).status_code == 404


def test_a_new_password_keeps_the_second_step(api_env, clock):
    bank = api_env.bank()
    admin = api_env.user(bank)
    _, _, headers = _enrol(api_env, clock, admin)
    member = api_env.user(bank, "analyst", email="a@example.com")
    _enrol(api_env, clock, member)
    temporary = api_env.client.post(
        org_url(bank, f"/users/{member.id}/reset-password"), headers=headers
    ).json()["temporary_password"]
    answer = _login(api_env, "a@example.com", password=temporary)
    assert answer.json() == {"detail": CODE_NEEDED}


# ---------- Switching the feature off ----------

def test_the_owner_can_switch_it_off_and_on_again(api_env, clock, monkeypatch):
    """Nobody is locked out, and the phones still work afterwards."""

    bank = api_env.bank()
    user = api_env.user(bank, email="a@example.com")
    secret, _, _ = _enrol(api_env, clock, user)
    newcomer = api_env.headers(bank)

    monkeypatch.setattr(get_settings(), "two_step_sign_in", False)
    assert _login(api_env, "a@example.com").status_code == 200
    # Also without the key, and for administrators who never set it up.
    monkeypatch.setattr(get_settings(), "mfa_encryption_key", "")
    assert _login(api_env, "a@example.com").status_code == 200
    assert api_env.client.get(
        org_url(bank, "/loans"), headers=newcomer
    ).status_code == 200
    me = api_env.client.get(f"{AUTH}/me", headers=newcomer).json()
    assert (me["mfa_available"], me["mfa_setup_required"]) == (False, False)

    monkeypatch.setattr(get_settings(), "mfa_encryption_key", "k" * 40)
    monkeypatch.setattr(get_settings(), "two_step_sign_in", True)
    assert _login(api_env, "a@example.com").json() == {"detail": CODE_NEEDED}
    assert _login(api_env, "a@example.com", _code(secret, clock)).status_code == 200


def test_it_is_on_unless_switched_off():
    from ccr.core.config import Settings

    def setting(**values):
        return Settings(
            _env_file=None, database_url="sqlite://", **values
        ).two_step_sign_in

    assert setting() is True
    assert setting(two_step_sign_in="off") is False
