
"""Tests for reading organization climate screening policy settings."""

import uuid

import pytest


def policy_url(organization_id):
    return (
        f"/api/v1/organizations/{organization_id}"
        "/climate-screening-policy"
    )


@pytest.mark.parametrize("role", ["admin", "analyst", "viewer"])
def test_authenticated_bank_user_can_read_own_policy(
    policy_settings_client,
    role,
):
    client, engine = policy_settings_client
    organization_id, headers = create_user(
        client,
        engine,
        role,
    )

    response = client.patch(
        policy_url(organization_id),
        json={"max_age_days": 45},
        headers=headers,
    )
    assert response.status_code == 200, response.text

    response = client.get(
        policy_url(organization_id),
        headers=headers,
    )

    assert response.status_code == 200, response.text
    assert response.json() == {
        "organization_id": organization_id,
        "max_age_days": 45,
    }


def test_read_policy_returns_null_when_not_configured(
    policy_settings_client,
):
    client, engine = policy_settings_client
    organization_id, headers = create_user(
        client,
        engine,
        "admin",
    )

    response = client.get(
        policy_url(organization_id),
        headers=headers,
    )

    assert response.status_code == 200, response.text
    assert response.json() == {
        "organization_id": organization_id,
        "max_age_days": None,
    }


def test_user_cannot_read_another_organization_policy(
    policy_settings_client,
):
    client, engine = policy_settings_client

    _, headers = create_user(
        client,
        engine,
        "admin",
    )
    other_organization_id, _ = create_user(
        client,
        engine,
        "admin",
    )

    response = client.get(
        policy_url(other_organization_id),
        headers=headers,
    )

    assert response.status_code == 404


def test_read_policy_requires_authentication(
    policy_settings_client,
):
    client, engine = policy_settings_client
    organization_id, _ = create_user(
        client,
        engine,
        "admin",
    )

    response = client.get(policy_url(organization_id))

    assert response.status_code == 401
