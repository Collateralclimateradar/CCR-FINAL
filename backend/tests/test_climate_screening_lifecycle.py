
"""Unit tests for the climate screening lifecycle service."""

from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest

from ccr.services.climate_screening_lifecycle import (
    assess_climate_screening_lifecycle,
)


SCREENED_AT = datetime(
    2026, 1, 15, 10, 30, tzinfo=timezone.utc
)


def make_collateral(
    latitude=Decimal("25.204800"),
    longitude=Decimal("55.270800"),
):
    return SimpleNamespace(
        latitude=latitude,
        longitude=longitude,
    )


def make_screening(
    latitude=Decimal("25.204800"),
    longitude=Decimal("55.270800"),
):
    return SimpleNamespace(
        latitude=latitude,
        longitude=longitude,
        screened_at=SCREENED_AT,
    )


def test_no_previous_screening_requires_screening():
    result = assess_climate_screening_lifecycle(
        collateral=make_collateral(),
        latest_screening=None,
    )

    assert result.has_screening is False
    assert result.location_available is True
    assert result.location_changed_since_last_screening is False
    assert result.needs_screening is True
    assert result.last_screened_at is None
    assert result.last_screened_latitude is None
    assert result.last_screened_longitude is None


def test_no_previous_screening_without_coordinates():
    result = assess_climate_screening_lifecycle(
        collateral=make_collateral(None, None),
        latest_screening=None,
    )

    assert result.has_screening is False
    assert result.location_available is False
    assert result.needs_screening is True


def test_matching_coordinates_do_not_require_rescreening():
    result = assess_climate_screening_lifecycle(
        collateral=make_collateral(
            Decimal("25.204800"),
            Decimal("55.270800"),
        ),
        latest_screening=make_screening(
            25.2048,
            55.2708,
        ),
    )

    assert result.has_screening is True
    assert result.location_available is True
    assert result.location_changed_since_last_screening is False
    assert result.needs_screening is False
    assert result.last_screened_at == SCREENED_AT
    assert result.last_screened_latitude == 25.2048
    assert result.last_screened_longitude == 55.2708


@pytest.mark.parametrize(
    ("latitude", "longitude"),
    [
        (Decimal("25.300000"), Decimal("55.270800")),
        (Decimal("25.204800"), Decimal("55.400000")),
    ],
)
def test_changed_coordinates_require_rescreening(
    latitude,
    longitude,
):
    result = assess_climate_screening_lifecycle(
        collateral=make_collateral(latitude, longitude),
        latest_screening=make_screening(),
    )

    assert result.has_screening is True
    assert result.location_available is True
    assert result.location_changed_since_last_screening is True
    assert result.needs_screening is True


@pytest.mark.parametrize(
    ("latitude", "longitude"),
    [
        (None, Decimal("55.270800")),
        (Decimal("25.204800"), None),
        (None, None),
    ],
)
def test_missing_current_coordinates_require_rescreening(
    latitude,
    longitude,
):
    result = assess_climate_screening_lifecycle(
        collateral=make_collateral(latitude, longitude),
        latest_screening=make_screening(),
    )

    assert result.has_screening is True
    assert result.location_available is False
    assert result.location_changed_since_last_screening is True
    assert result.needs_screening is True


@pytest.mark.parametrize(
    ("latitude", "longitude"),
    [
        (None, Decimal("55.270800")),
        (Decimal("25.204800"), None),
        (None, None),
    ],
)
def test_missing_stored_screening_coordinates_require_rescreening(
    latitude,
    longitude,
):
    result = assess_climate_screening_lifecycle(
        collateral=make_collateral(),
        latest_screening=make_screening(latitude, longitude),
    )

    assert result.has_screening is True
    assert result.location_changed_since_last_screening is True
    assert result.needs_screening is True


@pytest.mark.parametrize(
    "invalid_coordinate",
    [
        "not-a-number",
        "NaN",
        "Infinity",
        "-Infinity",
    ],
)
def test_invalid_current_coordinates_are_unavailable(
    invalid_coordinate,
):
    result = assess_climate_screening_lifecycle(
        collateral=make_collateral(
            invalid_coordinate,
            Decimal("55.270800"),
        ),
        latest_screening=make_screening(),
    )

    assert result.location_available is False
    assert result.location_changed_since_last_screening is True
    assert result.needs_screening is True


@pytest.mark.parametrize(
    "invalid_coordinate",
    [
        "not-a-number",
        "NaN",
        "Infinity",
        "-Infinity",
    ],
)
def test_invalid_stored_coordinates_require_rescreening(
    invalid_coordinate,
):
    result = assess_climate_screening_lifecycle(
        collateral=make_collateral(),
        latest_screening=make_screening(
            invalid_coordinate,
            Decimal("55.270800"),
        ),
    )

    assert result.location_changed_since_last_screening is True
    assert result.needs_screening is True


@pytest.mark.parametrize(
    ("latitude", "longitude"),
    [
        (Decimal("90.000001"), Decimal("55.270800")),
        (Decimal("-90.000001"), Decimal("55.270800")),
        (Decimal("25.204800"), Decimal("180.000001")),
        (Decimal("25.204800"), Decimal("-180.000001")),
    ],
)
def test_out_of_range_current_coordinates_are_unavailable(
    latitude,
    longitude,
):
    result = assess_climate_screening_lifecycle(
        collateral=make_collateral(latitude, longitude),
        latest_screening=make_screening(),
    )

    assert result.location_available is False
    assert result.location_changed_since_last_screening is True
    assert result.needs_screening is True


@pytest.mark.parametrize(
    ("latitude", "longitude"),
    [
        (Decimal("91"), Decimal("55.270800")),
        (Decimal("-91"), Decimal("55.270800")),
        (Decimal("25.204800"), Decimal("181")),
        (Decimal("25.204800"), Decimal("-181")),
    ],
)
def test_out_of_range_stored_coordinates_require_rescreening(
    latitude,
    longitude,
):
    result = assess_climate_screening_lifecycle(
        collateral=make_collateral(),
        latest_screening=make_screening(latitude, longitude),
    )

    assert result.location_changed_since_last_screening is True
    assert result.needs_screening is True


def test_valid_geographic_boundaries_are_accepted():
    result = assess_climate_screening_lifecycle(
        collateral=make_collateral(90, 180),
        latest_screening=make_screening(90, 180),
    )

    assert result.location_available is True
    assert result.location_changed_since_last_screening is False
    assert result.needs_screening is False


def test_screening_age_alone_does_not_trigger_rescreening():
    result = assess_climate_screening_lifecycle(
        collateral=make_collateral(),
        latest_screening=make_screening(),
    )

    # No expiry period is assumed without a bank-approved policy.
    assert result.needs_screening is False
    assert result.last_screened_at == SCREENED_AT
