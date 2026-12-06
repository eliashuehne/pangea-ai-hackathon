"""Shared parts of the analyze stage: inputs, rasters, hazard sampling, distances, numbers.

Standard library only. Raster reading comes from twin_api.grid, cell geometry from
twin_api.systems.common.Grid, polygon areas and point-in-polygon from
twin_api.systems.common, the local metre frame from twin_api.city.build.
"""

from __future__ import annotations

import json
import math
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..city.build import Frame
from ..grid import read_grid
from ..systems.common import Grid, geom_centroid, point_in_multipolygon
from ..workflow.check import HAZARD_TITLES
from .inputs import AnalyzeInput, Input

INF = float("inf")
# Hazard zones used to tag buildings and services, in this order.
ZONE_HAZARDS = ["flood_river", "flood_coast", "wildfire", "landslide", "liquefaction"]
ZONE_RULES = {
    "flood_river": "river flood depth above 0 m",
    "flood_coast": "coastal flood zone share above 0",
    "wildfire": "wildfire zone share above 0",
    "landslide": "landslide zone share above 0",
    "liquefaction": "liquefaction zone share above 0",
}


class Missing(Exception):
    """An input the analysis needs is not in the revision."""


def fmt(v: float) -> str:
    """Thousands separators, no decimals: 83229.9 -> '83,230'."""
    return f"{round(v):,}"


def pct(share: float) -> str:
    return f"{share * 100:.1f} %"


def zone_title(hazard: str) -> str:
    return HAZARD_TITLES.get(hazard, hazard.replace("_", " "))


# ---------------------------------------------------------------- rasters

class Raster:
    """One export_grid GeoTIFF with named bands; cell geometry borrowed from systems.common.Grid."""

    rc = Grid.rc
    idx = Grid.idx
    cell_of = Grid.cell_of
    bounds = Grid.bounds
    center = Grid.centre
    cell_area = Grid.cell_area

    def __init__(self, key: str, inp: Input, keep: set[str] | None = None):
        names, bands, meta = read_grid(str(inp.path), keep)
        self.key, self.input = key, inp
        self.bands = {n: b for n, b in zip(names, bands) if n and b is not None}
        self.meta = meta
        # cell_m is in the toolkit payload, not the GeoTIFF; fall back to the recipe's
        # default cell size of the grid kind.
        default = {"grid.flood": 50}.get(key, 20 if key.startswith("grid.wildfire.") else 100)
        self.cell_m = int(inp.cell_m or meta.get("cell_m") or default)
        self.w, self.h, self.px = meta["width"], meta["height"], meta["pixel_deg"]
        self.west, self.north = meta["west"], meta["north"]
        self.n = self.w * self.h

    def has(self, band: str) -> bool:
        return band in self.bands

    def at(self, band: str, lon: float, lat: float) -> float:
        """Value of the band in the cell holding the point; NaN outside the grid."""
        i = self.cell_of(lon, lat)
        return math.nan if i is None else self.bands[band][i]


def value(v: float) -> float:
    return 0.0 if v is None or v != v else v


@dataclass
class Context:
    """What every analysis reads: the inputs, loaded once and shared."""

    inp: AnalyzeInput
    workdir: Path
    frame: Frame = field(init=False)
    _grids: dict[str, Raster] = field(default_factory=dict)
    _features: dict[str, list[dict[str, Any]]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        w, s, e, n = self.inp.bbox
        self.frame = Frame((w + e) / 2, (s + n) / 2)

    def grid(self, key: str, need: tuple[str, ...] = ()) -> Raster:
        """The grid of a step, with the bands in ``need`` checked; raises Missing."""
        if key not in self._grids:
            inp = self.inp.grids.get(key)
            if inp is None or not Path(inp.path).exists():
                raise Missing(f"no {key} grid in this revision")
            keep = None
            if key.startswith("grid.wildfire."):
                keep = {"wildfire:in_zone"}  # 20 m tiles: drop the other 20 bands at once
            self._grids[key] = Raster(key, inp, keep)
        grid = self._grids[key]
        absent = [b for b in need if not grid.has(b)]
        if absent:
            raise Missing(f"{key} has no band {', '.join(absent)}")
        return grid

    def maybe_grid(self, key: str, need: tuple[str, ...] = ()) -> Raster | None:
        try:
            return self.grid(key, need)
        except Missing:
            return None

    def wildfire_tiles(self) -> list[Raster]:
        keys = sorted((k for k in self.inp.grids if k.startswith("grid.wildfire.")),
                      key=lambda k: int(k.rsplit(".", 1)[1]) if k.rsplit(".", 1)[1].isdigit() else 0)
        return [g for g in (self.maybe_grid(k, ("wildfire:in_zone",)) for k in keys) if g]

    def features(self, key: str) -> list[dict[str, Any]]:
        if key not in self._features:
            inp = self.inp.features.get(key)
            if inp is None or not Path(inp.path).exists():
                raise Missing(f"no {key} layer in this revision")
            with open(inp.path, encoding="utf-8") as fh:
                self._features[key] = json.load(fh).get("features") or []
        return self._features[key]

    def feature_input(self, key: str) -> Input:
        return self.inp.features[key]

    def check_value(self, number_id: str) -> dict[str, Any] | None:
        """The check_city NumberEntry with id '<project>.<number_id>', if the revision has it."""
        want = f"{self.inp.project_id}.{number_id}"
        return next((n for n in self.inp.check_numbers if n.get("id") == want), None)


@dataclass
class Out:
    numbers: list[dict[str, Any]] = field(default_factory=list)
    layers: list[tuple[str, str, list[str], Path]] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


# ---------------------------------------------------------------- numbers

def receipts_of(*inputs: Input) -> list[str]:
    out: list[str] = []
    for inp in inputs:
        for r in inp.receipt_ids:
            if r and r not in out:
                out.append(r)
    return out


class Numbers:
    """Builds NumberEntry dicts with the id '<project>.analysis.<module>.<metric>'."""

    def __init__(self, ctx: Context, module: str, out: Out):
        self.ctx, self.module, self.out = ctx, module, out

    def add(self, metric: str, value: Any, unit: str, text: str, method: str,
            inputs: dict[str, Input], **extra: Any) -> dict[str, Any]:
        """inputs: input key -> Input, the first one gives call_id and data_version."""
        receipt_ids = receipts_of(*inputs.values())
        first = next(iter(inputs.values()), None)
        entry = {
            "id": f"{self.ctx.inp.project_id}.analysis.{self.module}.{metric}",
            "value": value,
            "unit": unit,
            "text": text,
            "verified": True,
            "call_id": receipt_ids[0] if receipt_ids else None,
            "data_version": first.data_version if first else None,
            "source": {"kind": "derived", "method": method, "inputs": list(inputs),
                       "receipt_ids": receipt_ids, **extra},
        }
        self.out.numbers.append(entry)
        return entry


def write_layer(ctx: Context, out: Out, key: str, title: str, features: list[dict[str, Any]],
                receipt_ids: list[str]) -> Path:
    path = ctx.workdir / f"{key.replace('.', '_')}.geojson"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"type": "FeatureCollection", "features": features}, fh, separators=(",", ":"))
    out.layers.append((key, title, receipt_ids, path))
    return path


# ---------------------------------------------------------------- geometry

def feature_point(f: dict[str, Any]) -> tuple[float, float] | None:
    """A point for a feature: the point itself, the first of a MultiPoint, or the vertex mean of a polygon."""
    g = f.get("geometry") or {}
    t, c = g.get("type"), g.get("coordinates")
    if not c:
        return None
    if t == "Point":
        return float(c[0]), float(c[1])
    if t == "MultiPoint":
        return float(c[0][0]), float(c[0][1])
    if t in ("Polygon", "MultiPolygon"):
        return geom_centroid(g)
    return None


def polygons_of(geom: dict[str, Any]) -> list:
    t = geom.get("type")
    if t == "Polygon":
        return [geom["coordinates"]]
    if t == "MultiPolygon":
        return geom["coordinates"]
    return []


def populated_cells(grid: Raster, frame: Frame) -> list[tuple[int, float, float, float]]:
    """(cell, residents, x, y) for every cell with residents, x/y in the local metre frame."""
    pop = grid.bands["population"]
    out = []
    for i in range(grid.n):
        p = pop[i]
        if p == p and p > 0:
            x, y = frame.xy(*grid.center(i))
            out.append((i, p, x, y))
    return out


def _seg_dist2(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    dx, dy = bx - ax, by - ay
    L = dx * dx + dy * dy
    t = 0.0 if L == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L))
    qx, qy = ax + t * dx - px, ay + t * dy - py
    return qx * qx + qy * qy


class PointIndex:
    """Nearest point within a radius, through a hash of square buckets (local metres)."""

    def __init__(self, points: list[tuple[float, float]], bucket_m: float):
        self.b = bucket_m
        self.cells: dict[tuple[int, int], list[tuple[float, float]]] = defaultdict(list)
        for x, y in points:
            self.cells[(int(x // bucket_m), int(y // bucket_m))].append((x, y))

    def nearest(self, x: float, y: float, radius: float) -> float:
        """Distance in m to the nearest point, INF when none lies within radius."""
        best = radius * radius
        found = False
        r = int(math.ceil(radius / self.b))
        cx, cy = int(x // self.b), int(y // self.b)
        for i in range(cx - r, cx + r + 1):
            for j in range(cy - r, cy + r + 1):
                for qx, qy in self.cells.get((i, j), ()):
                    d = (qx - x) ** 2 + (qy - y) ** 2
                    if d <= best:
                        best, found = d, True
        return math.sqrt(best) if found else INF


class PolygonIndex:
    """Distance from a point to the nearest of a set of polygons (0 inside), local metres."""

    def __init__(self, geoms: list[dict[str, Any]], frame: Frame, bucket_m: float):
        self.b, self.frame = bucket_m, frame
        self.segs: dict[tuple[int, int], list[tuple[float, float, float, float]]] = defaultdict(list)
        self.polys: dict[tuple[int, int], list[int]] = defaultdict(list)
        self.mps: list[list] = []
        for geom in geoms:
            mp = polygons_of(geom)
            if not mp:
                continue
            k = len(self.mps)
            self.mps.append(mp)
            xs, ys = [], []
            for poly in mp:
                for ring in poly:
                    pts = [frame.xy(p[0], p[1]) for p in ring]
                    for (ax, ay), (bx, by) in zip(pts, pts[1:]):
                        xs += [ax, bx]
                        ys += [ay, by]
                        for key in self._keys(min(ax, bx), min(ay, by), max(ax, bx), max(ay, by)):
                            self.segs[key].append((ax, ay, bx, by))
            if xs:
                for key in self._keys(min(xs), min(ys), max(xs), max(ys)):
                    self.polys[key].append(k)

    def _keys(self, x0: float, y0: float, x1: float, y1: float):
        for i in range(int(x0 // self.b), int(x1 // self.b) + 1):
            for j in range(int(y0 // self.b), int(y1 // self.b) + 1):
                yield (i, j)

    def distance(self, x: float, y: float, radius: float) -> float:
        """Distance in m to the nearest polygon (0 inside one), INF beyond radius."""
        key = (int(x // self.b), int(y // self.b))
        if self.polys.get(key):
            lon = self.frame.lon0 + x / self.frame.mx
            lat = self.frame.lat0 + y / self.frame.my
            if any(point_in_multipolygon(lon, lat, self.mps[k]) for k in self.polys[key]):
                return 0.0
        best = radius * radius
        found = False
        r = int(math.ceil(radius / self.b))
        seen = set()
        for i in range(key[0] - r, key[0] + r + 1):
            for j in range(key[1] - r, key[1] + r + 1):
                for s in self.segs.get((i, j), ()):
                    if s in seen:
                        continue
                    seen.add(s)
                    d = _seg_dist2(x, y, *s)
                    if d <= best:
                        best, found = d, True
        return math.sqrt(best) if found else INF


def share_within(cells: list[tuple[int, float, float, float]], dist) -> tuple[float, float]:
    """(residents within, all residents) where dist(x, y) is finite."""
    within = total = 0.0
    for _, p, x, y in cells:
        total += p
        if dist(x, y) < INF:
            within += p
    return within, total


# ---------------------------------------------------------------- hazards at a point

class HazardSampler:
    """Which hazard zones hold a point, from the finest grid of the revision that covers it.

    flood_river: river flood depth in m, grid.flood (50 m) where it covers the point,
    else the flood_river band of grid.hazards (100 m); in the zone when above 0.
    flood_coast: coastal zone share, grid.flood then grid.hazards; in the zone above 0.
    wildfire: wildfire:in_zone of the 20 m grid.wildfire tiles, else grid.hazards.
    landslide, liquefaction: <hazard>:in_zone of grid.hazards. A share above 0 means
    some part of the cell lies in the zone, so counts at 100 m are upper estimates.
    """

    def __init__(self, ctx: Context):
        hz = ctx.grid("grid.hazards", ("population",))
        flood = ctx.maybe_grid("grid.flood")
        tiles = ctx.wildfire_tiles()
        self.sources: dict[str, list[tuple[Raster, str]]] = {
            "flood_river": [(g, "flood_river") for g in (flood, hz) if g and g.has("flood_river")],
            "flood_coast": [(g, "flood_coast") for g in (flood, hz) if g and g.has("flood_coast")],
            "wildfire": [(g, "wildfire:in_zone") for g in tiles]
            + ([(hz, "wildfire:in_zone")] if hz.has("wildfire:in_zone") else []),
            "landslide": [(hz, "landslide:in_zone")] if hz.has("landslide:in_zone") else [],
            "liquefaction": [(hz, "liquefaction:in_zone")] if hz.has("liquefaction:in_zone") else [],
        }
        self.hazards = [h for h in ZONE_HAZARDS if self.sources[h]]
        self.used: dict[str, Input] = {}

    def _value(self, hazard: str, lon: float, lat: float) -> float:
        for grid, band in self.sources[hazard]:
            v = grid.at(band, lon, lat)
            if v == v:
                self.used.setdefault(grid.key, grid.input)
                return v
        return math.nan

    def sample(self, lon: float, lat: float) -> tuple[list[str], float | None]:
        """(hazards whose zone holds the point, river flood depth in m or None)."""
        hits = []
        depth = None
        for h in self.hazards:
            v = self._value(h, lon, lat)
            if v == v and v > 0:
                hits.append(h)
                if h == "flood_river":
                    depth = v
        return hits, depth

    def method(self) -> str:
        parts = []
        for h in self.hazards:
            tiles = [g for g, _ in self.sources[h] if g.key.startswith("grid.wildfire.")]
            rest = [f"{g.key} band {b}" for g, b in self.sources[h] if not g.key.startswith("grid.wildfire.")]
            where = ([f"{len(tiles)} grid.wildfire tiles ({tiles[0].cell_m} m) band wildfire:in_zone"]
                     if tiles else []) + rest
            parts.append(f"{h}: {ZONE_RULES[h]} in " + " else ".join(where))
        return "; ".join(parts)

    def inputs(self) -> dict[str, Input]:
        """The grids that answered at least one sample, grid.hazards first."""
        order = sorted(self.used, key=lambda k: (k != "grid.hazards", k))
        return {k: self.used[k] for k in order}
