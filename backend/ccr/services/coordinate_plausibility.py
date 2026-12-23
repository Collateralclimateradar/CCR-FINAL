"""Plausibility checks for collateral coordinates.

These checks only warn. They never reject or alter a bank's record.
"""

from decimal import Decimal

from ccr.services.administrative_division import (
    AdministrativeDivisionResolutionError,
)
from ccr.services.uae_emirate_resolver import UAEEmirateResolver


def _in_uae(latitude: Decimal, longitude: Decimal) -> bool:
    """Use the same boundaries as climate screening."""

    try:
        UAEEmirateResolver().resolve(latitude=latitude, longitude=longitude)
    except AdministrativeDivisionResolutionError:
        return False
    return True


def find_coordinate_warning(
    country_code: str | None,
    latitude: Decimal | None,
    longitude: Decimal | None,
) -> tuple[str, str] | None:
    """Return a (code, message) warning for implausible UAE coordinates."""

    if latitude is None or longitude is None:
        return None

    # A record without a country is expected to be in CCR's market, the UAE.
    if country_code not in (None, "AE") or _in_uae(latitude, longitude):
        return None

    if _in_uae(longitude, latitude):
        return (
            "COORDINATES_POSSIBLY_SWAPPED",
            "Latitude and longitude look swapped. The point is in the UAE "
            "only when they are exchanged.",
        )

    return (
        "COORDINATES_OUTSIDE_COUNTRY",
        "The coordinates are outside the UAE. Check them. Climate screening "
        "can only use the emirate written in the record.",
    )
