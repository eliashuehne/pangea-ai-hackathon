"""Build the city layers of the 3D twin from a project's PangeAI exports.

``build_parts`` takes one ``CityInputs``: the project's toolkit exports (buildings,
roads and waterways from ``export_features``; flood, land cover, wildfire and
building height grids from ``export_grid``), optional open-data layers such as OSM
tree points or Catastro building parts with floors (Spain), and the coastal flood
level from the project's check_city numbers. It
returns these parts as JSON-ready dicts:

* ``meta``: local frame, extent, parts and their receipts.
* ``buildings``: footprints in local metres with a height per building.
* ``roads``: road and path centre lines by class.
* ``trees``: tree positions and heights.
* ``grids``: ground cover, permanent water and the worst-case hazard grids,
  each quantised to one byte per cell and base64-encoded.

Only the buildings export is required. A part whose inputs are missing is built
from what is there: no roads export gives an empty roads part, no flood grid gives
no flood grids, no coastal level gives no flood_coast grid.

The import worker builds the inputs with ``inputs_from_import`` after the exports
of a new revision. ``build`` writes Valencia's parts to ``data/city/valencia/`` from
the exports in ``data/raw/``.

Coordinates use a local equirectangular frame around ``origin``: x metres east,
y metres north. Standard library only.

Usage (from backend/): uv run python -m twin_api.city.build [--project valencia|sao_paulo|karachi]
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from ..grid import read_grid
from ..paths import REPO_ROOT

SCHEMA = 1

# Valencia exports, all clipped by the toolkit to boundary_ref e39384d8b7900f24.
VALENCIA = {
    "project": "valencia",
    "boundary_ref": "e39384d8b7900f24",
    "buildings": "1c93ea29099c3ea4",
    "roads": "b0896891eb575025",
    "waterways": "9800863458d2fb85",
    "flood_grid": "b208de52e1b9ee72",
    "height_grid": "e54371a0c1e50938",
    "cover_grid": "28b471bd4bc88dc6",
    "wildfire_grids": ["f918acca8b8e9845", "3196f065595ece15"],
    "coast_level_number": "valencia.limits.flood_coast.level_m",
}

# São Paulo, the second city of the demo: the city boundary 38020ee22ff2a72c (find_place
# 880c3362c486d1fe) is 1,524 km2, so the 3D city covers the 9 x 9 km window with the most
# residents in zones (python -m twin_api.plan.city --focus-km 9). All exports below are for
# that window (bbox). It holds more than 150,000 buildings, so the buildings come in the
# four child areas the toolkit named. São Paulo was the stand-in while the search for the
# second city ran; it was built and checked locally, its exports are not in the repo.
SAO_PAULO = {
    "project": "sao_paulo",
    "boundary_ref": "38020ee22ff2a72c",
    "bbox": [-46.717785, -23.518792, -46.62975, -23.437046],
    "buildings": "e317b3046e43d9f6",
    "more_buildings": ["376990645e6537b9", "0deaf303f4c1653b", "5a3a95ff7a21fa6c"],
    "roads": "9cd22176bddae283",
    "waterways": "c0c8ec719e9b0e55",
    "flood_grid": "03682c3ec4500f50",
    "height_grid": "896906b454621e5b",
    "cover_grid": "01a8947382096317",
    "wildfire_grids": ["883d3c87203e9b92"],
    "zone_grid": "4b0e4a934dfa5f40",
    "coast_level_number": None,  # check_city ac461b71c3457873: coast not modelled for 88.8 % of residents, 0 in the zone
}

# Karachi, the city where the Make Room rule takes the most residents out of the zones
# (about 7.0 million, search of 05.12.2026): boundary 87004ad874975264 (find_place
# c9f61ebf940d9799, Karachi Division, 5,840 km2). The 3D city covers the 8 x 8 km window
# with the most residents in zones (python -m twin_api.plan.city --focus-km 8 on the 200 m grids).
KARACHI = {
    "project": "karachi",
    "boundary_ref": "87004ad874975264",
    "bbox": [66.974794, 24.813265, 67.053846, 24.88513],
    "buildings": "1edee48758f97041",
    "more_buildings": [],
    "roads": "e03a3d6292e238fb",
    "waterways": "33e6dd9966561f80",
    "flood_grid": "b74ee8958702bde1",
    "height_grid": "64446591891e3d94",
    "cover_grid": "36ada82e2dac74e9",
    "wildfire_grids": ["1464442bddaac3f3"],
    "zone_grid": "8be366c43fa55da4",
    "coast_level_number": "karachi.limits.flood_coast.level_m",
}

# Venice and Mumbai for the film's closing sequence; New York and San Francisco follow #277.
VENICE = {
    "project": "venice",
    "boundary_ref": "7781969f1bfc4d67",
    "bbox": [12.29, 45.415, 12.385, 45.458],
    "buildings": "2a71d5ccd6e0826f",
    "more_buildings": [],
    "roads": "f91e9a267333d488",
    "waterways": "5018c5283d407cc8",
    "flood_grid": "7c67694261c07424",
    "height_grid": "0780281e1d2d3770",
    "cover_grid": "a7d58aff78a515c8",
    "wildfire_grids": ["04d978db29cc48e2"],
    "zone_grid": "fb778a145d6fea60",
    "coast_level_number": "venice.limits.flood_coast.level_m",
}

MUMBAI = {
    "project": "mumbai",
    "boundary_ref": "582d96e715e4a7b2",
    "bbox": [72.79, 18.89, 72.93, 19.07],
    "buildings": None,
    "more_buildings": [],
    "roads": "235886c846ed6b4c",
    "waterways": "01fec086f2cb8d6f",
    "flood_grid": "2e2fd42e12e3a2f7",
    "height_grid": "bc085b2ef75e4be6",
    "cover_grid": "bdd931f849283fb8",
    "wildfire_grids": ["ae2cbeea006f8894"],
    "zone_grid": "2bc8003815741d6d",
    "coast_level_number": "mumbai.limits.flood_coast.level_m",
}

# New York and San Francisco for the film's closing overview: whole-city windows from above, no
# footprints or roads. Buildings are blocks from the 100 m height grid (grid_block_buildings); cover,
# water, flood, elevation, wildfire and height come from one 100 m export, the zone bands from the
# hazard grid of the same window (python -m twin_api.plan.city).
NEW_YORK = {
    "project": "new_york",
    "boundary_ref": "5c5913cc240314cd",  # find_place dcd69cb4afb1fc00, New York, 1,219 km2
    "bbox": [-74.05, 40.68, -73.9, 40.88],  # Manhattan and its shores: the Bronx, west Queens, north Brooklyn, Jersey City
    # Footprints over Manhattan and its shores ([-74.05, 40.68, -73.9, 40.88], 238,000 buildings in the
    # toolkit's four child areas) and roads over the whole window (four child areas).
    "buildings": "31d75d08d002a175",
    "more_buildings": ["07924792c8e08057", "ae2c64e47f5e8ea2", "a5cf8f4e0cc39cf0"],
    "roads": "563cd966486783aa",
    "more_roads": ["ba2670b8d46821c6", "a68feee3fb32be83", "e22d6c4925219686"],
    "flood_grid": "cb5870ae4bf08b6c",
    "height_grid": "cb5870ae4bf08b6c",
    "wildfire_grids": ["cb5870ae4bf08b6c"],
    "zone_grid": "53ed6351aa95eac5",
    "coast_level_number": "new_york.limits.flood_coast.level_m",
}
SAN_FRANCISCO = {
    "project": "san_francisco",
    "boundary_ref": "f279439ff5347ad0",  # find_place e8f80a7ed2a551b1, San Francisco county, 601 km2
    "bbox": [-122.53, 37.7, -122.35, 37.84],  # the peninsula tip, the Golden Gate and the bay shore
    # Footprints and roads (Golden Gate Bridge, street grid): 158,634 buildings in the toolkit's four child areas.
    "buildings": "63145d51f4d884f4",
    "more_buildings": ["33385fe93c793432", "b2bc82c3b79bec42", "0c09b07aee079996"],
    "roads": "ab91be6cb3642074",
    "flood_grid": "e1dbf74f11f59d6b",
    "height_grid": "e1dbf74f11f59d6b",
    "wildfire_grids": ["e1dbf74f11f59d6b"],
    "zone_grid": "707d5acddaec4779",
    "coast_level_number": "san_francisco.limits.flood_coast.level_m",
}

CITIES = {"valencia": VALENCIA, "sao_paulo": SAO_PAULO, "karachi": KARACHI, "venice": VENICE,
          "new_york": NEW_YORK, "san_francisco": SAN_FRANCISCO, "mumbai": MUMBAI}

ROAD_CLASSES = [
    "motorway", "trunk", "primary", "secondary", "tertiary", "unclassified",
    "residential", "living_street", "service", "unknown", "track",
    "pedestrian", "footway", "cycleway", "path", "steps",
]
DRIVABLE = {"motorway", "trunk", "primary", "secondary", "tertiary",
            "unclassified", "residential", "living_street", "service"}
WALKABLE = {"pedestrian", "footway", "path", "steps", "living_street"}
# Carriageway widths in metres for drawing; not a measured quantity.
ROAD_WIDTH_M = {
    "motorway": 22, "trunk": 18, "primary": 14, "secondary": 11, "tertiary": 9,
    "unclassified": 7, "residential": 7, "living_street": 6, "service": 4.5,
    "unknown": 5, "track": 3.5, "pedestrian": 6, "footway": 2.5, "cycleway": 2.5,
    "path": 2, "steps": 2.5,
}
STREET_TREE_CLASSES = {"primary", "secondary", "tertiary"}

COVER_CLASSES = ["tree cover", "shrubland", "grassland", "cropland", "built-up",
                 "bare", "water", "wetland"]
FLOOR_HEIGHT_M = 3.2
DEPTH_STEP_M = 0.05  # one byte of depth covers 0 to 12.75 m
ELEV_STEP_M, ELEV_OFFSET_M = 0.5, -20.0  # one byte of elevation covers -20 to 107.5 m
# Drawn height of a tree without a tree_height value or OSM height tag; not a measured quantity.
DEFAULT_TREE_HEIGHT_M = 6.0
TREE_HEIGHT_RANGE_M = (3.0, 25.0)

COAST_LEVEL_SUFFIX = ".limits.flood_coast.level_m"
FEATURE_SUFFIXES = (".geojson", ".json")
GRID_SUFFIXES = (".tif", ".tiff")


# --- inputs ----------------------------------------------------------------

@dataclass
class Source:
    """One input file and the receipt ids it came from."""

    path: Path
    receipt_ids: list[str]
    # cell size in m of an export_grid file, from the toolkit payload when known
    cell_m: float | None = None


def cell_label(source: Source | None, default: int) -> str:
    """The grid's cell size in metres for note text; default when the payload did not say."""
    return str(int((source.cell_m if source else None) or default))


@dataclass
class CoastLevel:
    value_m: float
    number_id: str  # e.g. "valencia.limits.flood_coast.level_m"
    call_id: str


@dataclass
class CityInputs:
    project: str
    boundary_ref: str
    bbox: list[float]  # west, south, east, north
    buildings: Source | None  # export_features buildings GeoJSON (required unless grid_blocks)
    roads: Source | None = None
    waterways: Source | None = None
    flood_grid: Source | None = None  # export_grid with flood_coast, flood_river, elevation bands
    height_grid: Source | None = None  # building_height_100m grid
    cover_grids: list[Source] = field(default_factory=list)  # 20 m land_cover+wildfire tiles, any order
    tree_grid: Source | None = None  # optional grid with tree_height band (cover grid at 100 m)
    trees: Source | None = None  # optional OSM natural=tree points GeoJSON (open data)
    catastro_parts: Source | None = None  # optional Catastro building parts with floors (open data, Spain)
    coast_level: CoastLevel | None = None
    zone_grid: Source | None = None  # optional 100 m hazard grid; its landslide:in_zone band becomes the landslide grid
    more_buildings: list[Source] = field(default_factory=list)  # further buildings exports (the toolkit's child areas)
    more_roads: list[Source] = field(default_factory=list)  # further roads exports (the toolkit's child areas)
    # Whole-city overview without footprints: one block per 100 m cell of the height grid (grid_block_buildings).
    grid_blocks: bool = False


class Frame:
    """Local equirectangular frame: metres east and north of an origin."""

    def __init__(self, lon0: float, lat0: float) -> None:
        self.lon0, self.lat0 = lon0, lat0
        self.mx = 111_320.0 * math.cos(math.radians(lat0))
        self.my = 110_574.0

    def xy(self, lon: float, lat: float) -> tuple[float, float]:
        return (lon - self.lon0) * self.mx, (lat - self.lat0) * self.my

    def as_dict(self) -> dict:
        return {"lon": self.lon0, "lat": self.lat0,
                "m_per_deg_lon": round(self.mx, 3), "m_per_deg_lat": self.my}


def r1(v: float) -> float:
    return round(v, 1)


def raw_path(call_id: str) -> Path:
    matches = sorted((REPO_ROOT / "data/raw").glob(f"{call_id}_*"))
    if not matches:
        raise FileNotFoundError(f"no export for call {call_id} in data/raw/")
    return matches[0]


def load_features(source: Source | None) -> list[dict]:
    if source is None:
        return []
    return json.loads(Path(source.path).read_text(encoding="utf-8")).get("features") or []


def stable_unit(key: str, salt: str = "") -> float:
    """A deterministic number in [0, 1) from a key, for repeatable placement."""
    digest = hashlib.blake2s(f"{salt}:{key}".encode(), digest_size=4).digest()
    return int.from_bytes(digest, "little") / 2**32


class Raster:
    """One band of an export_grid GeoTIFF with lookups by lon/lat."""

    def __init__(self, meta: dict, values: list[float]) -> None:
        self.w, self.h = meta["width"], meta["height"]
        self.west, self.north, self.step = meta["west"], meta["north"], meta["pixel_deg"]
        self.values = values

    def at(self, lon: float, lat: float) -> float:
        c = int((lon - self.west) / self.step)
        r = int((self.north - lat) / self.step)
        if 0 <= c < self.w and 0 <= r < self.h:
            v = self.values[r * self.w + c]
            return 0.0 if math.isnan(v) else v
        return 0.0

    def covers(self, lon: float, lat: float) -> bool:
        """True where the grid has a value: the toolkit leaves cells outside the boundary empty."""
        c = int((lon - self.west) / self.step)
        r = int((self.north - lat) / self.step)
        return 0 <= c < self.w and 0 <= r < self.h and not math.isnan(self.values[r * self.w + c])


def read_bands(source: Source) -> tuple[dict[str, list[float]], dict]:
    names, bands, meta = read_grid(str(source.path))
    return dict(zip(names, bands)), meta


def band_raster(source: Source | None, band: str) -> Raster | None:
    """The named band of a grid as a Raster, or None when the grid or the band is missing."""
    if source is None:
        return None
    bands, meta = read_bands(source)
    return Raster(meta, bands[band]) if band in bands else None


def grid_extent(frame: Frame, meta: dict) -> list[float]:
    west, north, step = meta["west"], meta["north"], meta["pixel_deg"]
    x0, y1 = frame.xy(west, north)
    x1, y0 = frame.xy(west + step * meta["width"], north - step * meta["height"])
    return [r1(x0), r1(y0), r1(x1), r1(y1)]


def b64(values: list[int]) -> str:
    return base64.b64encode(bytes(values)).decode("ascii")


def q_share(v: float) -> int:
    return 0 if math.isnan(v) else max(0, min(255, round(v * 255)))


def q_depth(v: float) -> int:
    return 0 if math.isnan(v) or v <= 0 else max(1, min(255, round(v / DEPTH_STEP_M)))


def q_elev(v: float) -> int:
    return 0 if math.isnan(v) else max(0, min(255, round((v - ELEV_OFFSET_M) / ELEV_STEP_M)))


def receipts(*sources: Source | None) -> list[str]:
    """Receipt ids of the given sources, in order, without repeats."""
    out: list[str] = []
    for source in sources:
        for rid in source.receipt_ids if source else []:
            if rid and rid not in out:
                out.append(rid)
    return out


def register_number(number_id: str) -> dict:
    register = json.loads((REPO_ROOT / "data/numbers.json").read_text(encoding="utf-8"))
    for entry in register["numbers"]:
        if entry["id"] == number_id:
            return entry
    raise KeyError(f"{number_id} is not in data/numbers.json")


# --- buildings -------------------------------------------------------------

def outer_rings(geometry: dict) -> list[list[list[float]]]:
    if geometry["type"] == "Polygon":
        return [geometry["coordinates"][0]]
    if geometry["type"] == "MultiPolygon":
        return [poly[0] for poly in geometry["coordinates"]]
    return []


def ring_area(ring: list[tuple[float, float]]) -> float:
    return 0.5 * sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]))


class PartIndex:
    """Catastro building parts in local metres on a uniform grid, for floors at a point.

    Each part is stored once per grid cell its bbox touches; a lookup tests only the
    parts of the point's cell, so 44 000 footprints against 215 000 parts stay fast.
    """

    def __init__(self, frame: Frame, source: Source, cell: float = 40.0) -> None:
        from ..opendata.catastro import read_parts_file

        self.cell = cell
        self.buckets: dict[tuple[int, int], list[int]] = {}
        self.parts: list[tuple[float, float, float, float, int, list[list[tuple[float, float]]]]] = []
        for feature in read_parts_file(Path(source.path)):
            floors = (feature.get("properties") or {}).get("floors")
            if not isinstance(floors, (int, float)) or floors <= 0:
                continue
            geometry = feature.get("geometry") or {}
            if geometry.get("type") == "Polygon":
                polys = [geometry["coordinates"]]
            elif geometry.get("type") == "MultiPolygon":
                polys = geometry["coordinates"]
            else:
                continue
            for poly in polys:
                rings = [[frame.xy(p[0], p[1]) for p in ring] for ring in poly if len(ring) >= 4]
                if not rings:
                    continue
                xs, ys = [p[0] for p in rings[0]], [p[1] for p in rings[0]]
                box = (min(xs), min(ys), max(xs), max(ys))
                k = len(self.parts)
                self.parts.append((*box, int(floors), rings))
                for i in range(int(box[0] // cell), int(box[2] // cell) + 1):
                    for j in range(int(box[1] // cell), int(box[3] // cell) + 1):
                        self.buckets.setdefault((i, j), []).append(k)

    @staticmethod
    def _in_ring(x: float, y: float, ring: list[tuple[float, float]]) -> bool:
        hit = False
        for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]):
            if (y0 > y) != (y1 > y) and x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
                hit = not hit
        return hit

    def floors_at(self, x: float, y: float) -> int | None:
        """The most floors above ground of the parts that contain the point, or None."""
        best = None
        for k in self.buckets.get((int(x // self.cell), int(y // self.cell)), ()):
            x0, y0, x1, y1, floors, rings = self.parts[k]
            if not (x0 <= x <= x1 and y0 <= y <= y1) or (best is not None and floors <= best):
                continue
            if self._in_ring(x, y, rings[0]) and not any(self._in_ring(x, y, h) for h in rings[1:]):
                best = floors
        return best


def footprint_centroid(pts: list[tuple[float, float]]) -> tuple[float, float]:
    """Area centroid of a footprint in local metres, the vertex mean for a degenerate ring."""
    a = cx = cy = 0.0
    for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]):
        f = x0 * y1 - x1 * y0
        a += f
        cx += (x0 + x1) * f
        cy += (y0 + y1) * f
    if abs(a) < 1e-9:
        return sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
    return cx / (3 * a), cy / (3 * a)


BLOCK_MAX_SIDE = 0.82  # largest block side as a share of the cell side, so streets stay between blocks
BLOCK_MIN_BUILT_M2 = 300.0  # cells with less built surface get no block


def simplified_blocks(frame: Frame, inputs: CityInputs, height_grid: Raster | None) -> tuple[list, list]:
    """One block per 100 m zone-grid cell with built surface (cities without a buildings export)."""
    zones, meta = read_bands(inputs.zone_grid)
    built = zones.get("built_surface")
    if built is None:
        return [], []
    w, h, west, north, step = meta["width"], meta["height"], meta["west"], meta["north"], meta["pixel_deg"]
    rows, footprints = [], []
    for r in range(h):
        for c in range(w):
            b = built[r * w + c]
            if math.isnan(b) or b < BLOCK_MIN_BUILT_M2:
                continue
            lon, lat = west + (c + 0.5) * step, north - (r + 0.5) * step
            cell_x, cell_y = step * frame.mx, step * frame.my
            share = min(1.0, b / (cell_x * cell_y))
            side = min(BLOCK_MAX_SIDE, math.sqrt(share))
            key = f"{c}_{r}"
            jx = (stable_unit(key, "bx") - 0.5) * (1 - side) * cell_x * 0.5
            jy = (stable_unit(key, "by") - 0.5) * (1 - side) * cell_y * 0.5
            cx, cy = frame.xy(lon, lat)
            cx, cy = cx + jx, cy + jy
            hx, hy = side * cell_x / 2, side * cell_y / 2
            height = height_grid.at(lon, lat) if height_grid is not None else 0.0
            height = max(height, FLOOR_HEIGHT_M) * (0.85 + 0.3 * stable_unit(key, "h"))
            pts = [(r1(cx - hx), r1(cy - hy)), (r1(cx + hx), r1(cy - hy)),
                   (r1(cx + hx), r1(cy + hy)), (r1(cx - hx), r1(cy + hy))]
            rows.append([r1(height)] + [v for p in pts for v in p])
            footprints.append(pts)
    return rows, footprints


# A cell becomes a block when its land_cover built-up share reaches this; the block covers that share of the cell.
BLOCK_MIN_BUILT = 0.25
BLOCK_MAX_COVER = 0.7
BLOCK_DEFAULT_FLOORS = 3


def grid_block_buildings(frame: Frame, inputs: CityInputs) -> tuple[dict, list]:
    """Simplified buildings for a whole-city overview (film shots from above): one square block per
    100 m cell of the height grid whose land_cover built-up share is at least BLOCK_MIN_BUILT. The block
    is centred in the cell, covers min(built-up share, BLOCK_MAX_COVER) of its area and is as tall as the
    cell's building_height_100m (at least one floor). Drawn shapes, not footprints."""
    bands, meta = read_bands(inputs.height_grid)
    built = bands["land_cover:built-up"]
    # Without a building_height_100m band (New York: the toolkit's height export did not finish in
    # time) every block is BLOCK_DEFAULT_FLOORS floors tall, a drawn height, not a measured one.
    height = bands.get("building_height_100m") or [float("nan")] * len(built)
    fallback = BLOCK_DEFAULT_FLOORS * FLOOR_HEIGHT_M if "building_height_100m" not in bands else FLOOR_HEIGHT_M
    w, h, west, north, step = meta["width"], meta["height"], meta["west"], meta["north"], meta["pixel_deg"]
    rows, footprints = [], []
    for r in range(h):
        for c in range(w):
            k = r * w + c
            b = built[k]
            if math.isnan(b) or b < BLOCK_MIN_BUILT:
                continue
            hm = height[k]
            hm = fallback if math.isnan(hm) or hm < FLOOR_HEIGHT_M else hm
            x0, y1 = frame.xy(west + c * step, north - r * step)
            x1, y0 = frame.xy(west + (c + 1) * step, north - (r + 1) * step)
            f = math.sqrt(min(b, BLOCK_MAX_COVER))
            cx, cy, hx, hy = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) * f / 2, (y1 - y0) * f / 2
            pts = [(r1(cx - hx), r1(cy - hy)), (r1(cx + hx), r1(cy - hy)),
                   (r1(cx + hx), r1(cy + hy)), (r1(cx - hx), r1(cy + hy))]
            rows.append([r1(hm)] + [v for p in pts for v in p])
            footprints.append(pts)
    out = {
        "schema": SCHEMA,
        "receipt_ids": receipts(inputs.height_grid),
        "height_sources": ({"building_height_100m": len(rows)} if "building_height_100m" in bands
                           else {"default": len(rows)}),
        "floor_height_m": FLOOR_HEIGHT_M,
        "note": (f"Simplified blocks for the whole-city view, not footprints: one block per 100 m cell whose "
                 f"land_cover built-up share is at least {BLOCK_MIN_BUILT}, covering that share of the cell "
                 f"(at most {BLOCK_MAX_COVER}), "
                 + ("as tall as the cell's building_height_100m." if "building_height_100m" in bands
                    else f"{BLOCK_DEFAULT_FLOORS} floors tall (no height grid; a drawn height).")),
        "count": len(rows),
        "buildings": rows,
    }
    return out, footprints


def build_buildings(frame: Frame, inputs: CityInputs) -> tuple[dict, list]:
    if inputs.grid_blocks:
        return grid_block_buildings(frame, inputs)
    height_grid = band_raster(inputs.height_grid, "building_height_100m")
    parts = PartIndex(frame, inputs.catastro_parts) if inputs.catastro_parts is not None else None
    rows, footprints = [], []
    counts = {"height_m": 0, "num_floors": 0, "building_height_100m": 0}
    if parts is not None:
        counts["catastro"] = 0
    if height_grid is None:
        counts["default"] = 0
    features = [f for src in (inputs.buildings, *inputs.more_buildings) for f in load_features(src)]
    for feature in features:
        props = feature.get("properties") or {}
        for ring in outer_rings(feature.get("geometry") or {"type": None}):
            pts = [frame.xy(lon, lat) for lon, lat, *_ in ring]
            if len(pts) > 1 and pts[0] == pts[-1]:
                pts = pts[:-1]
            pts = [(r1(x), r1(y)) for x, y in pts]
            dedup = [p for i, p in enumerate(pts) if p != pts[i - 1]]
            if len(dedup) < 3 or abs(ring_area(dedup)) < 4:
                continue
            if props.get("height_m"):
                height, source = float(props["height_m"]), "height_m"
            elif props.get("num_floors"):
                height, source = props["num_floors"] * FLOOR_HEIGHT_M, "num_floors"
            elif parts is not None and (floors := parts.floors_at(*footprint_centroid(dedup))):
                height, source = floors * FLOOR_HEIGHT_M, "catastro"
            elif height_grid is not None:
                lon = sum(p[0] for p in ring) / len(ring)
                lat = sum(p[1] for p in ring) / len(ring)
                height, source = max(height_grid.at(lon, lat), FLOOR_HEIGHT_M), "building_height_100m"
            else:
                height, source = FLOOR_HEIGHT_M, "default"
            counts[source] += 1
            flat = [c for p in dedup for c in p]
            rows.append([r1(height)] + flat)
            footprints.append(dedup)
    if not features and inputs.zone_grid is not None:
        counts = {"block": 0}
        rows, footprints = simplified_blocks(frame, inputs, height_grid)
        counts["block"] = len(rows)
        return {
            "schema": SCHEMA,
            "receipt_ids": receipts(inputs.zone_grid, inputs.height_grid if height_grid else None),
            "height_sources": counts,
            "floor_height_m": FLOOR_HEIGHT_M,
            "note": ("No buildings export: one simplified block per 100 m cell of the zone grid with built "
                     "surface, its side the square root of the cell's built_surface share (at most "
                     f"{BLOCK_MAX_SIDE:.0%} of the cell), its height the building_height_100m cell, else "
                     "one floor_height_m. A drawing of built density, not of single buildings."),
            "count": len(rows),
            "buildings": rows,
        }, footprints
    note = ("Height is the export's height_m, else num_floors x floor_height_m, else the "
            "building_height_100m grid cell at the footprint centre. Holes are not drawn.")
    if height_grid is None:
        note = ("Height is the export's height_m, else num_floors x floor_height_m, else one "
                "floor_height_m (default): the import has no building_height_100m grid. "
                "Holes are not drawn.")
    if parts is not None:
        note = note.replace("num_floors x floor_height_m, else ",
                            "num_floors x floor_height_m, else the floors above ground of the Catastro "
                            "building part that contains the footprint centroid x floor_height_m (catastro), "
                            "else ", 1)
    catastro = inputs.catastro_parts if parts is not None and counts.get("catastro") else None
    out = {
        "schema": SCHEMA,
        "receipt_ids": receipts(inputs.buildings, *inputs.more_buildings,
                                inputs.height_grid if height_grid else None, catastro),
        "height_sources": counts,
        "floor_height_m": FLOOR_HEIGHT_M,
        "note": note,
        "count": len(rows),
        "buildings": rows,
    }
    return out, footprints


# --- roads -----------------------------------------------------------------

def build_roads(frame: Frame, inputs: CityInputs) -> dict:
    index = {name: i for i, name in enumerate(ROAD_CLASSES)}
    rows = []
    for feature in [f for src in (inputs.roads, *inputs.more_roads) for f in load_features(src)]:
        cls = (feature.get("properties") or {}).get("class") or "unknown"
        geometry = feature.get("geometry") or {}
        if cls not in index or geometry.get("type") != "LineString":
            continue
        pts = [frame.xy(lon, lat) for lon, lat, *_ in geometry["coordinates"]]
        flat = [r1(c) for p in pts for c in p]
        if len(flat) >= 4:
            rows.append([index[cls]] + flat)
    waterways = []
    for feature in load_features(inputs.waterways):
        geometry = feature.get("geometry") or {}
        if geometry.get("type") != "LineString":
            continue
        pts = [frame.xy(lon, lat) for lon, lat, *_ in geometry["coordinates"]]
        waterways.append([r1(c) for p in pts for c in p])
    return {
        "schema": SCHEMA,
        "receipt_ids": receipts(inputs.roads, *inputs.more_roads, inputs.waterways),
        "classes": [
            {"name": name, "width_m": ROAD_WIDTH_M[name],
             "drivable": name in DRIVABLE, "walkable": name in WALKABLE}
            for name in ROAD_CLASSES
        ],
        "note": "width_m is a drawing width per class, not a measured carriageway width.",
        "count": len(rows),
        "roads": rows,
        "waterways": waterways,
    }


# --- trees -----------------------------------------------------------------

class FootprintIndex:
    """Buckets building footprints on a coarse grid for point-in-building tests."""

    def __init__(self, footprints: list, cell: float = 50.0) -> None:
        self.cell = cell
        self.buckets: dict[tuple[int, int], list] = {}
        for ring in footprints:
            xs, ys = [p[0] for p in ring], [p[1] for p in ring]
            box = (min(xs), min(ys), max(xs), max(ys))
            for i in range(int(box[0] // cell), int(box[2] // cell) + 1):
                for j in range(int(box[1] // cell), int(box[3] // cell) + 1):
                    self.buckets.setdefault((i, j), []).append((box, ring))

    def inside(self, x: float, y: float) -> bool:
        for box, ring in self.buckets.get((int(x // self.cell), int(y // self.cell)), ()):
            if not (box[0] <= x <= box[2] and box[1] <= y <= box[3]):
                continue
            hit = False
            for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]):
                if (y0 > y) != (y1 > y) and x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
                    hit = not hit
            if hit:
                return True
        return False


def clamp_tree(h: float) -> float:
    return r1(max(TREE_HEIGHT_RANGE_M[0], min(h, TREE_HEIGHT_RANGE_M[1])))


def tag_height(props: dict) -> float | None:
    """The OSM height tag of a tree in metres, if it parses as a number."""
    tags = props.get("tags") if isinstance(props.get("tags"), dict) else {}
    raw = props.get("height", tags.get("height"))
    if isinstance(raw, (int, float)):
        return float(raw) if raw > 0 else None
    match = re.match(r"\s*([0-9]+(?:[.,][0-9]+)?)\s*(m|metres?|meters?)?\s*$", str(raw or ""))
    return float(match.group(1).replace(",", ".")) if match else None


def tree_points(features: list[dict]):
    for feature in features:
        geometry = feature.get("geometry") or {}
        props = feature.get("properties") or {}
        if geometry.get("type") == "Point":
            yield geometry["coordinates"], props
        elif geometry.get("type") == "MultiPoint":
            for coords in geometry["coordinates"]:
                yield coords, props


def osm_trees(frame: Frame, inputs: CityInputs, index: FootprintIndex,
              heights: Raster | None) -> dict:
    west, south, east, north = inputs.bbox
    rows: list[list[float]] = []
    per_source = {"osm": 0}
    for (lon, lat, *_), props in tree_points(load_features(inputs.trees)):
        if not (west <= lon <= east and south <= lat <= north):
            continue
        if heights is not None and not heights.covers(lon, lat):
            continue
        x, y = frame.xy(lon, lat)
        if index.inside(x, y):
            continue
        h = tag_height(props) or (heights.at(lon, lat) if heights else 0.0) or DEFAULT_TREE_HEIGHT_M
        rows.append([round(x), round(y), clamp_tree(h)])
        per_source["osm"] += 1
    clip = ("inside the boundary (where the boundary-clipped tree_height grid has values)"
            if heights is not None else "inside the project bbox")
    return {
        "schema": SCHEMA,
        "receipt_ids": receipts(inputs.trees, inputs.tree_grid if heights else None),
        "per_source": per_source,
        "note": (f"osm trees are the OpenStreetMap natural=tree points {clip} and outside "
                 "building footprints. Height is the point's OSM height tag, else the "
                 f"tree_height grid cell, else a drawing default of {DEFAULT_TREE_HEIGHT_M} m, "
                 f"limited to {TREE_HEIGHT_RANGE_M[0]} to {TREE_HEIGHT_RANGE_M[1]} m. "
                 "No trees are synthesised."),
        "count": len(rows),
        "trees": rows,
    }


def build_trees(frame: Frame, inputs: CityInputs, footprints: list, roads: dict) -> dict:
    heights = band_raster(inputs.tree_grid, "tree_height")
    index = FootprintIndex(footprints)
    if inputs.trees is not None:
        return osm_trees(frame, inputs, index, heights)
    rows: list[list[float]] = []
    per_source = {"tree_cover": 0, "street": 0}
    used: list[Source] = []

    # Trees from the 20 m tree cover share inside the boundary: up to two per cell, in proportion.
    for source in inputs.cover_grids:
        bands, meta = read_bands(source)
        share = bands.get("land_cover:tree cover")
        if share is None:
            continue
        used.append(source)
        key = source.receipt_ids[0] if source.receipt_ids else source.path.name
        w, step = meta["width"], meta["pixel_deg"]
        for k, s in enumerate(share):
            if math.isnan(s) or s <= 0:
                continue
            r, c = divmod(k, w)
            n = round(s * 2 + stable_unit(f"{key}:{k}", "n") - 0.5)
            for t in range(n):
                lon = meta["west"] + (c + stable_unit(f"{key}:{k}:{t}", "x")) * step
                lat = meta["north"] - (r + stable_unit(f"{key}:{k}:{t}", "y")) * step
                if heights is not None and not heights.covers(lon, lat):
                    continue
                x, y = frame.xy(lon, lat)
                if index.inside(x, y):
                    continue
                h = (heights.at(lon, lat) if heights else 0.0) or DEFAULT_TREE_HEIGHT_M
                rows.append([round(x), round(y), clamp_tree(h)])
                per_source["tree_cover"] += 1

    # Street trees along wide roads, for the look of the scene.
    classes = roads["classes"]
    for row in roads["roads"]:
        cls = classes[row[0]]
        if cls["name"] not in STREET_TREE_CLASSES:
            continue
        offset = cls["width_m"] / 2 + 2.0
        pts = list(zip(row[1::2], row[2::2]))
        carry = 0.0
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            seg = math.hypot(x1 - x0, y1 - y0)
            if seg < 1e-6:
                continue
            ux, uy = (x1 - x0) / seg, (y1 - y0) / seg
            d = carry
            while d < seg:
                for side in (-1, 1):
                    x = x0 + ux * d - uy * offset * side
                    y = y0 + uy * d + ux * offset * side
                    if not index.inside(x, y):
                        h = 7.0 + 4.0 * stable_unit(f"{x:.1f}:{y:.1f}", "h")
                        rows.append([round(x), round(y), r1(h)])
                        per_source["street"] += 1
                d += 14.0
            carry = d - seg
    tree_grid = inputs.tree_grid if heights is not None and used else None
    roads_used = inputs.roads if per_source["street"] else None
    return {
        "schema": SCHEMA,
        "receipt_ids": receipts(*used, tree_grid, roads_used),
        "per_source": per_source,
        "note": (f"tree_cover trees are placed in {cell_label(used[0], 20) if used else '20'} m cells "
                 "in proportion to the land_cover "
                 "tree cover share (at most two per cell, only where the boundary-clipped cover grid has "
                 "values), with the tree_height grid as height. street trees line "
                 "primary, secondary and tertiary roads every 14 m for the look of the scene; "
                 "they are not counted in any number."),
        "count": len(rows),
        "trees": rows,
    }


# --- grids -----------------------------------------------------------------

def build_grids(frame: Frame, inputs: CityInputs) -> dict:
    def grid(name, meta, values, unit, encoding, receipt_ids, note):
        return {"key": name, "width": meta["width"], "height": meta["height"],
                "extent": grid_extent(frame, meta), "unit": unit, "encoding": encoding,
                "receipt_ids": receipt_ids, "note": note, "data": b64(values)}

    # Ground cover and wildfire from the 20 m tiles, north first.
    tiles = []
    for source in inputs.cover_grids:
        bands, meta = read_bands(source)
        if all(f"land_cover:{name}" in bands for name in COVER_CLASSES):
            tiles.append((bands, meta, source))
    tiles.sort(key=lambda h: -h[1]["north"])
    if tiles:
        w = tiles[0][1]["width"]
        tiles = [t for t in tiles if t[1]["width"] == w]
    cover_part: list[dict] = []
    fire_part: list[dict] = []
    if tiles:
        cover, water, fire = [], [], []
        has_fire = all("wildfire:in_zone" in bands for bands, _, _ in tiles)
        for bands, meta, _ in tiles:
            shares = [bands[f"land_cover:{name}"] for name in COVER_CLASSES]
            for k in range(meta["width"] * meta["height"]):
                vals = [0.0 if math.isnan(s[k]) else s[k] for s in shares]
                best = max(range(len(vals)), key=vals.__getitem__)
                cover.append(best + 1 if vals[best] > 0 else 0)
                water.append(q_share(vals[COVER_CLASSES.index("water")]))
                if has_fire:
                    fire.append(q_share(bands["wildfire:in_zone"][k]))
        total_h = sum(m["height"] for _, m, _ in tiles)
        cover_meta = dict(tiles[0][1], height=total_h)
        wild = receipts(*(source for _, _, source in tiles))
        cover_cell = cell_label(tiles[0][2], 20)
        cover_part = [
            grid("cover", cover_meta, cover, "class", {"classes": ["none", *COVER_CLASSES]},
                 wild, f"Dominant land_cover class of each {cover_cell} m cell."),
            grid("water", cover_meta, water, "share", {"scale": 1 / 255},
                 wild, f"land_cover water share of each {cover_cell} m cell."),
        ]
        if has_fire:
            fire_part = [grid("wildfire", cover_meta, fire, "share", {"scale": 1 / 255},
                              wild, f"wildfire:in_zone share of each {cover_cell} m cell.")]

    flood_part: list[dict] = []
    if inputs.flood_grid is not None:
        flood, fmeta = read_bands(inputs.flood_grid)
        if "flood_river" in flood:
            river = [q_depth(v) for v in flood["flood_river"]]
            flood_part.append(
                grid("flood_river", fmeta, river, "m", {"scale": DEPTH_STEP_M},
                     receipts(inputs.flood_grid),
                     f"Mean depth of the 1-in-500-year river flood (flood_river band), "
                     f"{cell_label(inputs.flood_grid, 50)} m cells."))
        level = inputs.coast_level
        if level is not None and "flood_coast" in flood and "elevation" in flood:
            coast_level = level.value_m
            coast = []
            for share, elev in zip(flood["flood_coast"], flood["elevation"]):
                if math.isnan(share) or share <= 0 or math.isnan(elev):
                    coast.append(0)
                else:
                    coast.append(q_depth(max(coast_level - elev, DEPTH_STEP_M)))
            flood_part.append(
                grid("flood_coast", fmeta, coast, "m", {"scale": DEPTH_STEP_M},
                     receipts(inputs.flood_grid) + [c for c in [level.call_id] if c],
                     (f"Water depth drawn in the coastal flood zone: coastal flood level "
                      f"{coast_level} m ({level.number_id}) minus the cell's mean elevation, at least "
                      f"{DEPTH_STEP_M} m where the flood_coast zone share is above 0.")))
        if "elevation" in flood:
            flood_part.append(
                grid("elevation", fmeta, [q_elev(v) for v in flood["elevation"]], "m",
                     {"scale": ELEV_STEP_M, "offset": ELEV_OFFSET_M}, receipts(inputs.flood_grid),
                     (f"Mean elevation above sea level of each {cell_label(inputs.flood_grid, 50)} m cell "
                      f"(elevation band of the flood "
                      f"export), in steps of {ELEV_STEP_M} m from {ELEV_OFFSET_M} m. Same cells as "
                      "flood_river and flood_coast, so a flood surface is elevation plus depth. "
                      "Cells outside the boundary read as the lowest step.")))

    slide_part: list[dict] = []
    if inputs.zone_grid is not None:
        zones, zmeta = read_bands(inputs.zone_grid)
        zone_cell = cell_label(inputs.zone_grid, 100)
        notes = {
            "landslide": f"landslide:in_zone share of each {zone_cell} m cell (susceptibility moderate or higher).",
            "liquefaction": f"liquefaction:in_zone share of each {zone_cell} m cell (class high and quake_pga at least 0.1 g).",
        }
        for key, note in notes.items():
            band = zones.get(f"{key}:in_zone")
            if band is not None and any(not math.isnan(v) and v > 0 for v in band):
                slide_part.append(grid(key, zmeta, [q_share(v) for v in band], "share", {"scale": 1 / 255},
                                       receipts(inputs.zone_grid), note))
        fire = zones.get("wildfire:in_zone")
        if not fire_part and fire is not None and any(not math.isnan(v) and v > 0 for v in fire):
            fire_part = [grid("wildfire", zmeta, [q_share(v) for v in fire], "share", {"scale": 1 / 255},
                              receipts(inputs.zone_grid),
                              f"wildfire:in_zone share of each {zone_cell} m cell (the cover tiles carry no wildfire band).")]

    return {
        "schema": SCHEMA,
        "rows": "north to south, columns west to east",
        "grids": cover_part + flood_part + fire_part + slide_part,
    }


# --- parts -----------------------------------------------------------------

def build_parts(inputs: CityInputs) -> dict[str, dict]:
    """Return {"meta": ..., "buildings": ..., "roads": ..., "trees": ..., "grids": ...} as JSON-ready dicts."""
    bbox = inputs.bbox
    frame = Frame(round((bbox[0] + bbox[2]) / 2, 5), round((bbox[1] + bbox[3]) / 2, 5))

    buildings, footprints = build_buildings(frame, inputs)
    roads = build_roads(frame, inputs)
    trees = build_trees(frame, inputs, footprints, roads)
    grids = build_grids(frame, inputs)
    x0, y0 = frame.xy(bbox[0], bbox[1])
    x1, y1 = frame.xy(bbox[2], bbox[3])
    parts = {"buildings": buildings, "roads": roads, "trees": trees, "grids": grids}
    meta = {
        "schema": SCHEMA,
        "project": inputs.project,
        "boundary_ref": inputs.boundary_ref,
        "frame": {"kind": "local_equirectangular", "axes": "x east, y north, metres",
                  "origin": frame.as_dict()},
        "extent": [r1(x0), r1(y0), r1(x1), r1(y1)],
        "parts": {
            name: {"count": part.get("count", len(part.get("grids", []))),
                   "receipt_ids": part["receipt_ids"] if "receipt_ids" in part
                   else sorted({r for g in part["grids"] for r in g["receipt_ids"]})}
            for name, part in parts.items()
        },
    }
    return {"meta": meta, **parts}


def _pick(result: Any, suffixes: tuple[str, ...]) -> Source | None:
    """The first file of a step result with one of the suffixes, as a Source."""
    if result is None:
        return None
    files = [Path(f) for f in (getattr(result, "files", None) or [])]
    call_ids = getattr(result, "call_ids", None)
    if call_ids is None:
        call_id = getattr(result, "call_id", None)
        call_ids = [call_id] if call_id else []
    payload = getattr(result, "payload", None)
    cell_m = payload.get("cell_m") if isinstance(payload, dict) else None
    for f in files:
        if f.suffix.lower() in suffixes:
            return Source(f, list(call_ids), cell_m)
    return None


def inputs_from_import(project: str, boundary_ref: str, bbox: list[float],
                       results: Mapping[str, Any], check_numbers: list[dict] | None,
                       open_layers: Mapping[str, Source] | None) -> CityInputs:
    """CityInputs from the step results of an import (keys of workflow/recipe.py).

    ``results`` maps step keys to objects with ``.files`` and ``.call_id``;
    ``check_numbers`` are the NumberEntry dicts of workflow/check.py; ``open_layers``
    maps open-data layer keys (``osm.trees``) to Sources. Only the buildings export is
    required: without it this raises ValueError.
    """
    buildings = _pick(results.get("features.buildings"), FEATURE_SUFFIXES)
    if buildings is None:
        raise ValueError(f"{project}: the import has no buildings export (features.buildings)")

    def wildfire_number(key: str) -> int:
        tail = key.rsplit(".", 1)[-1]
        return int(tail) if tail.isdigit() else 0

    wildfire_keys = sorted((k for k in results if k.startswith("grid.wildfire.")), key=wildfire_number)
    cover_grids = [s for s in (_pick(results[k], GRID_SUFFIXES) for k in wildfire_keys) if s]

    coast_level = None
    for entry in check_numbers or []:
        if str(entry.get("id", "")).endswith(COAST_LEVEL_SUFFIX) and entry.get("value") is not None:
            try:
                value = float(entry["value"])
            except (TypeError, ValueError):
                continue
            coast_level = CoastLevel(value_m=value, number_id=entry["id"],
                                     call_id=entry.get("call_id") or "")
            break

    layers = open_layers or {}
    return CityInputs(
        project=project,
        boundary_ref=boundary_ref,
        bbox=list(bbox),
        buildings=buildings,
        roads=_pick(results.get("features.roads"), FEATURE_SUFFIXES),
        waterways=_pick(results.get("features.waterways"), FEATURE_SUFFIXES),
        flood_grid=_pick(results.get("grid.flood"), GRID_SUFFIXES),
        height_grid=_pick(results.get("grid.building_height"), GRID_SUFFIXES),
        cover_grids=cover_grids,
        tree_grid=_pick(results.get("grid.cover"), GRID_SUFFIXES),
        trees=layers.get("osm.trees"),
        catastro_parts=layers.get("catastro.parts"),
        coast_level=coast_level,
    )


def valencia_inputs(cfg: dict = VALENCIA) -> CityInputs:
    """CityInputs for Valencia from the exports in data/raw/ and the number register."""
    def src(call_id: str) -> Source:
        return Source(raw_path(call_id), [call_id])

    boundary = json.loads((REPO_ROOT / "data/boundary.geojson").read_text(encoding="utf-8"))
    level = register_number(cfg["coast_level_number"])
    return CityInputs(
        project=cfg["project"],
        boundary_ref=cfg["boundary_ref"],
        bbox=boundary["features"][0]["properties"]["bbox_toolkit"],
        buildings=src(cfg["buildings"]),
        roads=src(cfg["roads"]),
        waterways=src(cfg["waterways"]),
        flood_grid=src(cfg["flood_grid"]),
        height_grid=src(cfg["height_grid"]),
        cover_grids=[src(c) for c in cfg["wildfire_grids"]],
        tree_grid=src(cfg["cover_grid"]),
        coast_level=CoastLevel(float(level["value"]), level["id"], level["call_id"]),
    )


def city_inputs(cfg: dict) -> CityInputs:
    """CityInputs for a city whose exports cover cfg["bbox"] (a focus window)."""
    def src(call_id: str | None) -> Source | None:
        return Source(raw_path(call_id), [call_id]) if call_id else None

    level = None
    if cfg.get("coast_level_number"):
        n = register_number(cfg["coast_level_number"])
        level = CoastLevel(float(n["value"]), n["id"], n["call_id"])
    return CityInputs(
        project=cfg["project"],
        boundary_ref=cfg["boundary_ref"],
        bbox=list(cfg["bbox"]),
        buildings=src(cfg.get("buildings")),
        roads=src(cfg.get("roads")),
        waterways=src(cfg.get("waterways")),
        flood_grid=src(cfg.get("flood_grid")),
        height_grid=src(cfg.get("height_grid")),
        cover_grids=[src(c) for c in cfg.get("wildfire_grids", [])],
        tree_grid=src(cfg.get("cover_grid")),
        coast_level=level,
        zone_grid=src(cfg.get("zone_grid")),
        more_buildings=[src(c) for c in cfg.get("more_buildings", [])],
        grid_blocks=bool(cfg.get("grid_blocks")),
        more_roads=[src(c) for c in cfg.get("more_roads", [])],
    )


def write_parts(parts: dict[str, dict], out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, part in parts.items():
        (out_dir / f"{name}.json").write_text(
            json.dumps(part, separators=(",", ":")) + "\n", encoding="utf-8")
    return out_dir


def build(cfg: dict = VALENCIA) -> Path:
    inputs = valencia_inputs(cfg) if cfg is VALENCIA else city_inputs(cfg)
    return write_parts(build_parts(inputs), REPO_ROOT / "data/city" / cfg["project"])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project", default="valencia", choices=sorted(CITIES))
    args = parser.parse_args()
    out = build(CITIES[args.project])
    for path in sorted(out.iterdir()):
        print(f"{path.relative_to(REPO_ROOT)}  {path.stat().st_size / 1e6:.2f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
