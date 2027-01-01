"""Build ccr/data/uae_coastal_flood.zip, the coastal flood map of the UAE.

Run it by hand, only to rebuild the file. The server never runs it, so its
packages are not in requirements.txt:

    pip install numpy scipy h5py rasterio requests
    python scripts/build_coastal_flood_map.py

Inputs, all free and open:
- Deltares Global Flood Maps v2021.06, 90 m: flood depth in a storm expected
  once in 250 years at the sea level of 2050 (RCP 8.5). That is the same kind of
  scenario as the physical risk test of the UAE central bank. Two versions are
  read, made with two elevation models (MERIT DEM and NASADEM).
- Copernicus DEM GLO-30: a newer elevation model. Both models above come from a
  survey of February 2000, so they show land built since then, such as Palm
  Jumeirah, at sea level. Copernicus finds those places. Where it has no clear
  answer, the depth does: over land it changes from cell to cell, and over what
  was open sea in the survey it is the same everywhere.

Every cell becomes one byte. See ccr/services/coastal_flood_map.py.
"""

import io
import json
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import h5py
import numpy as np
import rasterio
import requests
from rasterio.features import rasterize
from rasterio.warp import Resampling, reproject
from scipy.ndimage import distance_transform_edt

DATA = Path(__file__).parent.parent / "ccr" / "data"
TOKEN_URL = "https://planetarycomputer.microsoft.com/api/sas/v1/token/deltares-floods"
DELTARES = (
    "https://deltaresfloodssa.blob.core.windows.net/floods/v2021.06/global/"
    "{0}/90m/GFM_global_{0}90m_2050slr_rp0250_masked.nc"
)
COPERNICUS = (
    "https://copernicus-dem-30m.s3.amazonaws.com/{0}/{0}.tif"
)

CELLS_PER_DEGREE = 1200
TILE = 100
SOUTH, NORTH, WEST, EAST = 22.5, 26.5, 51.0, 56.7

# Above every water level of this scenario in the UAE (about 2.2 m), so land this
# high cannot be under water. The flood model used an old height there.
HIGHEST_WATER_M = 3.0

# Land near the coast below the water level of the storm. The flood model may
# call it dry, for example behind a road that the survey saw as a wall.
LOW_LAND_M = 2.2
NEAR_COAST_CELLS = 5 * CELLS_PER_DEGREE // 111

# Depths of neighbours that differ less than this were sea in the survey.
SAME_DEPTH_M = 0.25

DRY, DEEPEST, NEAR_WATER, DISPUTED, OUTSIDE, WATER = 0, 200, 250, 251, 254, 255


class RemoteFile(io.RawIOBase):
    """Read parts of a large file without downloading all of it."""

    BLOCK = 2**21

    def __init__(self, url):
        self.url, self.session, self.blocks, self.position = url, requests.Session(), {}, 0
        self.size = int(self._get(0, 0).headers["Content-Range"].split("/")[1])

    def _get(self, first, last):
        response = self.session.get(
            self.url, headers={"Range": f"bytes={first}-{last}"}, timeout=60
        )
        if response.status_code != 206:
            raise OSError(f"HTTP {response.status_code}")
        return response

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.position

    def seek(self, offset, whence=0):
        self.position = offset + (0, self.position, self.size)[whence]
        return self.position

    def _block(self, number):
        if number not in self.blocks:
            first = number * self.BLOCK
            last = min(self.size, first + self.BLOCK) - 1
            self.blocks[number] = self._get(first, last).content
        return self.blocks[number]

    def readinto(self, buffer):
        length = min(len(buffer), self.size - self.position)
        if length <= 0:
            return 0
        first = self.position // self.BLOCK
        last = (self.position + length - 1) // self.BLOCK
        data = b"".join(self._block(number) for number in range(first, last + 1))
        start = self.position - first * self.BLOCK
        buffer[:length] = data[start:start + length]
        self.position += length
        return length


def read_depth(model, token):
    """Flood depth in metres from north to south. NaN is permanent water."""

    with h5py.File(RemoteFile(f"{DELTARES.format(model)}?{token}")) as file:
        latitudes, longitudes = file["lat"][:], file["lon"][:]
        rows = np.flatnonzero((latitudes > SOUTH - 1e-6) & (latitudes < NORTH - 1e-6))
        columns = np.flatnonzero((longitudes > WEST + 1e-6) & (longitudes < EAST + 1e-6))
        depth = file["inun"][0, rows[0]:rows[-1] + 1, columns[0]:columns[-1] + 1]
    latitudes, longitudes = latitudes[rows], longitudes[columns]
    if latitudes[0] < latitudes[-1]:
        depth, latitudes = depth[::-1], latitudes[::-1]
    # Cell centres must be whole steps, because the server finds a cell this way.
    for centres in (latitudes, longitudes):
        steps = centres * CELLS_PER_DEGREE
        assert np.allclose(steps, np.round(steps), atol=0.01)
    return np.where(depth < -90, np.nan, depth), latitudes, longitudes


def read_elevation(shape, transform):
    """Median height of the 30 m Copernicus cells inside each map cell."""

    elevation = np.full(shape, np.nan, "f4")

    def load(tile):
        name = "Copernicus_DSM_COG_10_N{:02d}_00_E{:03d}_00_DEM".format(*tile)
        try:
            with rasterio.open("/vsicurl/" + COPERNICUS.format(name)) as source:
                return source.read(1), source.transform, source.crs
        except rasterio.errors.RasterioIOError as error:
            # Copernicus publishes no tile for open sea.
            if "404" not in str(error):
                raise
            return None

    tiles = [(y, x) for y in range(22, 27) for x in range(51, 57)]
    with ThreadPoolExecutor(8) as pool:
        for loaded in pool.map(load, tiles):
            if loaded is None:
                continue
            heights, source_transform, crs = loaded
            part = np.full(shape, np.nan, "f4")
            reproject(
                heights, part, src_transform=source_transform, src_crs=crs,
                dst_transform=transform, dst_crs=crs,
                resampling=Resampling.med, dst_nodata=np.nan,
            )
            elevation = np.where(np.isfinite(part), part, elevation)
    return elevation


def neighbours(values, edge):
    """Each cell with its eight neighbours, as nine shifted copies."""

    padded = np.pad(values, 1, constant_values=edge)
    rows, columns = values.shape
    return [
        padded[down:down + rows, right:right + columns]
        for down in (0, 1, 2) for right in (0, 1, 2)
    ]


def touches(mask):
    """Cells that are in the mask or next to a cell of it."""

    return np.logical_or.reduce(neighbours(mask, False))


def was_sea_in_survey(depth, flooded):
    """Flooded cells where the depth is the same all around."""

    deepest = np.maximum.reduce(neighbours(np.where(flooded, depth, -np.inf), -np.inf))
    shallowest = np.minimum.reduce(neighbours(np.where(flooded, depth, np.inf), np.inf))
    together = np.sum(neighbours(flooded, False), axis=0) >= 2
    with np.errstate(invalid="ignore"):
        return flooded & together & (deepest - shallowest <= SAME_DEPTH_M)


def classify(depth, second_depth, elevation, inside):
    """One byte per cell."""

    water = np.isnan(depth)
    high_land = elevation > HIGHEST_WATER_M
    flooded = ~water & (depth > 0)
    flooded_in_second = ~np.isnan(second_depth) & (second_depth > 0) & ~high_land
    cells = np.full(depth.shape, DRY, "u1")
    low_land = (elevation <= LOW_LAND_M) & (
        distance_transform_edt(~water) <= NEAR_COAST_CELLS
    )
    cells[flooded_in_second | low_land | touches(flooded | water)] = NEAR_WATER
    decimetres = np.clip(np.ceil(np.nan_to_num(depth) * 10 - 1e-3), 1, DEEPEST)
    cells[flooded] = decimetres[flooded].astype("u1")
    # One step around them too, because the edges of new land mix with the sea.
    built = (flooded & high_land) | was_sea_in_survey(depth, flooded)
    cells[flooded & touches(built)] = DISPUTED
    cells[water] = WATER
    cells[~inside] = OUTSIDE
    return cells


def main():
    token = requests.get(TOKEN_URL, timeout=30).json()["token"]
    with ThreadPoolExecutor(2) as pool:
        first, second = pool.map(lambda model: read_depth(model, token), ("MERITDEM", "NASADEM"))
    depth, latitudes, longitudes = first
    half = 0.5 / CELLS_PER_DEGREE
    transform = rasterio.transform.from_origin(
        longitudes[0] - half, latitudes[0] + half, 1 / CELLS_PER_DEGREE, 1 / CELLS_PER_DEGREE
    )
    emirates = json.loads((DATA / "uae_emirates.json").read_text("utf-8"))["emirates"]
    inside = rasterize(
        [{"type": "Polygon", "coordinates": p} for polygons in emirates.values() for p in polygons],
        out_shape=depth.shape, transform=transform, all_touched=True,
    ).astype(bool)
    cells = classify(depth, second[0], read_elevation(depth.shape, transform), inside)

    north = round(latitudes[0] * CELLS_PER_DEGREE)
    west = round(longitudes[0] * CELLS_PER_DEGREE)
    about = {
        "source": "Deltares Global Flood Maps v2021.06 (MERIT DEM and NASADEM, 90 m)",
        "scenario": "Storm expected once in 250 years, sea level of 2050 (RCP 8.5)",
        "retrieved_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT00:00:00+00:00"),
        "license": "CDLA-Permissive-1.0 (https://cdla.dev/permissive-1-0/)",
        "attribution": [
            "Flood depth: Deltares.",
            "MERIT DEM: Yamazaki et al. (2017). NASADEM: NASA JPL.",
            "Checked with Copernicus DEM: produced using Copernicus WorldDEM-30 "
            "(c) DLR e.V. 2010-2014 and (c) Airbus Defence and Space GmbH 2014-2018 "
            "provided under COPERNICUS by the European Union and ESA; all rights reserved.",
        ],
        "changes": "Cut to the UAE and reduced to one byte per cell. "
                   "See backend/scripts/build_coastal_flood_map.py.",
        "cells_per_degree": CELLS_PER_DEGREE,
        "tile": TILE,
        "north": north,
        "west": west,
        "rows": cells.shape[0],
        "columns": cells.shape[1],
    }
    with zipfile.ZipFile(DATA / "uae_coastal_flood.zip", "w", zipfile.ZIP_DEFLATED, compresslevel=9) as file:
        file.writestr("about.json", json.dumps(about, indent=1))
        for row in range(0, cells.shape[0], TILE):
            for column in range(0, cells.shape[1], TILE):
                tile = cells[row:row + TILE, column:column + TILE]
                # A tile that is not in the file is outside the UAE.
                if (tile != OUTSIDE).any():
                    full = np.full((TILE, TILE), OUTSIDE, "u1")
                    full[:tile.shape[0], :tile.shape[1]] = tile
                    file.writestr(f"{row // TILE}_{column // TILE}", full.tobytes())

    land = cells[inside & (cells != WATER)]
    for name, chosen in (
        ("dry", land == DRY), ("near water", land == NEAR_WATER), ("disputed", land == DISPUTED),
        ("to 0.5 m", (land > 0) & (land <= 5)), ("to 1.5 m", (land > 5) & (land <= 15)),
        ("deeper", (land > 15) & (land <= DEEPEST)),
    ):
        print(f"{name}: {chosen.sum()} cells, {100 * chosen.mean():.2f}% of land")


if __name__ == "__main__":
    main()
