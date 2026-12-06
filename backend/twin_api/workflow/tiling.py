"""Size limits of PangeAI exports: split a request that is too large, merge the parts.

export_grid refuses a request over 1,000,000 cells, or over 16,000,000 cells summed
across bands, with a message such as "1444 x 1392 cells with 31 bands is over
1,000,000 cells or 16,000,000 across bands". export_features stops at 150,000
features. Neither limit depends on the city, so the import handles both the same
way for every project:

* ``grid_tiles`` splits the bbox into a grid of tiles that each stay under both
  grid limits, using the cell and band counts of the refusal (or an estimate).
* ``mosaic`` reads the tile GeoTIFFs, places them on one cell layout, clears the
  cells outside the city boundary (what ``shapes_ref`` does for one call) and
  writes one GeoTIFF in the toolkit's own format (float32, pixel-interleaved,
  deflate tiles, EPSG:4326, band names in GDAL metadata), so every later stage
  reads it like a single export.
* ``quadrants`` and ``merge_features`` do the same for feature exports.

A merged result lists the call ids of all its parts as receipts.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

import numpy as np

from ..grid import read_array, write_geotiff

MAX_CELLS = 1_000_000
MAX_CELL_BANDS = 16_000_000
# Headroom for the toolkit snapping the bbox outwards to its cell grid.
SAFETY = 0.8
FEATURE_LIMIT = 150_000

_SIZE = re.compile(r"(\d[\d,]*)\s*x\s*(\d[\d,]*)\s*cells(?:\s*with\s*(\d+)\s*bands?)?", re.I)


def _int(text: str) -> int:
    return int(text.replace(",", ""))


def refused_size(message: str | None) -> tuple[int, int, int] | None:
    """(width, height, bands) from an export_grid size refusal, or None."""
    match = _SIZE.search(message or "")
    if not match:
        return None
    return _int(match.group(1)), _int(match.group(2)), int(match.group(3) or 1)


def is_size_refusal(message: str | None) -> bool:
    text = (message or "").lower()
    return refused_size(message) is not None or ("over" in text and ("cells" in text or "limit" in text))


def estimate_size(bbox: list[float], cell_m: float, layers: int) -> tuple[int, int, int]:
    """Cells across and down for a bbox at cell_m, and a guess of 4 bands per layer."""
    west, south, east, north = bbox
    lat = math.radians((south + north) / 2)
    width = math.ceil(abs(east - west) * 111_320 * math.cos(lat) / cell_m)
    height = math.ceil(abs(north - south) * 110_574 / cell_m)
    return width, height, max(1, layers * 4)


def grid_tiles(bbox: list[float], width: int, height: int, bands: int) -> list[list[float]]:
    """Tiles of the bbox (west, south, east, north), row by row from the north, each
    under both export_grid limits for a request of width x height cells with bands."""
    per_tile = SAFETY * min(MAX_CELLS, MAX_CELL_BANDS / max(1, bands))
    count = max(1, math.ceil(width * height / per_tile))
    # As square as the bbox allows: columns share the count by the aspect ratio.
    cols = max(1, round(math.sqrt(count * width / max(1, height))))
    rows = max(1, math.ceil(count / cols))
    while math.ceil(width / cols) * math.ceil(height / rows) > per_tile:
        if width / cols >= height / rows:
            cols += 1
        else:
            rows += 1
    west, south, east, north = bbox
    dx, dy = (east - west) / cols, (north - south) / rows
    return [[round(west + c * dx, 6), round(north - (r + 1) * dy, 6),
             round(west + (c + 1) * dx, 6), round(north - r * dy, 6)]
            for r in range(rows) for c in range(cols)]


def quadrants(bbox: list[float]) -> list[list[float]]:
    west, south, east, north = bbox
    mx, my = (west + east) / 2, (south + north) / 2
    return [[west, my, mx, north], [mx, my, east, north], [west, south, mx, my], [mx, south, east, my]]


def _ring_mask(ring: list[list[float]], lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
    """Even-odd test of cell centres (lon per column, lat per row) against one ring."""
    inside = np.zeros((lat.size, lon.size), dtype=bool)
    pts = np.asarray(ring, dtype=float)
    x1, y1 = pts[:-1, 0], pts[:-1, 1]
    x2, y2 = pts[1:, 0], pts[1:, 1]
    for r, y in enumerate(lat):
        crosses = (y1 > y) != (y2 > y)
        if not crosses.any():
            continue
        xs = np.sort(x1[crosses] + (y - y1[crosses]) * (x2[crosses] - x1[crosses]) / (y2[crosses] - y1[crosses]))
        counts = np.searchsorted(xs, lon, side="right")
        inside[r] = counts % 2 == 1
    return inside


def boundary_mask(geometry: dict[str, Any], west: float, north: float, px: float, py: float,
                  width: int, height: int) -> np.ndarray:
    lon = west + (np.arange(width) + 0.5) * px
    lat = north - (np.arange(height) + 0.5) * py
    polys = geometry["coordinates"] if geometry["type"] == "MultiPolygon" else [geometry["coordinates"]]
    mask = np.zeros((height, width), dtype=bool)
    for poly in polys:
        shape = _ring_mask(poly[0], lon, lat)
        for hole in poly[1:]:
            shape &= ~_ring_mask(hole, lon, lat)
        mask |= shape
    return mask


def mosaic(parts: list[Path], out: Path, boundary: dict[str, Any] | None) -> dict[str, Any]:
    """Merge tile GeoTIFFs onto one layout, clear cells outside the boundary, write out.

    Returns the merged payload fields: width, height and the band names in order.
    """
    loaded = [read_array(p) for p in parts]
    names = loaded[0][0]
    px, py = loaded[0][2]["pixel_deg"], loaded[0][2]["pixel_deg_y"]
    west = min(lay["west"] for _, _, lay in loaded)
    north = max(lay["north"] for _, _, lay in loaded)
    east = max(lay["west"] + lay["width"] * px for _, _, lay in loaded)
    south = min(lay["north"] - lay["height"] * py for _, _, lay in loaded)
    width, height = round((east - west) / px), round((north - south) / py)
    merged = np.full((height, width, len(names)), np.nan, dtype=np.float32)
    for part_names, array, lay in loaded:
        if part_names != names:
            raise ValueError("grid parts have different bands")
        x0, y0 = round((lay["west"] - west) / px), round((north - lay["north"]) / py)
        block = merged[y0:y0 + array.shape[0], x0:x0 + array.shape[1]]
        fill = ~np.isnan(array[:block.shape[0], :block.shape[1]])
        block[fill] = array[:block.shape[0], :block.shape[1]][fill]
    if boundary:
        outside = ~boundary_mask(boundary, west, north, px, py, width, height)
        merged[outside] = np.nan
    write_geotiff(out, merged, names, west, north, px, py)
    return {"width": width, "height": height, "names": names}


def merge_features(parts: list[Path], out: Path) -> int:
    """Merge FeatureCollections of neighbouring tiles; a feature on two tiles is kept once."""
    seen: set[str] = set()
    features = []
    for path in parts:
        for feature in json.loads(Path(path).read_text(encoding="utf-8")).get("features", []):
            props = feature.get("properties") or {}
            key = str(props.get("id") or props.get("osm_id") or props.get("source_id") or "") or \
                json.dumps(feature.get("geometry"), sort_keys=True)
            if key in seen:
                continue
            seen.add(key)
            features.append(feature)
    out.write_text(json.dumps({"type": "FeatureCollection", "features": features}), encoding="utf-8")
    return len(features)
