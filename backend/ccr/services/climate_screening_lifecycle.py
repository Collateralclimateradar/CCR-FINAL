
"""Determine whether a collateral needs a new location screening."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from ccr.services.uae_places import stated_emirate


MIN_LATITUDE = Decimal("-90")
MAX_LATITUDE = Decimal("90")
MIN_LONGITUDE = Decimal("-180")
MAX_LONGITUDE = Decimal("180")


@dataclass(frozen=True)
class ClimateScreeningLifecycleStatus:
    """Location and freshness status for one collateral."""

    has_screening: bool
    location_available: bool
    location_changed_since_last_screening: bool
    needs_screening: bool
    last_screened_at: datetime | None
    last_screened_latitude: float | None
    last_screened_longitude: float | None
    freshness_status: str
    screening_age_days: int | None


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


def _screening_age_days(
    screened_at: Any,
    now: datetime,
) -> int | None:
    """Return whole elapsed days for a valid timezone-aware timestamp."""

    if not isinstance(screened_at, datetime):
        return None

    if screened_at.tzinfo is None or screened_at.utcoffset() is None:
        return None

    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware.")

    elapsed = now - screened_at

    if elapsed.total_seconds() < 0:
        return None

    return elapsed.days


def _validate_max_age_days(max_age_days: int | None) -> None:
    """Reject invalid configured freshness periods."""

    if max_age_days is None:
        return

    if (
        isinstance(max_age_days, bool)
        or not isinstance(max_age_days, int)
        or max_age_days < 1
    ):
        raise ValueError("max_age_days must be a positive integer or None.")


def assess_climate_screening_lifecycle(
    *,
    collateral: Any,
    latest_screening: Any | None,
    max_age_days: int | None = None,
    now: datetime | None = None,
) -> ClimateScreeningLifecycleStatus:
    """Assess location changes and optional screening-age policy.

    Freshness meanings:
    - fresh: a configured age policy exists and the screening is within it.
    - stale: a configured age policy exists and the screening exceeds it.
    - unknown: no policy exists or the screening timestamp is unusable.

    latest_screening.stated_area is the emirate a screening took from the
    record instead of the coordinates. Correcting it is a location change.

    No expiry period is assumed when max_age_days is None.
    """

    _validate_max_age_days(max_age_days)

    current_time = now or datetime.now(timezone.utc)

    if current_time.tzinfo is None or current_time.utcoffset() is None:
        raise ValueError("now must be timezone-aware.")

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
            freshness_status="unknown",
            screening_age_days=None,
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

    stated_area = getattr(latest_screening, "stated_area", None)
    location_changed = (
        (
            stated_area is not None
            and stated_area
            != stated_emirate(
                getattr(collateral, "region", None),
                getattr(collateral, "country_code", None),
            )
        )
        or not location_available
        or screened_latitude is None
        or screened_longitude is None
        or current_latitude != screened_latitude
        or current_longitude != screened_longitude
    )

    last_screened_at = getattr(
        latest_screening,
        "screened_at",
        None,
    )

    age_days = _screening_age_days(
        last_screened_at,
        current_time,
    )

    freshness_status = "unknown"

    if max_age_days is not None and age_days is not None:
        elapsed = current_time - last_screened_at
        freshness_status = (
            "stale"
            if elapsed > timedelta(days=max_age_days)
            else "fresh"
        )

    is_stale = freshness_status == "stale"

    return ClimateScreeningLifecycleStatus(
        has_screening=True,
        location_available=location_available,
        location_changed_since_last_screening=location_changed,
        needs_screening=location_changed or is_stale,
        last_screened_at=last_screened_at,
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
        freshness_status=freshness_status,
        screening_age_days=age_days,
    )
