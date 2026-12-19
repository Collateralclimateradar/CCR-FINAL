
"""Tests for configurable climate screening freshness policy."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest

from ccr.services.climate_screening_lifecycle import (
    assess_climate_screening_lifecycle,
)


NOW = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)


def make_collateral():
    return SimpleNamespace(
        latitude=Decimal("25.204800"),
        longitude=Decimal("55.270800"),
    )


def make_screening(screened_at):
    return SimpleNamespace(
        latitude=Decimal("25.204800"),
        longitude=Decimal("55.270800"),
        screened_at=screened_at,
    )


def assess(screened_at, max_age_days):
    return assess_climate_screening_lifecycle(
        collateral=make_collateral(),
        latest_screening=make_screening(screened_at),
        max_age_days=max_age_days,
        now=NOW,
    )


def test_unconfigured_policy_reports_unknown_freshness():
    result = assess(
        NOW - timedelta(days=400),
        max_age_days=None,
    )

    assert result.freshness_status == "unknown"
    assert result.needs_screening is False
    assert result.screening_age_days == 400


def test_screening_within_configured_age_is_fresh():
    result = assess(
        NOW - timedelta(days=29),
        max_age_days=30,
    )

    assert result.freshness_status == "fresh"
    assert result.needs_screening is False
    assert result.screening_age_days == 29


def test_screening_older_than_configured_age_is_stale():
    result = assess(
        NOW - timedelta(days=31),
        max_age_days=30,
    )

    assert result.freshness_status == "stale"
    assert result.needs_screening is True
    assert result.screening_age_days == 31


def test_screening_exactly_at_maximum_age_is_fresh():
    result = assess(
        NOW - timedelta(days=30),
        max_age_days=30,
    )

    assert result.freshness_status == "fresh"
    assert result.needs_screening is False
    assert result.screening_age_days == 30


def test_screening_exceeding_maximum_age_by_one_second_is_stale():
    result = assess(
        NOW - timedelta(days=30, seconds=1),
        max_age_days=30,
    )

    assert result.freshness_status == "stale"
    assert result.needs_screening is True
    assert result.screening_age_days == 30


def test_future_screening_timestamp_reports_unknown():
    result = assess(
        NOW + timedelta(days=1),
        max_age_days=30,
    )

    assert result.freshness_status == "unknown"
    assert result.needs_screening is False
    assert result.screening_age_days is None


def test_naive_screening_timestamp_reports_unknown():
    naive_timestamp = datetime(2026, 12, 1, 12, 0)

    result = assess(
        naive_timestamp,
        max_age_days=30,
    )

    assert result.freshness_status == "unknown"
    assert result.needs_screening is False
    assert result.screening_age_days is None


def test_invalid_max_age_is_rejected():
    with pytest.raises(ValueError):
        assess(
            NOW - timedelta(days=10),
            max_age_days=0,
        )


def test_location_change_still_requires_screening_without_age_policy():
    collateral = make_collateral()
    collateral.latitude = Decimal("25.300000")

    result = assess_climate_screening_lifecycle(
        collateral=collateral,
        latest_screening=make_screening(NOW),
        max_age_days=None,
        now=NOW,
    )

    assert result.location_changed_since_last_screening is True
    assert result.needs_screening is True
    assert result.freshness_status == "unknown"


def test_missing_screening_requires_screening():
    result = assess_climate_screening_lifecycle(
        collateral=make_collateral(),
        latest_screening=None,
        max_age_days=30,
        now=NOW,
    )

    assert result.has_screening is False
    assert result.needs_screening is True
    assert result.freshness_status == "unknown"
    assert result.screening_age_days is None
