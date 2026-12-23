"""Plausibility checks for collateral coordinates.

These checks only warn. They never reject or alter a bank's record.
"""

from decimal import Decimal

# Bounding box around the UAE mainland, islands and territorial waters.
_UAE_LATITUDE = (Decimal("22.4"), Decimal("26.6"))
_UAE_LONGITUDE = (Decimal("50.9"), Decimal("56.7"))


def _in_uae(latitude: Decimal, longitude: Decimal) -> bool:
    return (
        _UAE_LATITUDE[0] <= latitude <= _UAE_LATITUDE[1]
        and _UAE_LONGITUDE[0] <= longitude <= _UAE_LONGITUDE[1]
    )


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
        "The coordinates are outside the UAE, so climate screening will "
        "not cover this collateral.",
    )
