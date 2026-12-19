
"""Tests for organization-specific climate screening freshness policy."""

from types import SimpleNamespace

import pytest

from ccr.services.climate_screening_policy import (
    get_climate_screening_max_age_days,
)


def test_missing_policy_returns_none():
    organization = SimpleNamespace()

    assert get_climate_screening_max_age_days(organization) is None


def test_unconfigured_policy_returns_none():
    organization = SimpleNamespace(
        climate_screening_max_age_days=None
    )

    assert get_climate_screening_max_age_days(organization) is None


def test_returns_organization_specific_policy():
    organization = SimpleNamespace(
        climate_screening_max_age_days=30
    )

    assert get_climate_screening_max_age_days(organization) == 30


@pytest.mark.parametrize(
    "invalid_value",
    [0, -1, True, False, 30.5, "30"],
)
def test_rejects_invalid_policy_values(invalid_value):
    organization = SimpleNamespace(
        climate_screening_max_age_days=invalid_value
    )

    with pytest.raises(ValueError):
        get_climate_screening_max_age_days(organization)
