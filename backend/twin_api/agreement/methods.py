"""Comparison methods: pure functions over numpy arrays, no I/O.

``grid_gap`` compares two grids of the same quantity on the cells of the coarser
one: the finer grid's cell centres are binned into the coarse cells and averaged.
A ``Grid`` is either EPSG:4326 degrees (an export_grid GeoTIFF band) or the
twin's local frame in metres (the LiDAR terrain grid of the ``grids`` city part).
"""

from __future__ import annotations

import base64
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np

MIN_CELLS = 1_000       # compared cells below this: not_comparable
MIN_COVERAGE = 0.2      # coverage below this: not_comparable
WORST_MAX = 10
WORST_SPACING_M = 500.0


@dataclass
class Grid:
    values: np.ndarray  # float64, NaN = no data, row 0 = north
    west: float         # west edge in lon or local x metres
    north: float        # north edge in lat or local y metres
    step_x: float
    step_y: float
    crs: str            # "EPSG:4326" in degrees, or "local" in metres

    @property
    def shape(self) -> tuple[int, int]:
        return self.values.shape


def _mx_my(frame_origin: dict | None, lat: float) -> tuple[float, float]:
    if frame_origin:
        return frame_origin["m_per_deg_lon"], frame_origin["m_per_deg_lat"]
    return 111_320.0 * math.cos(math.radians(lat)), 110_574.0


def _cell_m(grid: Grid, frame_origin: dict | None) -> float:
    if grid.crs == "local":
        return grid.step_x
    lat = grid.north - grid.values.shape[0] * grid.step_y / 2
    mx, _ = _mx_my(frame_origin, lat)
    return grid.step_x * mx


def _centres_in_coarse_crs(fine: Grid, coarse: Grid, frame_origin: dict | None):
    """Fine cell centres in the coarse grid's east/north coordinates."""
    h, w = fine.values.shape
    east = fine.west + (np.arange(w) + 0.5) * fine.step_x
    north = fine.north - (np.arange(h) + 0.5) * fine.step_y
    if fine.crs == coarse.crs:
        return east, north
    if frame_origin is None:
        raise ValueError("a local grid needs the city frame origin")
    if fine.crs == "local":  # local metres -> degrees
        return (frame_origin["lon"] + east / frame_origin["m_per_deg_lon"],
                frame_origin["lat"] + north / frame_origin["m_per_deg_lat"])
    # degrees -> local metres
    return ((east - frame_origin["lon"]) * frame_origin["m_per_deg_lon"],
            (north - frame_origin["lat"]) * frame_origin["m_per_deg_lat"])


def _bin(fine: Grid, coarse: Grid, frame_origin: dict | None):
    """Per coarse cell: mean of the fine cells with data, fine cells in it, fine cells with data."""
    ch, cw = coarse.values.shape
    east, north = _centres_in_coarse_crs(fine, coarse, frame_origin)
    cols = np.floor((east - coarse.west) / coarse.step_x).astype(np.int64)
    rows = np.floor((coarse.north - north) / coarse.step_y).astype(np.int64)
    col_grid, row_grid = np.meshgrid(cols, rows)  # (fh, fw): cell (r, c) -> coarse (row_grid, col_grid)
    inside = (col_grid >= 0) & (col_grid < cw) & (row_grid >= 0) & (row_grid < ch)
    idx = (row_grid * cw + col_grid)[inside]
    known = np.isfinite(fine.values)[inside]
    total = np.bincount(idx, minlength=ch * cw)
    count = np.bincount(idx[known], minlength=ch * cw)
    sums = np.bincount(idx[known], weights=fine.values[inside][known], minlength=ch * cw)
    with np.errstate(invalid="ignore", divide="ignore"):
        mean = np.where(count > 0, sums / np.maximum(count, 1), np.nan)
    return mean.reshape(ch, cw), total.reshape(ch, cw), count.reshape(ch, cw)


def _cell_lonlat(coarse: Grid, row: int, col: int, frame_origin: dict | None) -> tuple[float, float]:
    east = coarse.west + (col + 0.5) * coarse.step_x
    north = coarse.north - (row + 0.5) * coarse.step_y
    if coarse.crs == "local":
        if frame_origin is None:
            raise ValueError("a local grid needs the city frame origin")
        return (frame_origin["lon"] + east / frame_origin["m_per_deg_lon"],
                frame_origin["lat"] + north / frame_origin["m_per_deg_lat"])
    return east, north


def _round(value: float) -> float:
    return round(float(value), 3)


def grid_gap(a: Grid, b: Grid, *, frame_origin: dict | None, tolerance: float,
             agree_share: float, partial_share: float):
    """Compare grids a (source 1) and b (source 2) on the cells of the coarser one.

    Returns ``(verdict, metrics, worst, note)``; ``worst`` holds
    ``(lon, lat, value_a, value_b, gap)`` with ``gap = b - a``, at most WORST_MAX
    spots at least WORST_SPACING_M metres apart.
    """
    a_is_coarse = _cell_m(a, frame_origin) >= _cell_m(b, frame_origin)
    coarse, fine = (a, b) if a_is_coarse else (b, a)
    fine_mean, fine_total, fine_known = _bin(fine, coarse, frame_origin)

    coarse_known = np.isfinite(coarse.values)
    enough = (fine_total > 0) & (fine_known * 2 >= fine_total)
    compared = coarse_known & enough
    cells_compared = int(compared.sum())
    coarse_data_cells = int(coarse_known.sum())
    coverage = cells_compared / coarse_data_cells if coarse_data_cells else 0.0

    values_a = coarse.values if a_is_coarse else fine_mean
    values_b = fine_mean if a_is_coarse else coarse.values
    gaps = (values_b - values_a)[compared]

    metrics: dict[str, float | int] = {"cells_compared": cells_compared, "coverage": _round(coverage)}
    if cells_compared:
        abs_gaps = np.abs(gaps)
        metrics.update({
            "share_within": _round(float((abs_gaps <= tolerance).mean())),
            "median_abs_gap": _round(np.median(abs_gaps)),
            "p95_abs_gap": _round(np.percentile(abs_gaps, 95)),
            "bias": _round(gaps.mean()),
        })
    else:
        metrics.update({"share_within": 0.0, "median_abs_gap": 0.0, "p95_abs_gap": 0.0, "bias": 0.0})

    reasons = []
    if cells_compared < MIN_CELLS:
        reasons.append(f"only {cells_compared:,} cells compared, under {MIN_CELLS:,}")
    if coverage < MIN_COVERAGE:
        reasons.append(
            f"the finer source covers {coverage:.0%} of the cells the coarser source has data for, "
            f"under {MIN_COVERAGE:.0%}")
    if reasons:
        return "not_comparable", metrics, [], "; ".join(reasons)

    # The places of largest disagreement, spaced so the list shows places, not one sink.
    order = np.argsort(-np.abs(gaps))
    rows, cols = np.where(compared)
    kept: list[tuple[float, float]] = []
    worst: list[tuple[float, float, float, float, float]] = []
    mx, my = _mx_my(frame_origin, coarse.north - rows[order[0]] * coarse.step_y
                    if coarse.crs != "local" else frame_origin["lat"])
    for k in order:
        if len(worst) >= WORST_MAX:
            break
        row, col = int(rows[k]), int(cols[k])
        lon, lat = _cell_lonlat(coarse, row, col, frame_origin)
        if any((lon - lo) ** 2 * mx * mx + (lat - la) ** 2 * my * my < WORST_SPACING_M ** 2
               for lo, la in kept):
            continue
        kept.append((lon, lat))
        worst.append((lon, lat, float(values_a[row, col]), float(values_b[row, col]), float(gaps[k])))

    share = metrics["share_within"]
    verdict = "agree" if share >= agree_share else "partial" if share >= partial_share else "disagree"
    return verdict, metrics, worst, None


def lidar_grid(entry: dict) -> Grid:
    """Decode an ``elevation`` entry of the city ``grids`` part (lidar.dtm encoding)."""
    enc = entry["encoding"]
    assert enc["dtype"] == "uint16", f"expected uint16, got {enc['dtype']}"
    width, height = entry["width"], entry["height"]
    raw = np.frombuffer(base64.b64decode(entry["data"]), dtype="<u2").reshape(height, width)
    values = np.where(raw == enc.get("nodata", 0), np.nan,
                      raw.astype(np.float64) * enc["scale"] + enc["offset"])
    x0, y0, x1, y1 = entry["extent"]
    return Grid(values=values, west=x0, north=y1,
                step_x=(x1 - x0) / width, step_y=(y1 - y0) / height, crs="local")


def geotiff_band(path: Path, band: str) -> Grid:
    """One band of an export_grid GeoTIFF (city.build.read_bands)."""
    from ..city.build import Source, read_bands

    bands, meta = read_bands(Source(path=Path(path), receipt_ids=[]))
    if band not in bands:
        raise KeyError(f"band {band} not in {sorted(b for b in bands if b)}")
    values = np.asarray(bands[band], dtype=np.float64).reshape(meta["height"], meta["width"])
    return Grid(values=values, west=meta["west"], north=meta["north"],
                step_x=meta["pixel_deg"], step_y=meta["pixel_deg"], crs="EPSG:4326")
