"""Bots: many passwords, many accounts, many addresses."""

import threading
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import update
from sqlalchemy.orm import Session

from ccr.core import security
from ccr.core.config import Settings, get_settings
from ccr.models import LoginThrottle
from ccr.services import login_throttle, two_step
from tests.support import PASSWORD, org_url

LOGIN = "/api/v1/auth/login"
HEADER = "cf-connecting-ip"
OFFICE, BOT = "5.5.5.5", "9.9.9.9"


@pytest.fixture
def env(api_env, monkeypatch):
    monkeypatch.setattr(get_settings(), "client_address_header", HEADER)
    api_env.user(api_env.bank(), "viewer", email="cro@example.com")
    return api_env


def attempt(env, address, password="wrong", email="cro@example.com", **more):
    return env.client.post(
        LOGIN, headers={HEADER: address} if address else {},
        json={"email": email, "password": password, **more},
    ).status_code


def test_a_bot_is_blocked_but_does_not_lock_the_owner_out(env):
    answers = [attempt(env, BOT) for _ in range(40)]
    assert answers == [401] * 10 + [429] * 30
    # The right password does not help the bot either.
    assert attempt(env, BOT, PASSWORD) == 429
    assert attempt(env, OFFICE, PASSWORD) == 200


def test_one_address_cannot_try_many_accounts(env, monkeypatch):
    monkeypatch.setattr(login_throttle, "MAX_PER_ADDRESS", 15)
    answers = [attempt(env, BOT, email=f"u{i}@example.com") for i in range(20)]
    assert answers == [401] * 15 + [429] * 5
    assert attempt(env, OFFICE, PASSWORD) == 200


def test_staff_who_share_an_address_do_not_use_up_its_limit(env, monkeypatch):
    monkeypatch.setattr(login_throttle, "MAX_PER_ADDRESS", 3)
    assert [attempt(env, OFFICE, PASSWORD) for _ in range(9)] == [200] * 9


def test_many_addresses_together_are_limited_too(env, monkeypatch):
    monkeypatch.setattr(login_throttle, "MAX_PER_ACCOUNT", 15)
    assert attempt(env, OFFICE, PASSWORD) == 200

    answers = [attempt(env, f"9.9.{i}.1") for i in range(20)]
    assert answers == [401] * 15 + [429] * 5
    # The owner has signed in from the office before, so the office stays open.
    assert attempt(env, OFFICE, PASSWORD) == 200
    # It gets no more guesses than any other address.
    assert [attempt(env, OFFICE) for _ in range(12)] == [401] * 10 + [429] * 2


def test_a_known_address_is_forgotten_after_a_month(env, monkeypatch):
    monkeypatch.setattr(login_throttle, "MAX_PER_ACCOUNT", 2)
    assert attempt(env, OFFICE, PASSWORD) == 200
    with Session(env.engine) as db:
        db.execute(update(LoginThrottle).values(
            window_started_at=datetime.now(timezone.utc) - timedelta(minutes=16)
        ))
        db.commit()
    assert [attempt(env, f"9.9.{i}.1") for i in range(3)] == [401, 401, 429]
    assert attempt(env, OFFICE, PASSWORD) == 429


def test_an_ipv6_bot_cannot_change_its_address_freely(env):
    answers = [attempt(env, f"2001:db8:1:2::{i:x}") for i in range(1, 13)]
    assert answers == [401] * 10 + [429] * 2


@pytest.mark.parametrize("address", ["", "not-an-address", "1.2.3.4, 5.6.7.8"])
def test_without_a_usable_address_the_account_limit_applies(env, address):
    assert [attempt(env, address) for _ in range(11)] == [401] * 10 + [429]


def test_the_header_is_ignored_unless_the_server_is_told_to_trust_it(
    env, monkeypatch
):
    monkeypatch.setattr(get_settings(), "client_address_header", "")
    answers = [attempt(env, f"9.9.{i}.1") for i in range(11)]
    assert answers == [401] * 10 + [429]


def test_render_is_recognized(monkeypatch):
    def header():
        return Settings(
            _env_file=None, database_url="sqlite://"
        ).client_address_header

    monkeypatch.delenv("RENDER", raising=False)
    assert header() == ""
    monkeypatch.setenv("RENDER", "true")
    assert header() == HEADER


def test_codes_from_the_phone_are_limited_over_all_addresses(env, monkeypatch):
    """There are only a million codes, so more addresses give no more tries."""

    monkeypatch.setattr(get_settings(), "mfa_encryption_key", "k" * 40)
    user = env.user(env.bank("Two"), "viewer", email="mfa@example.com")
    headers = env.headers_for(user)
    secret = env.client.post(
        "/api/v1/auth/two-step/setup", headers=headers,
        json={"current_password": PASSWORD},
    ).json()["secret"]
    now = int(two_step._now()) // 30
    assert env.client.post(
        "/api/v1/auth/two-step/enable", headers=headers,
        json={"code": two_step.code_at(secret, now)},
    ).status_code == 200

    good = {two_step.code_at(secret, now + i) for i in range(-1, 4)}
    wrong = next(c for c in ("000000", "111111", "222222") if c not in good)
    answers = [
        attempt(env, f"9.9.{i}.1", PASSWORD, "mfa@example.com", code=wrong)
        for i in range(12)
    ]
    assert answers == [401] * 10 + [429] * 2


def test_bots_at_the_sign_in_do_not_stop_a_signed_in_user(env):
    user = env.user(env.bank("Three"), "viewer", email="in@example.com")
    for _ in range(12):
        attempt(env, None, email="in@example.com")
    changed = env.client.post(
        "/api/v1/auth/change-password", headers=env.headers_for(user),
        json={"current_password": PASSWORD,
              "new_password": "quiet-Lantern-73-orbit"},
    )
    assert changed.status_code == 200, changed.text


def test_a_flood_is_turned_away_instead_of_slowing_everybody(env, monkeypatch):
    # Every place is taken, as in a flood from thousands of addresses.
    monkeypatch.setattr(security, "_places", threading.BoundedSemaphore(1))
    security._places.acquire()
    refused = env.client.post(
        LOGIN, headers={HEADER: OFFICE},
        json={"email": "cro@example.com", "password": PASSWORD},
    )
    assert refused.status_code == 503
    assert refused.json()["detail"] == (
        "The server is busy. Try again in a few seconds."
    )
    assert refused.headers["retry-after"]
    # It was not checked, so it does not count.
    assert [attempt(env, OFFICE, PASSWORD) for _ in range(15)] == [503] * 15
    security._places.release()
    assert attempt(env, OFFICE, PASSWORD) == 200
    assert env.client.get(org_url(env.bank("Four"), "/loans")).status_code == 401
