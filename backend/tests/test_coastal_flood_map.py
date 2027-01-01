"""The coastal flood map that ships with the server."""

import json
import zipfile

import pytest

from ccr.services import coastal_flood_map
from ccr.services.climate_data_provider import (
    ClimateDataUnavailableError,
    HazardLevel,
)
from ccr.services.coastal_flood_map import MAP_PATH, CoastalFloodMap
from ccr.services.uae_emirate_resolver import UAEEmirateResolver

LOW, MODERATE, HIGH, VERY_HIGH = (
    HazardLevel.LOW, HazardLevel.MODERATE, HazardLevel.HIGH, HazardLevel.VERY_HIGH,
)


def write_map(path, cells, *, tile=2, north=30000, west=66000, rows=4, columns=4):
    """A small map. Cells are given from north to south, and west to east."""

    with zipfile.ZipFile(path, "w") as file:
        file.writestr("about.json", json.dumps({
            "cells_per_degree": 1200, "tile": tile, "north": north, "west": west,
            "rows": rows, "columns": columns, "retrieved_at": "2027-01-01T00:00:00+00:00",
        }))
        for name, values in cells.items():
            file.writestr(name, bytes(values))
    return CoastalFloodMap(path)


@pytest.mark.parametrize("cell,level,category", [
    (0, LOW, "Dry"),
    (250, MODERATE, "Near water or low land"),
    (1, MODERATE, "0.1 m deep"),
    (5, MODERATE, "0.5 m deep"),
    (6, HIGH, "0.6 m deep"),
    (15, HIGH, "1.5 m deep"),
    (16, VERY_HIGH, "1.6 m deep"),
    (200, VERY_HIGH, "20.0 m deep"),
])
def test_the_depth_decides_the_level(tmp_path, cell, level, category):
    small = write_map(tmp_path / "m.zip", {"0_0": [cell] * 4})
    assert small.find(latitude=25.0, longitude=55.0) == (level, category)


@pytest.mark.parametrize("cell", [251, 254, 255])
def test_a_cell_without_a_usable_value_has_no_level(tmp_path, cell):
    small = write_map(tmp_path / "m.zip", {"0_0": [cell] * 4})
    assert small.find(latitude=25.0, longitude=55.0) is None


@pytest.mark.parametrize("cell", [201, 249, 252, 253])
def test_an_unknown_value_is_an_error_and_not_a_level(tmp_path, cell):
    small = write_map(tmp_path / "m.zip", {"0_0": [cell] * 4})
    with pytest.raises(ClimateDataUnavailableError):
        small.find(latitude=25.0, longitude=55.0)


def test_the_point_reads_the_cell_around_it(tmp_path):
    """Four tiles of 2 by 2 cells. Every cell holds its own number."""

    small = write_map(tmp_path / "m.zip", {
        "0_0": [1, 2, 5, 6], "0_1": [3, 4, 7, 8],
        "1_0": [9, 10, 13, 14], "1_1": [11, 12, 15, 16],
    })
    step = 1 / 1200
    for row in range(4):
        for column in range(4):
            depth = f"{(row * 4 + column + 1) / 10:.1f} m deep"
            for shift in (-0.49, 0, 0.49):
                found = small.find(
                    latitude=25.0 - (row + shift) * step,
                    longitude=55.0 + (column + shift) * step,
                )
                assert found[1] == depth, (row, column, shift)


@pytest.mark.parametrize("latitude,longitude", [
    (25.0 + 1 / 1200, 55.0), (25.0 - 4 / 1200, 55.0),
    (25.0, 55.0 - 1 / 1200), (25.0, 55.0 + 4 / 1200),
    (-25.0, -55.0), (90, 180), (-90, -180), (0, 0),
])
def test_a_point_off_the_map_has_no_level(tmp_path, latitude, longitude):
    small = write_map(tmp_path / "m.zip", {
        f"{r}_{c}": [0] * 4 for r in range(2) for c in range(2)
    })
    assert small.find(latitude=latitude, longitude=longitude) is None


def test_a_tile_that_is_not_in_the_file_is_outside_the_uae(tmp_path):
    small = write_map(tmp_path / "m.zip", {"0_0": [0] * 4})
    assert small.find(latitude=25.0 - 3 / 1200, longitude=55.0) is None


def test_a_missing_or_damaged_map_is_reported(tmp_path):
    damaged = tmp_path / "damaged.zip"
    damaged.write_bytes(b"not a zip file")
    for path in (tmp_path / "missing.zip", damaged):
        with pytest.raises(ClimateDataUnavailableError):
            CoastalFloodMap(path).find(latitude=25.0, longitude=55.0)


def test_a_short_tile_is_reported(tmp_path):
    small = write_map(tmp_path / "m.zip", {"0_0": [0]})
    with pytest.raises(ClimateDataUnavailableError):
        small.find(latitude=25.0, longitude=55.0)


@pytest.mark.parametrize("place,latitude,longitude,level", [
    ("Burj Khalifa", 25.1972, 55.2744, LOW),
    ("Dubai airport, low land by the creek", 25.2532, 55.3657, MODERATE),
    ("Hatta", 24.7972, 56.1180, LOW),
    ("Al Ain", 24.2075, 55.7447, LOW),
    ("Jebel Jais", 25.9450, 56.1290, LOW),
    ("Fujairah city", 25.1288, 56.3265, LOW),
    ("Masfout", 24.8430, 56.0520, LOW),
    ("Al Zorah creek", 25.4330, 55.4800, HIGH),
    ("Ras Al Khaimah coast", 25.7970, 55.9690, VERY_HIGH),
    # Built after the year 2000, or open water: the map cannot say.
    ("Palm Jumeirah", 25.1124, 55.1390, None),
    ("Yas Marina", 24.4672, 54.6031, None),
    ("Open water off Al Hamra", 25.6930, 55.7800, None),
    ("Muscat", 23.5880, 58.3829, None),
    ("Doha", 25.2854, 51.5310, None),
])
def test_known_places(place, latitude, longitude, level):
    found = CoastalFloodMap().find(latitude=latitude, longitude=longitude)
    assert (found and found[0]) == level, place


@pytest.mark.parametrize("place,south,north,west,east", [
    ("Palm Jumeirah", 25.100, 25.145, 55.11, 55.16),
    ("Palm Jebel Ali", 24.980, 25.040, 54.95, 55.02),
    ("Dubai Islands", 25.275, 25.335, 55.28, 55.345),
    ("Al Marjan Island", 25.660, 25.690, 55.72, 55.76),
])
def test_built_islands_get_no_depth_from_the_old_survey(place, south, north, west, east):
    coast, depths, unknown, step = CoastalFloodMap(), 0, 0, 1 / 1200
    for row in range(int((north - south) / step)):
        for column in range(int((east - west) / step)):
            found = coast.find(latitude=south + row * step, longitude=west + column * step)
            depths += bool(found and found[1].endswith("deep"))
            unknown += found is None
    assert unknown > 500, place
    assert depths <= 0.03 * unknown, place


def test_every_cell_of_the_shipped_map_can_be_read():
    with zipfile.ZipFile(MAP_PATH) as file:
        assert file.testzip() is None
        about = json.loads(file.read("about.json"))
        counts = [0] * 256
        for name in file.namelist():
            if name == "about.json":
                continue
            tile = file.read(name)
            assert len(tile) == about["tile"] ** 2
            row, column = map(int, name.split("_"))
            assert 0 <= row * about["tile"] < about["rows"]
            assert 0 <= column * about["tile"] < about["columns"]
            for value in set(tile):
                counts[value] += tile.count(value)

    for value in range(256):
        if counts[value] and value not in (251, 254, 255):
            coastal_flood_map.describe_cell(value)
    # Most of the country is dry. A shifted or upside-down map would not be.
    land = sum(counts[:251])
    assert 0.93 < counts[0] / land < 0.99
    assert "CDLA" in about["license"] and "2050" in about["scenario"]
    assert any("Copernicus" in line for line in about["attribution"])


def test_the_map_covers_all_seven_emirates():
    """Sample the country. Every emirate must have land with a level."""

    coast, found = CoastalFloodMap(), {}
    for north in range(2260, 2650, 3):
        for east in range(5100, 5665, 3):
            latitude, longitude = north / 100, east / 100
            try:
                emirate = UAEEmirateResolver().resolve(
                    latitude=latitude, longitude=longitude
                ).name
            except Exception:
                continue
            if coast.find(latitude=latitude, longitude=longitude):
                found[emirate] = found.get(emirate, 0) + 1
    assert set(found) == {
        "Abu Dhabi", "Dubai", "Sharjah", "Ajman", "Umm Al Quwain",
        "Ras Al Khaimah", "Fujairah",
    }
