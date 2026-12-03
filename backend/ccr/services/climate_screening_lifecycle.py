
"""Determine whether a collateral needs a new location screening."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any


MIN_LATITUDE = Decimal("-90")
MAX_LATITUDE = Decimal("90")
MIN_LONGITUDE = Decimal("-180")
MAX_LONGITUDE = Decimal("180")


@dataclass(frozen=True)
class ClimateScreeningLifecycleStatus:
    """Location-based lifecycle status for one collateral."""

    has_screening: bool
    location_available: bool
    location_changed_since_last_screening: bool
    needs_screening: bool
    last_screened_at: datetime | None
    last_screened_latitude: float | None
    last_screened_longitude: float | None


def _as_decimal(value: Any) -> Decimal | None:
    """Convert finite coordinate values safely."""

    if value is None:
        return None

    try:
        number = Decimal(str(value))
    except (TypeError, ValueError, ArithmeticError, InvalidOperation):
        return None

    if not number.is_finite():
        return None

    return number


def _as_coordinate(
    value: Any,
    *,
    minimum: Decimal,
    maximum: Decimal,
) -> Decimal | None:
    """Convert a coordinate and validate its geographic range."""

    number = _as_decimal(value)

    if number is None or not minimum <= number <= maximum:
        return None

    return number


def assess_climate_screening_lifecycle(
    *,
    collateral: Any,
    latest_screening: Any | None,
) -> ClimateScreeningLifecycleStatus:
    """Check whether the latest screening matches current collateral location.

    No age-based expiry policy is applied. A new screening is needed when
    no previous screening exists, coordinates are unavailable or invalid,
    or the current coordinates differ from the stored screening coordinates.
    """

    current_latitude = _as_coordinate(
        getattr(collateral, "latitude", None),
        minimum=MIN_LATITUDE,
        maximum=MAX_LATITUDE,
    )
    current_longitude = _as_coordinate(
        getattr(collateral, "longitude", None),
        minimum=MIN_LONGITUDE,
        maximum=MAX_LONGITUDE,
    )

    location_available = (
        current_latitude is not None
        and current_longitude is not None
    )

    if latest_screening is None:
        return ClimateScreeningLifecycleStatus(
            has_screening=False,
            location_available=location_available,
            location_changed_since_last_screening=False,
            needs_screening=True,
            last_screened_at=None,
            last_screened_latitude=None,
            last_screened_longitude=None,
        )

    screened_latitude = _as_coordinate(
        getattr(latest_screening, "latitude", None),
        minimum=MIN_LATITUDE,
        maximum=MAX_LATITUDE,
    )
    screened_longitude = _as_coordinate(
        getattr(latest_screening, "longitude", None),
        minimum=MIN_LONGITUDE,
        maximum=MAX_LONGITUDE,
    )

    location_changed = (
        not location_available
        or screened_latitude is None
        or screened_longitude is None
        or current_latitude != screened_latitude
        or current_longitude != screened_longitude
    )

    return ClimateScreeningLifecycleStatus(
        has_screening=True,
        location_available=location_available,
        location_changed_since_last_screening=location_changed,
        needs_screening=location_changed,
        last_screened_at=getattr(
            latest_screening,
            "screened_at",
            None,
        ),
        last_screened_latitude=(
            float(screened_latitude)
            if screened_latitude is not None
            else None
        ),
        last_screened_longitude=(
            float(screened_longitude)
            if screened_longitude is not None
            else None
        ),
    )
