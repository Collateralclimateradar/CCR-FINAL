
"""HTTP client for the official ThinkHazard API.

This module retrieves published ThinkHazard screening information.
It does not calculate property-level risk or financial losses.
"""

import json
import math
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


DEFAULT_BASE_URL = "https://thinkhazard.org/en"
DEFAULT_TIMEOUT = 15
MAX_RESPONSE_BYTES = 2 * 1024 * 1024

_HAZARD_CODE_PATTERN = re.compile(r"^[A-Z]{2,3}$")
_DIVISION_CODE_PATTERN = re.compile(r"^[A-Z]{3}[A-Z0-9-]{0,29}$")


class ThinkHazardClientError(Exception):
    """Base exception for ThinkHazard client errors."""


class ThinkHazardUnavailableError(ThinkHazardClientError):
    """Raised when ThinkHazard cannot provide a usable response."""


class ThinkHazardResponseValidationError(ThinkHazardClientError):
    """Raised when the API response has an unexpected structure."""


class ThinkHazardClient:
    """Small, dependency-free client for ThinkHazard's documented API."""

    def __init__(
        self,
        *,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        if not isinstance(base_url, str) or not base_url.strip():
            raise ValueError(
                "base_url must be a valid HTTP or HTTPS URL."
            )

        try:
            parsed_url = urlsplit(base_url)
            hostname = parsed_url.hostname
            port = parsed_url.port
        except ValueError:
            raise ValueError(
                "base_url must be a valid HTTP or HTTPS URL."
            ) from None

        if (
            parsed_url.scheme.lower() not in {"http", "https"}
            or not hostname
            or parsed_url.username is not None
            or parsed_url.password is not None
            or parsed_url.query
            or parsed_url.fragment
            or any(character.isspace() for character in base_url)
            or (port is not None and not 1 <= port <= 65535)
        ):
            raise ValueError(
                "base_url must be a valid HTTP or HTTPS URL."
            )

        if isinstance(timeout, bool) or not isinstance(
            timeout, (int, float)
        ):
            raise ValueError(
                "timeout must be a positive finite number."
            )

        try:
            timeout_value = float(timeout)
        except (OverflowError, ValueError):
            raise ValueError(
                "timeout must be a positive finite number."
            ) from None

        if not math.isfinite(timeout_value) or timeout_value <= 0:
            raise ValueError(
                "timeout must be a positive finite number."
            )

        self.base_url = base_url.rstrip("/")
        self.timeout = timeout_value

    @staticmethod
    def _validate_division_code(
        division_code: int | str,
    ) -> int | str:
        """Accept legacy numeric IDs and modern provider string codes."""

        if isinstance(division_code, bool):
            raise ValueError(
                "division_code must be a positive integer or valid provider code."
            )

        if isinstance(division_code, int):
            if division_code <= 0:
                raise ValueError(
                    "division_code must be a positive integer or valid provider code."
                )
            return division_code

        if isinstance(division_code, str):
            if not _DIVISION_CODE_PATTERN.fullmatch(division_code):
                raise ValueError(
                    "division_code must be a positive integer or valid provider code."
                )
            return division_code

        raise ValueError(
            "division_code must be a positive integer or valid provider code."
        )

    @staticmethod
    def _validate_hazard_type(hazard_type: str) -> str:
        if (
            not isinstance(hazard_type, str)
            or not _HAZARD_CODE_PATTERN.fullmatch(hazard_type)
        ):
            raise ValueError(
                "hazard_type must be a valid uppercase ThinkHazard mnemonic."
            )

        return hazard_type

    def _get_json(self, path: str):
        """Retrieve and decode a size-limited JSON response."""

        if not isinstance(path, str) or not path.startswith("/"):
            raise ValueError(
                "API path must be an absolute relative path."
            )

        url = f"{self.base_url}{path}"
        request = Request(
            url,
            headers={
                "Accept": "application/json",
                "User-Agent": "ClimateGuardAI/1.0",
            },
            method="GET",
        )

        try:
            with urlopen(request, timeout=self.timeout) as response:
                status = getattr(response, "status", 200)

                if status != 200:
                    raise ThinkHazardUnavailableError(
                        f"ThinkHazard returned HTTP status {status}."
                    )

                headers = getattr(response, "headers", None)
                content_length = (
                    headers.get("Content-Length")
                    if headers is not None
                    else None
                )

                if content_length is not None:
                    try:
                        declared_size = int(content_length)
                    except (TypeError, ValueError):
                        declared_size = None

                    if declared_size is not None:
                        if declared_size < 0:
                            raise ThinkHazardResponseValidationError(
                                "ThinkHazard returned an invalid Content-Length."
                            )

                        if declared_size > MAX_RESPONSE_BYTES:
                            raise ThinkHazardResponseValidationError(
                                "ThinkHazard response exceeds the maximum allowed size."
                            )

                # Keep compatibility with response objects whose read()
                # method does not accept a size argument.
                payload = response.read()

                if not isinstance(payload, (bytes, bytearray)):
                    raise ThinkHazardResponseValidationError(
                        "ThinkHazard returned an invalid response body."
                    )

                if len(payload) > MAX_RESPONSE_BYTES:
                    raise ThinkHazardResponseValidationError(
                        "ThinkHazard response exceeds the maximum allowed size."
                    )

        except HTTPError as exc:
            raise ThinkHazardUnavailableError(
                f"ThinkHazard returned HTTP status {exc.code}."
            ) from exc
        except (URLError, TimeoutError, OSError) as exc:
            raise ThinkHazardUnavailableError(
                "Could not retrieve data from ThinkHazard."
            ) from exc

        try:
            return json.loads(payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ThinkHazardResponseValidationError(
                "ThinkHazard returned invalid JSON."
            ) from exc

    def get_all_hazards(
        self,
        division_code: int | str,
    ) -> list[dict]:
        """Retrieve all published hazard levels for one division."""

        code = self._validate_division_code(division_code)
        payload = self._get_json(f"/report/{code}.json")

        if not isinstance(payload, list):
            raise ThinkHazardResponseValidationError(
                "Expected a list of hazard results."
            )

        for item in payload:
            if not isinstance(item, dict):
                raise ThinkHazardResponseValidationError(
                    "Each hazard result must be an object."
                )

            hazard_type = item.get("hazardtype")
            hazard_level = item.get("hazardlevel")

            if not isinstance(hazard_type, dict) or not isinstance(
                hazard_level, dict
            ):
                raise ThinkHazardResponseValidationError(
                    "Hazard results must contain hazardtype and hazardlevel."
                )

            if (
                not isinstance(hazard_type.get("mnemonic"), str)
                or not hazard_type["mnemonic"].strip()
            ):
                raise ThinkHazardResponseValidationError(
                    "Hazard type mnemonic is missing."
                )

            if (
                not isinstance(hazard_level.get("mnemonic"), str)
                or not hazard_level["mnemonic"].strip()
            ):
                raise ThinkHazardResponseValidationError(
                    "Hazard level mnemonic is missing."
                )

        return payload

    def get_hazard_report(
        self,
        division_code: int | str,
        hazard_type: str,
    ) -> dict:
        """Retrieve the detailed report for one division and hazard."""

        code = self._validate_division_code(division_code)
        hazard = self._validate_hazard_type(hazard_type)

        payload = self._get_json(
            f"/report/{code}/{hazard}.json"
        )

        if not isinstance(payload, dict):
            raise ThinkHazardResponseValidationError(
                "Expected a detailed hazard report object."
            )

        category = payload.get("hazard_category")
        if not isinstance(category, dict):
            raise ThinkHazardResponseValidationError(
                "Hazard report is missing hazard_category."
            )

        hazard_level = category.get("hazard_level")
        if not isinstance(hazard_level, str) or not hazard_level.strip():
            raise ThinkHazardResponseValidationError(
                "Hazard report is missing its hazard level."
            )

        return payload

    def get_divisions_for_hazard(
        self,
        hazard_type: str,
    ) -> list[dict]:
        """Retrieve ThinkHazard's published division list for a hazard."""

        hazard = self._validate_hazard_type(hazard_type)
        payload = self._get_json(
            f"/admindiv_hazardsets/{hazard}.json"
        )

        if not isinstance(payload, list):
            raise ThinkHazardResponseValidationError(
                "Expected a list of administrative divisions."
            )

        for item in payload:
            if not isinstance(item, dict):
                raise ThinkHazardResponseValidationError(
                    "Each administrative division must be an object."
                )

            code = item.get("code")
            valid_code = (
                not isinstance(code, bool)
                and (
                    (
                        isinstance(code, int)
                        and code > 0
                    )
                    or (
                        isinstance(code, str)
                        and bool(_DIVISION_CODE_PATTERN.fullmatch(code))
                    )
                )
            )

            if not valid_code:
                raise ThinkHazardResponseValidationError(
                    "Administrative division has an invalid code."
                )

            name = item.get("name")
            if not isinstance(name, str) or not name.strip():
                raise ThinkHazardResponseValidationError(
                    "Administrative division is missing its name."
                )

        return payload
