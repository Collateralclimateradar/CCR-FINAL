"""ThinkHazard levels for the UAE, with a coastal level for the point itself.

ThinkHazard gives one level for a whole emirate. Its results are used as they
are. Only the coastal result is replaced, and only where the flood map has a
usable value for the recorded coordinates.
"""

from dataclasses import replace
from datetime import datetime

from ccr.services.climate_data_provider import (
    ClimateHazard,
    ClimateHazardResult,
)
from ccr.services.coastal_flood_map import CoastalFloodMap
from ccr.services.thinkhazard_provider import ThinkHazardProvider

COASTAL_SOURCE = "deltares"
COASTAL_REFERENCE_URL = (
    "https://microsoft.github.io/AIforEarthDataSets/data/deltares-floods.html"
)


class UAEClimateProvider(ThinkHazardProvider):
    """ThinkHazard, and the coastal flood map for points it can describe."""

    def refine_to_point(
        self,
        results: list[ClimateHazardResult],
        *,
        latitude: float,
        longitude: float,
    ) -> list[ClimateHazardResult]:
        """Replace the coastal result when the map has a value for the point.

        Call this only with coordinates that agree with the record.
        """

        return [
            self._coastal_at_point(result, latitude, longitude)
            if result.hazard is ClimateHazard.COASTAL
            else result
            for result in results
        ]

    def _coastal_at_point(
        self,
        result: ClimateHazardResult,
        latitude: float,
        longitude: float,
    ) -> ClimateHazardResult:
        coast = CoastalFloodMap()
        found = coast.find(latitude=latitude, longitude=longitude)
        if found is None:
            return result

        level, category = found
        return replace(
            result,
            source=COASTAL_SOURCE,
            level=level,
            raw_category=category,
            retrieved_at=datetime.fromisoformat(coast.about["retrieved_at"]),
            reference_url=COASTAL_REFERENCE_URL,
            assessment_scope="point",
        )
