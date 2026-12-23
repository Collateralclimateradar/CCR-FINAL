
"""ThinkHazard implementation of the CCR climate data provider contract.

This adapter connects:
- An injected administrative-division resolver.
- The ThinkHazard HTTP client.
- The ThinkHazard response normalizer.

It does not calculate property-level risk or financial losses.
"""

from datetime import datetime, timezone

from ccr.services.administrative_division import (
    AdministrativeDivisionNotFoundError,
    AdministrativeDivisionResolutionError,
    AdministrativeDivisionResolver,
    validate_administrative_division,
)
from ccr.services.climate_data_provider import (
    STATED_AREA_LEVEL,
    ClimateDataNotCoveredError,
    ClimateDataProvider,
    ClimateDataUnavailableError,
    ClimateDataValidationError,
    ClimateHazard,
    ClimateHazardResult,
    validate_coordinates,
)
from ccr.services.thinkhazard_client import (
    ThinkHazardClient,
    ThinkHazardClientError,
    ThinkHazardUnavailableError,
)
from ccr.services.thinkhazard_normalizer import (
    ThinkHazardNormalizationError,
    normalize_thinkhazard_results,
)


class ThinkHazardProvider(ClimateDataProvider):
    """Retrieve and normalize ThinkHazard data for geographic locations."""

    def __init__(
        self,
        *,
        client: ThinkHazardClient,
        division_resolver: AdministrativeDivisionResolver,
    ) -> None:
        if not isinstance(client, ThinkHazardClient):
            raise TypeError("client must be a ThinkHazardClient.")

        if division_resolver is None:
            raise TypeError("division_resolver cannot be None.")

        self._client = client
        self._division_resolver = division_resolver

        # A provider lives for one request. Hazard levels are published per
        # division, so one response serves every collateral in that division.
        self._responses: dict[int | str, tuple[list[dict], datetime]] = {}

    @property
    def name(self) -> str:
        """Return the stable provider identifier."""

        return "thinkhazard"

    def assess_location(
        self,
        *,
        latitude: float,
        longitude: float,
        hazards: tuple[ClimateHazard, ...],
    ) -> list[ClimateHazardResult]:
        """Retrieve normalized hazard classifications for one location."""

        return self._assess(
            latitude=latitude,
            longitude=longitude,
            hazards=hazards,
            stated_area=None,
        )

    def assess_stated_area(
        self,
        *,
        area: str,
        latitude: float,
        longitude: float,
        hazards: tuple[ClimateHazard, ...],
    ) -> list[ClimateHazardResult]:
        """Classify the area a record names instead of the area of its point.

        The results keep the recorded coordinates, and their administrative
        level says that the area was stated and not located.
        """

        return self._assess(
            latitude=latitude,
            longitude=longitude,
            hazards=hazards,
            stated_area=area,
        )

    def _assess(
        self,
        *,
        latitude: float,
        longitude: float,
        hazards: tuple[ClimateHazard, ...],
        stated_area: str | None,
    ) -> list[ClimateHazardResult]:
        try:
            lat, lon = validate_coordinates(latitude, longitude)
        except ClimateDataValidationError:
            raise

        if not isinstance(hazards, tuple) or any(
            not isinstance(hazard, ClimateHazard)
            for hazard in hazards
        ):
            raise ClimateDataValidationError(
                "hazards must be a tuple of ClimateHazard values."
            )

        if not hazards:
            return []

        try:
            if stated_area is None:
                division = self._division_resolver.resolve(
                    latitude=lat,
                    longitude=lon,
                )
            else:
                division = self._division_resolver.resolve_name(stated_area)
        except AdministrativeDivisionNotFoundError as exc:
            raise ClimateDataNotCoveredError(
                "No supported ThinkHazard administrative division "
                "was found for this location."
            ) from exc
        except AdministrativeDivisionResolutionError as exc:
            raise ClimateDataUnavailableError(
                "Administrative division resolution is temporarily unavailable."
            ) from exc

        try:
            division = validate_administrative_division(division)
        except AdministrativeDivisionResolutionError as exc:
            raise ClimateDataValidationError(
                "The administrative division resolver returned "
                "invalid data."
            ) from exc

        try:
            if division.code not in self._responses:
                payload = self._client.get_all_hazards(division.code)
                self._responses[division.code] = (
                    payload,
                    datetime.now(timezone.utc),
                )
            payload, retrieved_at = self._responses[division.code]
        except ThinkHazardUnavailableError as exc:
            raise ClimateDataUnavailableError(
                "ThinkHazard is temporarily unavailable."
            ) from exc
        except ThinkHazardClientError as exc:
            raise ClimateDataValidationError(
                "ThinkHazard returned an invalid response."
            ) from exc

        if stated_area is not None:
            administrative_area = division.name
            administrative_level = STATED_AREA_LEVEL
        elif division.admin2:
            administrative_area = division.name
            administrative_level = "admin2"
        elif division.admin1:
            administrative_area = division.admin1
            administrative_level = "admin1"
        else:
            administrative_area = division.name
            administrative_level = "provider_division"

        try:
            return normalize_thinkhazard_results(
                payload,
                division_code=division.code,
                latitude=lat,
                longitude=lon,
                retrieved_at=retrieved_at,
                hazards=hazards,
                administrative_area=administrative_area,
                administrative_level=administrative_level,
            )
        except ThinkHazardNormalizationError as exc:
            raise ClimateDataValidationError(
                "ThinkHazard data could not be normalized."
            ) from exc
