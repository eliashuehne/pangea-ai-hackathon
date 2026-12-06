"""Build the city layers of the 3D twin from the PangeAI exports.

Inputs are the toolkit exports of Valencia in ``data/raw/`` (buildings, roads
and waterways from ``export_features``; flood, land cover, wildfire and
building height grids from ``export_grid``) and the coastal flood level from
the number register. Outputs go to ``data/city/<project>/``:

* ``meta.json``: local frame, extent, parts and their receipts.
* ``buildings.json``: footprints in local metres with a height per building.
* ``roads.json``: road and path centre lines by class.
* ``trees.json``: tree positions and heights.
* ``grids.json``: ground cover, permanent water and the worst-case hazard grids,
  each quantised to one byte per cell and base64-encoded.

Coordinates use a local equirectangular frame around ``origin``: x metres east,
y metres north. Standard library only.

Usage (from backend/): uv run python -m twin_api.city.build [--project valencia]
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import math
from pathlib import Path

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


def load_features(call_id: str) -> list[dict]:
    return json.loads(raw_path(call_id).read_text(encoding="utf-8"))["features"]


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


def read_bands(call_id: str) -> tuple[dict[str, list[float]], dict]:
    names, bands, meta = read_grid(str(raw_path(call_id)))
    return dict(zip(names, bands)), meta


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


def build_buildings(frame: Frame, cfg: dict) -> tuple[dict, list]:
    bands, meta = read_bands(cfg["height_grid"])
    height_grid = Raster(meta, bands["building_height_100m"])
    rows, footprints = [], []
    counts = {"height_m": 0, "num_floors": 0, "building_height_100m": 0}
    for feature in load_features(cfg["buildings"]):
        props = feature["properties"]
        for ring in outer_rings(feature["geometry"]):
            pts = [frame.xy(lon, lat) for lon, lat in ring]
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
            else:
                lon = sum(p[0] for p in ring) / len(ring)
                lat = sum(p[1] for p in ring) / len(ring)
                height, source = max(height_grid.at(lon, lat), FLOOR_HEIGHT_M), "building_height_100m"
            counts[source] += 1
            flat = [c for p in dedup for c in p]
            rows.append([r1(height)] + flat)
            footprints.append(dedup)
    out = {
        "schema": SCHEMA,
        "receipt_ids": [cfg["buildings"], cfg["height_grid"]],
        "height_sources": counts,
        "floor_height_m": FLOOR_HEIGHT_M,
        "note": ("Height is the export's height_m, else num_floors x floor_height_m, else the "
                 "building_height_100m grid cell at the footprint centre. Holes are not drawn."),
        "count": len(rows),
        "buildings": rows,
    }
    return out, footprints


# --- roads -----------------------------------------------------------------

def build_roads(frame: Frame, cfg: dict) -> dict:
    index = {name: i for i, name in enumerate(ROAD_CLASSES)}
    rows = []
    for feature in load_features(cfg["roads"]):
        cls = feature["properties"].get("class") or "unknown"
        if cls not in index or feature["geometry"]["type"] != "LineString":
            continue
        pts = [frame.xy(lon, lat) for lon, lat in feature["geometry"]["coordinates"]]
        flat = [r1(c) for p in pts for c in p]
        if len(flat) >= 4:
            rows.append([index[cls]] + flat)
    waterways = []
    for feature in load_features(cfg["waterways"]):
        if feature["geometry"]["type"] != "LineString":
            continue
        pts = [frame.xy(lon, lat) for lon, lat in feature["geometry"]["coordinates"]]
        waterways.append([r1(c) for p in pts for c in p])
    return {
        "schema": SCHEMA,
        "receipt_ids": [cfg["roads"], cfg["waterways"]],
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


def build_trees(frame: Frame, cfg: dict, footprints: list, roads: dict) -> dict:
    cover_bands, cover_meta = read_bands(cfg["cover_grid"])
    heights = Raster(cover_meta, cover_bands["tree_height"])
    index = FootprintIndex(footprints)
    rows: list[list[float]] = []
    per_source = {"tree_cover": 0, "street": 0}

    # Trees from the 20 m tree cover share inside the boundary: up to two per cell, in proportion.
    for call_id in cfg["wildfire_grids"]:
        bands, meta = read_bands(call_id)
        share = bands["land_cover:tree cover"]
        w, step = meta["width"], meta["pixel_deg"]
        for k, s in enumerate(share):
            if math.isnan(s) or s <= 0:
                continue
            r, c = divmod(k, w)
            n = round(s * 2 + stable_unit(f"{call_id}:{k}", "n") - 0.5)
            for t in range(n):
                lon = meta["west"] + (c + stable_unit(f"{call_id}:{k}:{t}", "x")) * step
                lat = meta["north"] - (r + stable_unit(f"{call_id}:{k}:{t}", "y")) * step
                if not heights.covers(lon, lat):
                    continue
                x, y = frame.xy(lon, lat)
                if index.inside(x, y):
                    continue
                h = heights.at(lon, lat) or 6.0
                rows.append([round(x), round(y), r1(max(3.0, min(h, 25.0)))])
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
    return {
        "schema": SCHEMA,
        "receipt_ids": [*cfg["wildfire_grids"], cfg["cover_grid"], cfg["roads"]],
        "per_source": per_source,
        "note": ("tree_cover trees are placed in 20 m cells in proportion to the land_cover "
                 "tree cover share (at most two per cell, only where the boundary-clipped cover grid has "
                 "values), with the tree_height grid as height. street trees line "
                 "primary, secondary and tertiary roads every 14 m for the look of the scene; "
                 "they are not counted in any number."),
        "count": len(rows),
        "trees": rows,
    }


# --- grids -----------------------------------------------------------------

def build_grids(frame: Frame, cfg: dict) -> dict:
    flood, fmeta = read_bands(cfg["flood_grid"])
    level = register_number(cfg["coast_level_number"])
    coast_level = float(level["value"])
    river = [q_depth(v) for v in flood["flood_river"]]
    elevation = [q_elev(v) for v in flood["elevation"]]
    coast = []
    for share, elev in zip(flood["flood_coast"], flood["elevation"]):
        if math.isnan(share) or share <= 0 or math.isnan(elev):
            coast.append(0)
        else:
            coast.append(q_depth(max(coast_level - elev, DEPTH_STEP_M)))

    # Ground cover and wildfire from the two 20 m halves, north first.
    halves = [read_bands(call_id) for call_id in cfg["wildfire_grids"]]
    halves.sort(key=lambda h: -h[1]["north"])
    w = halves[0][1]["width"]
    cover, water, fire = [], [], []
    for bands, meta in halves:
        assert meta["width"] == w
        shares = [bands[f"land_cover:{name}"] for name in COVER_CLASSES]
        for k in range(meta["width"] * meta["height"]):
            vals = [0.0 if math.isnan(s[k]) else s[k] for s in shares]
            best = max(range(len(vals)), key=vals.__getitem__)
            cover.append(best + 1 if vals[best] > 0 else 0)
            water.append(q_share(vals[COVER_CLASSES.index("water")]))
            fire.append(q_share(bands["wildfire:in_zone"][k]))
    total_h = sum(m["height"] for _, m in halves)
    cover_meta = dict(halves[0][1], height=total_h)

    def grid(name, meta, values, unit, encoding, receipts, note):
        return {"key": name, "width": meta["width"], "height": meta["height"],
                "extent": grid_extent(frame, meta), "unit": unit, "encoding": encoding,
                "receipt_ids": receipts, "note": note, "data": b64(values)}

    wild = list(cfg["wildfire_grids"])
    return {
        "schema": SCHEMA,
        "rows": "north to south, columns west to east",
        "grids": [
            grid("cover", cover_meta, cover, "class", {"classes": ["none", *COVER_CLASSES]},
                 wild, "Dominant land_cover class of each 20 m cell."),
            grid("water", cover_meta, water, "share", {"scale": 1 / 255},
                 wild, "land_cover water share of each 20 m cell."),
            grid("flood_river", fmeta, river, "m", {"scale": DEPTH_STEP_M},
                 [cfg["flood_grid"]],
                 "Mean depth of the 1-in-500-year river flood (flood_river band), 50 m cells."),
            grid("flood_coast", fmeta, coast, "m", {"scale": DEPTH_STEP_M},
                 [cfg["flood_grid"], level["call_id"]],
                 (f"Water depth drawn in the coastal flood zone: coastal flood level "
                  f"{coast_level} m ({level['id']}) minus the cell's mean elevation, at least "
                  f"{DEPTH_STEP_M} m where the flood_coast zone share is above 0.")),
            grid("wildfire", cover_meta, fire, "share", {"scale": 1 / 255},
                 wild, "wildfire:in_zone share of each 20 m cell."),
            grid("elevation", fmeta, elevation, "m", {"scale": ELEV_STEP_M, "offset": ELEV_OFFSET_M},
                 [cfg["flood_grid"]],
                 (f"Mean elevation above sea level of each 50 m cell (elevation band of the flood "
                  f"export), in steps of {ELEV_STEP_M} m from {ELEV_OFFSET_M} m. Same cells as "
                  "flood_river and flood_coast, so a flood surface is elevation plus depth. "
                  "Cells outside the boundary read as the lowest step.")),
        ],
    }


def build(cfg: dict = VALENCIA) -> Path:
    out_dir = REPO_ROOT / "data/city" / cfg["project"]
    out_dir.mkdir(parents=True, exist_ok=True)
    boundary = json.loads((REPO_ROOT / "data/boundary.geojson").read_text(encoding="utf-8"))
    bbox = boundary["features"][0]["properties"]["bbox_toolkit"]
    frame = Frame(round((bbox[0] + bbox[2]) / 2, 5), round((bbox[1] + bbox[3]) / 2, 5))

    buildings, footprints = build_buildings(frame, cfg)
    roads = build_roads(frame, cfg)
    trees = build_trees(frame, cfg, footprints, roads)
    grids = build_grids(frame, cfg)
    x0, y0 = frame.xy(bbox[0], bbox[1])
    x1, y1 = frame.xy(bbox[2], bbox[3])
    parts = {"buildings": buildings, "roads": roads, "trees": trees, "grids": grids}
    meta = {
        "schema": SCHEMA,
        "project": cfg["project"],
        "boundary_ref": cfg["boundary_ref"],
        "frame": {"kind": "local_equirectangular", "axes": "x east, y north, metres",
                  "origin": frame.as_dict()},
        "extent": [r1(x0), r1(y0), r1(x1), r1(y1)],
        "parts": {
            name: {"count": part.get("count", len(part.get("grids", []))),
                   "receipt_ids": part.get("receipt_ids")
                   or sorted({r for g in part["grids"] for r in g["receipt_ids"]})}
            for name, part in parts.items()
        },
    }
    for name, part in {"meta": meta, **parts}.items():
        (out_dir / f"{name}.json").write_text(
            json.dumps(part, separators=(",", ":")) + "\n", encoding="utf-8")
    return out_dir


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project", default="valencia", choices=["valencia"])
    parser.parse_args()
    out = build(VALENCIA)
    for path in sorted(out.iterdir()):
        print(f"{path.relative_to(REPO_ROOT)}  {path.stat().st_size / 1e6:.2f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
