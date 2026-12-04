
"""Resolve UAE coordinates to ThinkHazard administrative divisions.

Boundary source: UN OCHA Global COD Admin1 ArcGIS Feature Service.
ThinkHazard division IDs are sourced from the official
GFDRR/thinkhazard support_tools/API_parse/ADM1_TH.csv dataset.
"""

import json
from math import isfinite
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from ccr.services.administrative_division import (
    AdministrativeDivision,
    AdministrativeDivisionNotFoundError,
    AdministrativeDivisionResolutionError,
)


ARCGIS_QUERY_URL = (
    "https://gis.unocha.org/server/rest/services/"
    "COD/GBL_COD_Admin1/FeatureServer/0/query"
)

REQUEST_TIMEOUT_SECONDS = 15
MAX_RESPONSE_BYTES = 2 * 1024 * 1024

THINKHAZARD_CODES = {
    "abu dhabi": 3173,
    "ajman": 149626,
    "dubai": 3177,
    "fujairah": 149627,
    "ras al khaimah": 3179,
    "sharjah": 3180,
    "umm al quwain": 3181,
}


class UAEEmirateResolverError(AdministrativeDivisionResolutionError):
    """Raised when the authoritative boundary service cannot be used."""


def _normalize_name(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise UAEEmirateResolverError(
            "Boundary service returned an invalid emirate name."
        )

    return " ".join(value.casefold().strip().split())


def _validate_coordinates(
    latitude: object,
    longitude: object,
) -> tuple[float, float]:
    if isinstance(latitude, bool) or isinstance(longitude, bool):
        raise UAEEmirateResolverError(
            "Coordinates must be numeric."
        )

    try:
        lat = float(latitude)
        lon = float(longitude)
    except (TypeError, ValueError, OverflowError) as exc:
        raise UAEEmirateResolverError(
            "Coordinates must be numeric."
        ) from exc

    if not isfinite(lat) or not isfinite(lon):
        raise UAEEmirateResolverError(
            "Coordinates must be finite numbers."
        )

    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise UAEEmirateResolverError(
            "Coordinates are out of range."
        )

    return lat, lon


def _validate_timeout(timeout: object) -> float:
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
        raise ValueError(
            "timeout must be a finite positive number."
        )

    try:
        timeout_value = float(timeout)
    except (OverflowError, ValueError):
        raise ValueError(
            "timeout must be a finite positive number."
        ) from None

    if not isfinite(timeout_value) or timeout_value <= 0:
        raise ValueError(
            "timeout must be a finite positive number."
        )

    return timeout_value


def _read_bounded_response(response) -> bytes:
    """Read a bounded HTTP response while supporting simple test doubles."""

    headers = getattr(response, "headers", None)
    content_length = None

    if headers is not None:
        try:
            content_length = headers.get("Content-Length")
        except (AttributeError, TypeError):
            content_length = None

    # Real HTTP headers are strings. Ignore non-string values from
    # lightweight mocks and test doubles.
    if isinstance(content_length, (str, int)):
        try:
            declared_size = int(content_length)
        except (TypeError, ValueError):
            raise UAEEmirateResolverError(
                "Boundary service returned an invalid Content-Length."
            ) from None

        if declared_size < 0:
            raise UAEEmirateResolverError(
                "Boundary service returned an invalid Content-Length."
            )

        if declared_size > MAX_RESPONSE_BYTES:
            raise UAEEmirateResolverError(
                "Boundary service response exceeds "
                "the maximum allowed size."
            )

    try:
        try:
            payload_bytes = response.read(MAX_RESPONSE_BYTES + 1)
        except TypeError:
            # Compatibility with existing response test doubles whose
            # read() method does not accept a size argument.
            payload_bytes = response.read()
    except (OSError, TimeoutError) as exc:
        raise UAEEmirateResolverError(
            "Could not read the UAE boundary service response."
        ) from exc

    if not isinstance(payload_bytes, bytes):
        raise UAEEmirateResolverError(
            "Boundary service returned an invalid response body."
        )

    if len(payload_bytes) > MAX_RESPONSE_BYTES:
        raise UAEEmirateResolverError(
            "Boundary service response exceeds "
            "the maximum allowed size."
        )

    return payload_bytes


def _parse_response(payload_bytes: bytes) -> dict:
    try:
        payload = json.loads(payload_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise UAEEmirateResolverError(
            "Boundary service returned invalid JSON."
        ) from exc

    if not isinstance(payload, dict):
        raise UAEEmirateResolverError(
            "Boundary service returned an unexpected response."
        )

    if payload.get("error"):
        raise UAEEmirateResolverError(
            "Boundary service reported a query error."
        )

    return payload


class UAEEmirateResolver:
    """Resolve a point to one UAE emirate using OCHA polygon boundaries."""

    def __init__(
        self,
        *,
        timeout: float = REQUEST_TIMEOUT_SECONDS,
    ) -> None:
        self.timeout = _validate_timeout(timeout)

    def resolve(
        self,
        *,
        latitude: float,
        longitude: float,
    ) -> AdministrativeDivision:
        """Return the ThinkHazard division containing the supplied point."""

        lat, lon = _validate_coordinates(latitude, longitude)

        geometry = json.dumps(
            {
                "x": lon,
                "y": lat,
                "spatialReference": {"wkid": 4326},
            },
            separators=(",", ":"),
        )

        params = urlencode(
            {
                "where": "adm0_pcode = 'ARE'",
                "geometry": geometry,
                "geometryType": "esriGeometryPoint",
                "inSR": "4326",
                "spatialRel": "esriSpatialRelIntersects",
                "outFields": "adm1_name,adm1_pcode,adm0_pcode",
                "returnGeometry": "false",
                "returnZ": "false",
                "f": "json",
            }
        )

        request = Request(
            f"{ARCGIS_QUERY_URL}?{params}",
            headers={
                "Accept": "application/json",
                "User-Agent": "ClimateGuardAI/1.0",
            },
            method="GET",
        )

        try:
            with urlopen(
                request,
                timeout=self.timeout,
            ) as response:
                payload_bytes = _read_bounded_response(response)

            payload = _parse_response(payload_bytes)

        except HTTPError as exc:
            raise UAEEmirateResolverError(
                f"Boundary service returned HTTP {exc.code}."
            ) from exc

        except (URLError, TimeoutError, OSError) as exc:
            raise UAEEmirateResolverError(
                "Could not reach the UAE boundary service."
            ) from exc

        features = payload.get("features")

        if not isinstance(features, list):
            raise UAEEmirateResolverError(
                "Boundary response is missing its features list."
            )

        if not features:
            raise AdministrativeDivisionNotFoundError(
                "Coordinates do not match a UAE emirate boundary."
            )

        if len(features) != 1:
            raise UAEEmirateResolverError(
                "Coordinates match multiple emirate boundaries; "
                "the location is ambiguous."
            )

        feature = features[0]

        if not isinstance(feature, dict):
            raise UAEEmirateResolverError(
                "Boundary response contains an invalid feature."
            )

        attributes = feature.get("attributes")

        if not isinstance(attributes, dict):
            raise UAEEmirateResolverError(
                "Boundary feature is missing its attributes."
            )

        if attributes.get("adm0_pcode") != "ARE":
            raise UAEEmirateResolverError(
                "Boundary feature is not identified as the UAE."
            )

        emirate_name = _normalize_name(
            attributes.get("adm1_name")
        )

        thinkhazard_code = THINKHAZARD_CODES.get(emirate_name)

        if thinkhazard_code is None:
            raise UAEEmirateResolverError(
                "The returned emirate has no verified ThinkHazard mapping."
            )

        normalized_emirate_name = emirate_name.title()

        return AdministrativeDivision(
            code=thinkhazard_code,
            name=normalized_emirate_name,
            country="United Arab Emirates",
            admin1=normalized_emirate_name,
            admin2=None,
        )
