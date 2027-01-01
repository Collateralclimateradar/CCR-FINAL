"""Coastal flood level of a point, from the map that ships with the server.

The map is made from the Deltares Global Flood Maps by
scripts/build_coastal_flood_map.py. Each cell is about 90 m wide and holds the
depth of sea water in a storm expected once in 250 years, at the sea level of
2050. It does not include sea walls, waves or rain.

The depth limits below are CCR's own screening limits. They are not a limit of
the central bank and not an estimate of damage.
"""

import json
import zipfile
from functools import lru_cache
from pathlib import Path

from ccr.services.climate_data_provider import (
    ClimateDataUnavailableError,
    HazardLevel,
)

MAP_PATH = Path(__file__).parent.parent / "data" / "uae_coastal_flood.zip"

# The values of a cell. 1 to 200 is the depth in tenths of a metre.
DRY = 0
DEEPEST = 200
# Dry in the model, but next to water, or low land near the coast.
NEAR_WATER = 250
# The heights behind the model are out of date here. This is mostly land built
# after the survey of 2000, such as Palm Jumeirah. The model takes it for sea.
DISPUTED = 251
OUTSIDE = 254
OPEN_WATER = 255

MODERATE_UP_TO = 5
HIGH_UP_TO = 15


def describe_cell(value: int) -> tuple[HazardLevel, str] | None:
    """Return the level and a short text, or None without a usable value."""

    if value in (DISPUTED, OUTSIDE, OPEN_WATER):
        return None
    if value == DRY:
        return HazardLevel.LOW, "Dry"
    if value == NEAR_WATER:
        return HazardLevel.MODERATE, "Near water or low land"
    if not DRY < value <= DEEPEST:
        raise ClimateDataUnavailableError("The coastal flood map is damaged.")

    if value <= MODERATE_UP_TO:
        level = HazardLevel.MODERATE
    elif value <= HIGH_UP_TO:
        level = HazardLevel.HIGH
    else:
        level = HazardLevel.VERY_HIGH
    return level, f"{value / 10:.1f} m deep"


@lru_cache(maxsize=4)
def _read_about(path: Path) -> dict:
    return json.loads(_read(path, "about.json"))


@lru_cache(maxsize=256)
def _read(path: Path, name: str) -> bytes:
    with zipfile.ZipFile(path) as file:
        return file.read(name)


class CoastalFloodMap:
    """Find the coastal level of a point, without any network call."""

    def __init__(self, path: Path = MAP_PATH) -> None:
        self._path = path

    @property
    def about(self) -> dict:
        """Source, scenario, license and date of the map."""

        try:
            return _read_about(self._path)
        except (OSError, KeyError, ValueError, zipfile.BadZipFile) as exc:
            raise ClimateDataUnavailableError(
                "The coastal flood map cannot be read."
            ) from exc

    def find(
        self, *, latitude: float, longitude: float
    ) -> tuple[HazardLevel, str] | None:
        """Return the level and a short text, or None without a usable value."""

        about = self.about
        steps = about["cells_per_degree"]
        # Cell centres are on whole steps.
        row = about["north"] - round(float(latitude) * steps)
        column = round(float(longitude) * steps) - about["west"]
        if not (0 <= row < about["rows"] and 0 <= column < about["columns"]):
            return None

        size = about["tile"]
        try:
            tile = _read(self._path, f"{row // size}_{column // size}")
        except KeyError:
            # The file has no tile where there is no land or coast of the UAE.
            return None
        except (OSError, zipfile.BadZipFile) as exc:
            raise ClimateDataUnavailableError(
                "The coastal flood map cannot be read."
            ) from exc
        if len(tile) != size * size:
            raise ClimateDataUnavailableError("The coastal flood map is damaged.")

        return describe_cell(tile[row % size * size + column % size])
