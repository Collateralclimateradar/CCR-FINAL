
import pytest

from ccr.api.v1.audit import _sanitize_data


@pytest.mark.parametrize(
    "sensitive_key",
    [
        "accessToken",
        "refreshToken",
        "passwordHash",
        "clientSecret",
        "JWTSecret",
        "apiKey",
        "privateKey",
        "sessionId",
        "Authorization",
    ],
)
def test_sanitizes_camel_case_and_mixed_case_sensitive_keys(
    sensitive_key,
):
    data = {
        "externalRef": "SAFE-001",
        sensitive_key: "must-not-be-returned",
        "city": "Dubai",
    }

    sanitized = _sanitize_data(data)

    assert "externalRef" in sanitized
    assert sanitized["externalRef"] == "SAFE-001"
    assert sensitive_key not in sanitized
    assert sanitized["city"] == "Dubai"


def test_sanitizes_sensitive_keys_recursively():
    data = {
        "externalRef": "SAFE-001",
        "nested": {
            "accessToken": "must-not-be-returned",
            "city": "Dubai",
            "deeper": {
                "refreshToken": "must-not-be-returned",
                "region": "UAE",
            },
        },
    }

    sanitized = _sanitize_data(data)

    assert sanitized["externalRef"] == "SAFE-001"
    assert "accessToken" not in sanitized["nested"]
    assert sanitized["nested"]["city"] == "Dubai"
    assert "refreshToken" not in sanitized["nested"]["deeper"]
    assert sanitized["nested"]["deeper"]["region"] == "UAE"


def test_sanitizes_sensitive_keys_inside_lists():
    data = {
        "events": [
            {
                "accessToken": "must-not-be-returned",
                "action": "login",
            },
            {
                "passwordHash": "must-not-be-returned",
                "action": "update",
            },
        ]
    }

    sanitized = _sanitize_data(data)

    assert len(sanitized["events"]) == 2
    assert "accessToken" not in sanitized["events"][0]
    assert sanitized["events"][0]["action"] == "login"
    assert "passwordHash" not in sanitized["events"][1]
    assert sanitized["events"][1]["action"] == "update"


def test_preserves_non_sensitive_data_and_values():
    data = {
        "external_ref": "SAFE-001",
        "city": "Dubai",
        "amount": 125000,
        "is_synthetic": False,
        "metadata": None,
    }

    assert _sanitize_data(data) == data
