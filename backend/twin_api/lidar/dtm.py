"""Terrain grid from the ground points (ASPRS class 2) of LAZ point clouds.

The grid covers the city frame's extent in the twin's local equirectangular frame
(x metres east, y metres north of the frame origin, see twin_api.city.build.Frame).
The cell size is the finest of 2, 5, 10, 20 or 50 m that keeps the grid at or under
MAX_CELLS cells. Each cell holds the mean height of the ground points in it; cells
without ground points (under buildings, water) are filled from their neighbours.
Heights are as in the source (PNOA-LiDAR: orthometric, metres above sea level).

Encoding: unsigned 16-bit little-endian integers, value = round((h - offset) / scale),
with 0 meaning no data, base64 in ``data``; ``encoding`` holds dtype, scale and offset.
"""

from __future__ import annotations

import base64
import math
from pathlib import Path
from typing import Any

import laspy
import numpy as np
from pyproj import Transformer

MAX_CELLS = 4_000_000
CELL_SIZES_M = (2.0, 5.0, 10.0, 20.0, 50.0)
SCALE_M = 0.1
GROUND = 2
CHUNK = 2_000_000


def cell_size(extent: list[float]) -> float:
    x0, y0, x1, y1 = extent
    for size in CELL_SIZES_M:
        if math.ceil((x1 - x0) / size) * math.ceil((y1 - y0) / size) <= MAX_CELLS:
            return size
    return CELL_SIZES_M[-1]


def _fill(values: np.ndarray, known: np.ndarray, rounds: int = 400) -> np.ndarray:
    """Fill unknown cells with the mean of known 4-neighbours, repeated until done."""
    values = values.copy()
    known = known.copy()
    for _ in range(rounds):
        if known.all():
            break
        total = np.zeros_like(values)
        count = np.zeros_like(values)
        for axis, shift in ((0, 1), (0, -1), (1, 1), (1, -1)):
            total += np.roll(np.where(known, values, 0.0), shift, axis=axis)
            count += np.roll(known, shift, axis=axis)
        grow = ~known & (count > 0)
        if not grow.any():
            break
        values[grow] = total[grow] / count[grow]
        known = known | grow
    return values


def ground_grid(laz_files: list[Path], crs_in: str, frame_origin: dict[str, float], extent: list[float],
                receipt_ids: list[str], source_note: str, *, fill_missing: bool = True) -> dict[str, Any] | None:
    """The ``elevation`` entry of the city grids part, or None without ground points."""
    size = cell_size(extent)
    x0, y0, x1, y1 = extent
    width, height = math.ceil((x1 - x0) / size), math.ceil((y1 - y0) / size)
    total = np.zeros(width * height, dtype=np.float64)
    count = np.zeros(width * height, dtype=np.int64)
    to_lonlat = Transformer.from_crs(crs_in, "EPSG:4326", always_xy=True)
    mx, my = frame_origin["m_per_deg_lon"], frame_origin["m_per_deg_lat"]
    lon0, lat0 = frame_origin["lon"], frame_origin["lat"]
    points = 0
    for path in laz_files:
        with laspy.open(path) as reader:
            for chunk in reader.chunk_iterator(CHUNK):
                ground = np.asarray(chunk.classification) == GROUND
                if not ground.any():
                    continue
                lon, lat = to_lonlat.transform(np.asarray(chunk.x)[ground], np.asarray(chunk.y)[ground])
                x = (lon - lon0) * mx
                y = (lat - lat0) * my
                col = np.floor((x - x0) / size).astype(np.int64)
                row = np.floor((y1 - y) / size).astype(np.int64)  # north to south
                inside = (col >= 0) & (col < width) & (row >= 0) & (row < height)
                idx = row[inside] * width + col[inside]
                np.add.at(total, idx, np.asarray(chunk.z)[ground][inside])
                np.add.at(count, idx, 1)
                points += int(inside.sum())
    if points == 0:
        return None
    known = count > 0
    mean = np.where(known, total / np.maximum(count, 1), 0.0).reshape(height, width)
    mask = known.reshape(height, width)
    values = _fill(mean, mask) if fill_missing else mean
    low = math.floor(float(values.min() if fill_missing else values[mask].min())) - 1.0
    encoded = np.clip(np.round((values - low) / SCALE_M) + 1, 1, 65535).astype("<u2")
    if not fill_missing:
        encoded[~mask] = 0
    coverage_note = ("cells without ground points are filled from their neighbours" if fill_missing
                     else "cells without ground points are NoData")
    return {
        "key": "elevation",
        "width": width,
        "height": height,
        "extent": [round(x0, 1), round(y1 - height * size, 1), round(x0 + width * size, 1), round(y1, 1)],
        "unit": "m",
        "encoding": {"dtype": "uint16", "scale": SCALE_M, "offset": low - SCALE_M, "nodata": 0},
        "receipt_ids": list(receipt_ids),
        "note": (f"Ground height (mean of LiDAR ground points, class 2) of each {size:g} m cell, metres "
                 f"above sea level as in the source; {coverage_note}. {points} ground points. {source_note}"),
        "data": base64.b64encode(encoded.tobytes()).decode("ascii"),
    }
