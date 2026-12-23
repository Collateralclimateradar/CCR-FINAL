"""UAE coordinates must resolve to the right emirate without any network."""

import math

import pytest

from ccr.services.administrative_division import (
    AdministrativeDivisionNotFoundError,
    validate_administrative_division,
)
from ccr.services.uae_emirate_resolver import (
    THINKHAZARD_CODES,
    UAEEmirateResolver,
    UAEEmirateResolverError,
)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("Resolving an emirate must not use the network.")

    monkeypatch.setattr("socket.socket.connect", refuse)


def resolve(latitude, longitude):
    return UAEEmirateResolver().resolve(latitude=latitude, longitude=longitude)


@pytest.mark.parametrize("latitude,longitude,emirate,code", [
    (24.4539, 54.3773, "Abu Dhabi", 3173),
    (24.2075, 55.7447, "Abu Dhabi", 3173),  # Al Ain
    (24.4977, 52.3110, "Abu Dhabi", 3173),  # Dalma island
    (25.1972, 55.2744, "Dubai", 3177),
    (24.7969, 56.1175, "Dubai", 3177),  # Hatta, an exclave
    (25.3250, 55.3850, "Sharjah", 3180),
    (25.3463, 56.3566, "Sharjah", 3180),  # Khor Fakkan, on the east coast
    (25.4120, 55.4330, "Ajman", 149626),
    (24.8450, 56.0550, "Ajman", 149626),  # Masfout, an exclave
    (25.5200, 55.6000, "Umm Al Quwain", 3181),
    (25.7500, 55.9700, "Ras Al Khaimah", 3179),
    (25.1300, 56.3200, "Fujairah", 149627),
])
def test_a_place_resolves_to_its_emirate(latitude, longitude, emirate, code):
    division = resolve(latitude, longitude)

    assert (division.name, division.admin1, division.code) == (
        emirate, emirate, code,
    )
    assert division.country == "United Arab Emirates"
    assert validate_administrative_division(division) == division


@pytest.mark.parametrize("latitude,longitude,emirate", [
    (25.1304, 55.1171, "Dubai"),  # Palm Jumeirah
    (25.0795, 55.1208, "Dubai"),  # Bluewaters
    (25.6700, 55.7480, "Ras Al Khaimah"),  # Al Marjan
])
def test_reclaimed_islands_belong_to_their_emirate(
    latitude, longitude, emirate
):
    assert resolve(latitude, longitude).name == emirate


@pytest.mark.parametrize("latitude,longitude", [
    (23.5880, 58.3829),  # Muscat
    (24.2500, 55.7930),  # Al Buraimi, beside Al Ain
    (25.2860, 56.3330),  # Madha, an Omani exclave inside the UAE
    (26.1800, 56.2470),  # Khasab
    (25.2854, 51.5310),  # Doha
    (25.4500, 54.9000),  # open sea off Dubai
    (55.2744, 25.1972),  # latitude and longitude swapped
])
def test_a_place_outside_the_uae_is_not_covered(latitude, longitude):
    with pytest.raises(AdministrativeDivisionNotFoundError):
        resolve(latitude, longitude)


@pytest.mark.parametrize("latitude,longitude", [
    (True, 55.2), (25.2, False), (None, 55.2), ("abc", 55.2),
    (math.nan, 55.2), (25.2, math.inf), (91, 55.2), (25.2, 181),
])
def test_invalid_coordinates_are_rejected(latitude, longitude):
    with pytest.raises(UAEEmirateResolverError):
        resolve(latitude, longitude)


def test_the_official_thinkhazard_codes_are_complete():
    assert THINKHAZARD_CODES == {
        "Abu Dhabi": 3173,
        "Ajman": 149626,
        "Dubai": 3177,
        "Fujairah": 149627,
        "Ras Al Khaimah": 3179,
        "Sharjah": 3180,
        "Umm Al Quwain": 3181,
    }
