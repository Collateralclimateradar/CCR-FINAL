
"""Mocked integration tests for UAE ThinkHazard screening.

These tests verify the complete application flow:
UAE coordinates -> ArcGIS emirate resolution -> ThinkHazard division
lookup -> normalized climate hazard results.

External services are mocked. No live network requests are made.
"""

import json
from urllib.parse import parse_qs, urlsplit

import pytest

from ccr.services.climate_data_provider import (
    ClimateHazard,
    HazardLevel,
)
from ccr.services.thinkhazard_client import ThinkHazardClient
from ccr.services.thinkhazard_provider import ThinkHazardProvider
from ccr.services.uae_emirate_resolver import UAEEmirateResolver


TEST_LATITUDE = 25.2
TEST_LONGITUDE = 55.3

RESOLVER_TIMEOUT = 7.5
CLIENT_TIMEOUT = 9.5

EMIRATES = [
    ("Abu Dhabi", 3173),
    ("Ajman", 149626),
    ("Dubai", 3177),
    ("Fujairah", 149627),
    ("Ras Al Khaimah", 3179),
    ("Sharjah", 3180),
    ("Umm Al Quwain", 3181),
]


class FakeResponse:
    """Minimal HTTP response test double."""

    def __init__(self, payload):
        self.payload = json.dumps(payload).encode("utf-8")
        self.status = 200
        self.headers = {}

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def read(self):
        return self.payload


def arcgis_payload(emirate_name):
    """Build a mocked ArcGIS response for one UAE emirate."""

    return {
        "features": [
            {
                "attributes": {
                    "adm1_name": emirate_name,
                    "adm1_pcode": "ARE",
                    "adm0_pcode": "ARE",
                }
            }
        ]
    }


def thinkhazard_payload():
    """Build a representative ThinkHazard response."""

    return [
        {
            "hazardtype": {
                "mnemonic": "FL",
                "hazardtype": "River flood",
            },
            "hazardlevel": {
                "mnemonic": "HIG",
                "title": "High",
            },
        },
        {
            "hazardtype": {
                "mnemonic": "CF",
                "hazardtype": "Coastal flood",
            },
            "hazardlevel": {
                "mnemonic": "MED",
                "title": "Medium",
            },
        },
        {
            "hazardtype": {
                "mnemonic": "EH",
                "hazardtype": "Extreme heat",
            },
            "hazardlevel": {
                "mnemonic": "LOW",
                "title": "Low",
            },
        },
    ]


def decode_request_parameters(request):
    """Decode query parameters from an urllib Request."""

    return parse_qs(urlsplit(request.full_url).query)


@pytest.mark.parametrize(
    "emirate_name,expected_code",
    EMIRATES,
)
def test_full_uae_thinkhazard_provider_flow(
    monkeypatch,
    emirate_name,
    expected_code,
):
    """Verify the complete mocked UAE-to-ThinkHazard integration flow."""

    captured = {
        "boundary_request": None,
        "boundary_timeout": None,
        "thinkhazard_request": None,
        "thinkhazard_timeout": None,
    }

    def fake_boundary_urlopen(request, timeout):
        captured["boundary_request"] = request
        captured["boundary_timeout"] = timeout

        return FakeResponse(arcgis_payload(emirate_name))

    def fake_thinkhazard_urlopen(request, timeout):
        captured["thinkhazard_request"] = request
        captured["thinkhazard_timeout"] = timeout

        return FakeResponse(thinkhazard_payload())

    monkeypatch.setattr(
        "ccr.services.uae_emirate_resolver.urlopen",
        fake_boundary_urlopen,
    )

    monkeypatch.setattr(
        "ccr.services.thinkhazard_client.urlopen",
        fake_thinkhazard_urlopen,
    )

    resolver = UAEEmirateResolver(
        timeout=RESOLVER_TIMEOUT,
    )

    client = ThinkHazardClient(
        timeout=CLIENT_TIMEOUT,
    )

    provider = ThinkHazardProvider(
        client=client,
        division_resolver=resolver,
    )

    results = provider.assess_location(
        latitude=TEST_LATITUDE,
        longitude=TEST_LONGITUDE,
        hazards=(
            ClimateHazard.FLOOD,
            ClimateHazard.COASTAL,
            ClimateHazard.EXTREME_HEAT,
        ),
    )

    # ---------------------------------------------------------------
    # Normalized hazard results
    # ---------------------------------------------------------------

    assert len(results) == 3

    results_by_hazard = {
        result.hazard: result
        for result in results
    }

    assert (
        results_by_hazard[ClimateHazard.FLOOD].level
        == HazardLevel.HIGH
    )

    assert (
        results_by_hazard[ClimateHazard.COASTAL].level
        == HazardLevel.MODERATE
    )

    assert (
        results_by_hazard[ClimateHazard.EXTREME_HEAT].level
        == HazardLevel.LOW
    )

    for result in results:
        assert result.source == "thinkhazard"
        assert result.assessment_scope == "administrative_area"
        assert result.administrative_area == emirate_name
        assert result.administrative_level == "admin1"
        assert result.latitude == TEST_LATITUDE
        assert result.longitude == TEST_LONGITUDE

    # ---------------------------------------------------------------
    # ArcGIS boundary request
    # ---------------------------------------------------------------

    boundary_request = captured["boundary_request"]

    assert boundary_request is not None
    assert captured["boundary_timeout"] == RESOLVER_TIMEOUT

    boundary_params = decode_request_parameters(
        boundary_request,
    )

    assert boundary_params["where"] == [
        "adm0_pcode = 'ARE'"
    ]

    assert boundary_params["geometryType"] == [
        "esriGeometryPoint"
    ]

    assert boundary_params["inSR"] == ["4326"]
    assert boundary_params["spatialRel"] == [
        "esriSpatialRelIntersects"
    ]

    assert boundary_params["outFields"] == [
        "adm1_name,adm1_pcode,adm0_pcode"
    ]

    assert boundary_params["returnGeometry"] == ["false"]

    # Verify the actual point sent to ArcGIS.
    geometry = json.loads(
        boundary_params["geometry"][0]
    )

    assert geometry == {
        "x": TEST_LONGITUDE,
        "y": TEST_LATITUDE,
        "spatialReference": {
            "wkid": 4326,
        },
    }

    # Verify the boundary request method and headers.
    assert boundary_request.get_method() == "GET"

    assert (
        boundary_request.get_header("Accept")
        == "application/json"
    )

    assert boundary_request.get_header("User-agent")

    # ---------------------------------------------------------------
    # ThinkHazard request
    # ---------------------------------------------------------------

    thinkhazard_request = captured["thinkhazard_request"]

    assert thinkhazard_request is not None
    assert captured["thinkhazard_timeout"] == CLIENT_TIMEOUT

    thinkhazard_url = thinkhazard_request.full_url

    assert thinkhazard_url.endswith(
        f"/report/{expected_code}.json"
    )

    assert thinkhazard_request.get_method() == "GET"

    assert (
        thinkhazard_request.get_header("Accept")
        == "application/json"
    )

    assert thinkhazard_request.get_header("User-agent")


@pytest.mark.parametrize(
    "emirate_name,expected_code",
    EMIRATES,
)
def test_each_uae_emirate_uses_its_expected_thinkhazard_code(
    monkeypatch,
    emirate_name,
    expected_code,
):
    """Verify every supported emirate maps to its expected API endpoint."""

    captured = {
        "thinkhazard_url": None,
    }

    def fake_boundary_urlopen(request, timeout):
        return FakeResponse(
            arcgis_payload(emirate_name)
        )

    def fake_thinkhazard_urlopen(request, timeout):
        captured["thinkhazard_url"] = request.full_url

        return FakeResponse(
            thinkhazard_payload()
        )

    monkeypatch.setattr(
        "ccr.services.uae_emirate_resolver.urlopen",
        fake_boundary_urlopen,
    )

    monkeypatch.setattr(
        "ccr.services.thinkhazard_client.urlopen",
        fake_thinkhazard_urlopen,
    )

    provider = ThinkHazardProvider(
        client=ThinkHazardClient(),
        division_resolver=UAEEmirateResolver(),
    )

    provider.assess_location(
        latitude=TEST_LATITUDE,
        longitude=TEST_LONGITUDE,
        hazards=(ClimateHazard.FLOOD,),
    )

    assert captured["thinkhazard_url"] is not None

    assert captured["thinkhazard_url"].endswith(
        f"/report/{expected_code}.json"
    )


def test_integration_uses_mocked_external_services(monkeypatch):
    """Ensure the integration flow can run without live network access."""

    calls = {
        "boundary": 0,
        "thinkhazard": 0,
    }

    def fake_boundary_urlopen(request, timeout):
        calls["boundary"] += 1

        return FakeResponse(
            arcgis_payload("Dubai")
        )

    def fake_thinkhazard_urlopen(request, timeout):
        calls["thinkhazard"] += 1

        return FakeResponse(
            thinkhazard_payload()
        )

    monkeypatch.setattr(
        "ccr.services.uae_emirate_resolver.urlopen",
        fake_boundary_urlopen,
    )

    monkeypatch.setattr(
        "ccr.services.thinkhazard_client.urlopen",
        fake_thinkhazard_urlopen,
    )

    provider = ThinkHazardProvider(
        client=ThinkHazardClient(),
        division_resolver=UAEEmirateResolver(),
    )

    results = provider.assess_location(
        latitude=TEST_LATITUDE,
        longitude=TEST_LONGITUDE,
        hazards=(
            ClimateHazard.FLOOD,
            ClimateHazard.COASTAL,
        ),
    )

    assert len(results) == 2
    assert calls["boundary"] == 1
    assert calls["thinkhazard"] == 1
