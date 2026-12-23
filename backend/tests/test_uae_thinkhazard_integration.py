"""UAE coordinates -> emirate -> ThinkHazard division -> hazard levels.

Only the ThinkHazard request is replaced. Emirates resolve for real.
"""

import json

import pytest

from ccr.services.climate_data_provider import ClimateHazard, HazardLevel
from ccr.services.thinkhazard_client import ThinkHazardClient
from ccr.services.thinkhazard_provider import ThinkHazardProvider
from ccr.services.uae_emirate_resolver import UAEEmirateResolver

PLACES = [
    ("Abu Dhabi", 24.4539, 54.3773, 3173),
    ("Ajman", 25.4120, 55.4330, 149626),
    ("Dubai", 25.2000, 55.3000, 3177),
    ("Fujairah", 25.1300, 56.3200, 149627),
    ("Ras Al Khaimah", 25.7500, 55.9700, 3179),
    ("Sharjah", 25.3250, 55.3850, 3180),
    ("Umm Al Quwain", 25.5200, 55.6000, 3181),
]


class FakeResponse:
    status = 200
    headers = {}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps([
            {"hazardtype": {"mnemonic": hazard},
             "hazardlevel": {"mnemonic": level, "title": title}}
            for hazard, level, title in (
                ("FL", "HIG", "High"),
                ("CF", "MED", "Medium"),
                ("EH", "LOW", "Low"),
            )
        ]).encode()


@pytest.fixture
def requests(monkeypatch):
    sent = []

    def urlopen(request, timeout):
        sent.append((request, timeout))
        return FakeResponse()

    monkeypatch.setattr("ccr.services.thinkhazard_client.urlopen", urlopen)
    return sent


@pytest.mark.parametrize("emirate,latitude,longitude,code", PLACES)
def test_each_emirate_gets_its_own_hazard_levels(
    requests, emirate, latitude, longitude, code
):
    provider = ThinkHazardProvider(
        client=ThinkHazardClient(timeout=9.5),
        division_resolver=UAEEmirateResolver(),
    )

    results = provider.assess_location(
        latitude=latitude, longitude=longitude, hazards=tuple(ClimateHazard),
    )

    assert {result.hazard: result.level for result in results} == {
        ClimateHazard.FLOOD: HazardLevel.HIGH,
        ClimateHazard.COASTAL: HazardLevel.MODERATE,
        ClimateHazard.EXTREME_HEAT: HazardLevel.LOW,
    }
    for result in results:
        assert result.source == "thinkhazard"
        assert result.assessment_scope == "administrative_area"
        assert result.administrative_area == emirate
        assert result.administrative_level == "admin1"
        assert (result.latitude, result.longitude) == (latitude, longitude)

    [(request, timeout)] = requests
    assert timeout == 9.5
    assert request.full_url.endswith(f"/report/{code}.json")
    assert request.get_method() == "GET"
    assert request.get_header("Accept") == "application/json"
    assert request.get_header("User-agent")
