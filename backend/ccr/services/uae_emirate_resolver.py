"""Resolve UAE coordinates to ThinkHazard administrative divisions.

The emirate boundaries ship with the server (ccr/data/uae_emirates.json, which
also states their source and license). A remote boundary service was used
before, and all screening stopped when it dropped the UAE.

ThinkHazard division IDs are sourced from the official
GFDRR/thinkhazard support_tools/API_parse/ADM1_TH.csv dataset.
"""

import json
from functools import lru_cache
from pathlib import Path

from ccr.services.administrative_division import (
    AdministrativeDivision,
    AdministrativeDivisionNotFoundError,
    AdministrativeDivisionResolutionError,
)
from ccr.services.climate_data_provider import (
    ClimateDataValidationError,
    validate_coordinates,
)

BOUNDARIES_PATH = Path(__file__).parent.parent / "data" / "uae_emirates.json"

THINKHAZARD_CODES = {
    "Abu Dhabi": 3173,
    "Ajman": 149626,
    "Dubai": 3177,
    "Fujairah": 149627,
    "Ras Al Khaimah": 3179,
    "Sharjah": 3180,
    "Umm Al Quwain": 3181,
}

Ring = list[list[float]]
Box = tuple[float, float, float, float]


class UAEEmirateResolverError(AdministrativeDivisionResolutionError):
    """The coordinates are not usable."""


@lru_cache(maxsize=1)
def _load_boundaries() -> list[tuple[str, Box, list[Ring]]]:
    """Every polygon with its emirate and the box around it.

    A polygon is an outer ring, then any holes.
    """

    with BOUNDARIES_PATH.open(encoding="utf-8") as file:
        emirates = json.load(file)["emirates"]

    boundaries = []
    for emirate, polygons in emirates.items():
        for polygon in polygons:
            xs, ys = zip(*polygon[0])
            box = (min(xs), min(ys), max(xs), max(ys))
            boundaries.append((emirate, box, polygon))
    return boundaries


def _is_inside(polygon: list[Ring], longitude: float, latitude: float) -> bool:
    """Count the edges east of the point. Holes cancel the outer ring."""

    inside = False
    for ring in polygon:
        for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
            if (y1 > latitude) != (y2 > latitude) and longitude < (
                x1 + (latitude - y1) * (x2 - x1) / (y2 - y1)
            ):
                inside = not inside
    return inside


class UAEEmirateResolver:
    """Find the emirate that contains a point, without any network call."""

    def resolve(
        self,
        *,
        latitude: float,
        longitude: float,
    ) -> AdministrativeDivision:
        """Return the ThinkHazard division containing the supplied point."""

        try:
            lat, lon = validate_coordinates(latitude, longitude)
        except ClimateDataValidationError as exc:
            raise UAEEmirateResolverError(str(exc)) from exc

        for emirate, (west, south, east, north), polygon in _load_boundaries():
            if (
                west <= lon <= east
                and south <= lat <= north
                and _is_inside(polygon, lon, lat)
            ):
                return self.resolve_name(emirate)

        raise AdministrativeDivisionNotFoundError(
            "Coordinates do not match a UAE emirate boundary."
        )

    def resolve_name(self, emirate: str) -> AdministrativeDivision:
        """Return the ThinkHazard division of an emirate."""

        if emirate not in THINKHAZARD_CODES:
            raise AdministrativeDivisionNotFoundError(
                "This is not the name of a UAE emirate."
            )

        return AdministrativeDivision(
            code=THINKHAZARD_CODES[emirate],
            name=emirate,
            country="United Arab Emirates",
            admin1=emirate,
        )
