"""Shared helpers for the energy and green systems (standard library only).

Loads systems/config.json, the toolkit grids (all exports share one 100 m
cell layout over the Valencia boundary), the plan cells, the call log, and
offers small geometry helpers. Used by twin_api.systems.energy.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

from ..grid import read_grid

from ..paths import REPO_ROOT as ROOT
CONFIG = ROOT / "systems" / "config.json"
CALLLOG = ROOT / "data" / "calllog.jsonl"
INSET = 1e-6  # degrees, about 0.1 m, as in backend/twin_api/plan/build.py
WGS84_A = 6378137.0
WGS84_E2 = 0.00669437999014


def load_config(root: Path | None = None) -> dict:
    """Read systems/config.json; '--plan DIR' on the command line points the plan inputs to another folder.

    ``root``: read the file under another root, the fixture data source's root (TWIN_FIXTURE_ROOT,
    /app/repo in the container, where REPO_ROOT is /app and holds no data). The input paths then
    come back absolute under that root, so the loaders that join ``ROOT / path`` read from it too."""
    with open((Path(root) if root is not None else ROOT) / "systems" / "config.json", encoding="utf-8") as fh:
        cfg = json.load(fh)
    if root is not None:
        for key, val in cfg["inputs"].items():
            if isinstance(val, dict) and isinstance(val.get("path"), str):
                val["path"] = str(Path(root) / val["path"])
            elif isinstance(val, str):
                cfg["inputs"][key] = str(Path(root) / val)
    if "--plan" in sys.argv:
        d = Path(sys.argv[sys.argv.index("--plan") + 1]).resolve()
        cfg["inputs"]["plan_districts"] = str(d / "districts.geojson")
        cfg["inputs"]["plan_freed_land"] = str(d / "freed_land.geojson")
    return cfg


def num(v) -> float:
    return 0.0 if (v is None or (isinstance(v, float) and math.isnan(v))) else float(v)


def isnan(v) -> bool:
    return v is None or (isinstance(v, float) and math.isnan(v))


# ---------------------------------------------------------------- call log

def calllog_entries(path: Path | None = None):
    """Entries of the call log; ``path``: another call log (the fixture root's, see load_config)."""
    with open(path or CALLLOG, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                try:
                    yield json.loads(line)
                except ValueError:
                    continue


def call_response(call_id: str, calllog: Path | None = None) -> dict:
    for e in calllog_entries(calllog):
        if e.get("call_id") == call_id and e.get("status") == "finished":
            return e["response"]
    raise SystemExit(f"call {call_id} not found in {calllog or CALLLOG}")


def get_path(obj, path: str):
    """Follow a path like 'payload.sites[0].values.cooling_degree_days.max'."""
    cur = obj
    for part in path.split("."):
        if "[" in part:
            name, idx = part[:-1].split("[")
            cur = cur[name][int(idx)]
        else:
            cur = cur[part]
    return cur


def read_sites_receipts() -> dict:
    """Map site id -> list of (call_id, geometry, site response) from read_sites calls with inline sites."""
    out: dict = {}
    for e in calllog_entries():
        if e.get("tool") != "read_sites" or e.get("status") != "finished":
            continue
        args = e.get("args") or {}
        sites = args.get("sites") or []
        if not sites:
            continue
        geo = {s.get("id"): s.get("geometry") for s in sites}
        resp_sites = ((e.get("response") or {}).get("payload") or {}).get("sites") or []
        for rs in resp_sites:
            sid = rs.get("id")
            if sid in geo:
                out.setdefault(sid, []).append({
                    "call_id": e["call_id"], "geometry": geo[sid], "site": rs,
                    "layers": args.get("layers") or [], "ts": e.get("ts_utc"),
                })
    return out


def geom_key(geom) -> str:
    def rnd(x):
        if isinstance(x, list):
            return [rnd(y) for y in x]
        if isinstance(x, float):
            return round(x, 7)
        return x
    return json.dumps({"type": geom.get("type"), "coordinates": rnd(geom.get("coordinates"))}, sort_keys=True)


# ---------------------------------------------------------------- grids

class Grid:
    """All toolkit grids on the shared 100 m layout, bands addressed by name."""

    def __init__(self, cfg: dict):
        self.bands = {}
        self.meta = None
        for key in ("grid_people_hazards", "grid_land_energy", "grid_ghi_wind_speed"):
            path = ROOT / cfg["inputs"][key]["path"]
            names, bands, meta = read_grid(str(path))
            if self.meta is None:
                self.meta = meta
            else:
                for k in ("width", "height", "pixel_deg", "west", "north"):
                    assert abs(meta[k] - self.meta[k]) < 1e-12, f"grid layout differs: {path}"
            for n, b in zip(names, bands):
                self.bands.setdefault(n, b)
        m = self.meta
        self.w, self.h, self.px = m["width"], m["height"], m["pixel_deg"]
        self.west, self.north = m["west"], m["north"]
        self.n = self.w * self.h
        pop = self.bands["population"]
        self.valid = [not isnan(pop[i]) for i in range(self.n)]
        self.zones = cfg["zones"]
        self.green_classes = cfg["green_classes"]

    def v(self, band: str, i: int) -> float:
        return num(self.bands[band][i])

    def rc(self, i: int):
        return divmod(i, self.w)

    def idx(self, r: int, c: int) -> int:
        return r * self.w + c

    def cell_of(self, lon: float, lat: float):
        c = int(math.floor((lon - self.west) / self.px))
        r = int(math.floor((self.north - lat) / self.px))
        if 0 <= r < self.h and 0 <= c < self.w:
            return self.idx(r, c)
        return None

    def bounds(self, i: int):
        r, c = self.rc(i)
        w = self.west + c * self.px
        n = self.north - r * self.px
        return w, n - self.px, w + self.px, n  # west, south, east, north

    def center(self, i: int):
        w, s, e, n = self.bounds(i)
        return (w + e) / 2, (s + n) / 2

    def cell_area(self, i: int) -> float:
        _, s, _, n = self.bounds(i)
        lat = math.radians((s + n) / 2)
        sin2 = math.sin(lat) ** 2
        nrad = WGS84_A / math.sqrt(1 - WGS84_E2 * sin2)
        mrad = WGS84_A * (1 - WGS84_E2) / (1 - WGS84_E2 * sin2) ** 1.5
        d = math.radians(self.px)
        return (d * nrad * math.cos(lat)) * (d * mrad)

    def zone_shares(self, i: int) -> dict:
        return {z: self.v(z, i) for z in self.zones if z in self.bands}

    def safe(self, i: int) -> bool:
        return self.valid[i] and all(val == 0 for val in self.zone_shares(i).values())

    def green_share(self, i: int) -> float:
        return sum(self.v("land_cover:" + k, i) for k in self.green_classes if "land_cover:" + k in self.bands)

    def neighbours(self, i: int, radius: int = 1):
        r0, c0 = self.rc(i)
        for dr in range(-radius, radius + 1):
            for dc in range(-radius, radius + 1):
                if dr == 0 and dc == 0:
                    continue
                r, c = r0 + dr, c0 + dc
                if 0 <= r < self.h and 0 <= c < self.w:
                    yield self.idx(r, c)
                else:
                    yield None

    def edge(self, i: int) -> bool:
        return any(j is None or not self.valid[j] for j in self.neighbours(i))


def point_in_ring(x: float, y: float, ring) -> bool:
    inside = False
    n = len(ring)
    j = n - 1
    for k in range(n):
        xi, yi = ring[k][0], ring[k][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > y) != (yj > y):
            xint = (xj - xi) * (y - yi) / (yj - yi) + xi
            if x < xint:
                inside = not inside
        j = k
    return inside


def point_in_multipolygon(x: float, y: float, mp) -> bool:
    for poly in mp:
        if point_in_ring(x, y, poly[0]) and not any(point_in_ring(x, y, hole) for hole in poly[1:]):
            return True
    return False


def inside_fractions(grid: Grid, cfg: dict, sub: int = 4, calllog: Path | None = None) -> list:
    """Share of each valid cell inside the city: 1 for interior cells; for edge
    cells, the share of sub x sub sample points inside the find_place preview
    boundary (a simplified geometry, so edge values are estimates). ``calllog``:
    the call log that holds the find_place answer (default: the repo's)."""
    resp = call_response(cfg["inputs"]["boundary"]["call_id"], calllog)
    cand = [c for c in resp["payload"]["candidates"] if c.get("ref") == cfg["inputs"]["boundary"]["ref"]][0]
    geom = cand["preview"]
    mp = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
    frac = [0.0] * grid.n
    for i in range(grid.n):
        if not grid.valid[i]:
            continue
        if not grid.edge(i):
            frac[i] = 1.0
            continue
        w, s, e, n = grid.bounds(i)
        hits = 0
        for a in range(sub):
            for b in range(sub):
                x = w + (a + 0.5) * (e - w) / sub
                y = s + (b + 0.5) * (n - s) / sub
                hits += point_in_multipolygon(x, y, mp)
        frac[i] = max(hits / (sub * sub), 1.0 / (sub * sub))  # a valid cell touches the city
    return frac


# ---------------------------------------------------------------- plan

def plan_cells(grid: Grid, path: Path) -> dict:
    """Map feature id -> set of cell indices, from MultiPolygons of inset cell rectangles."""
    with open(path, encoding="utf-8") as fh:
        gj = json.load(fh)
    out = {}
    for f in gj["features"]:
        geom = f["geometry"]
        polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
        cells = set()
        for poly in polys:
            ring = poly[0]
            xs = [p[0] for p in ring]
            ys = [p[1] for p in ring]
            # A polygon may cover several cells (merged rectangles): mark every cell centre inside it.
            c0 = int(math.floor((min(xs) - grid.west) / grid.px + 1e-6))
            c1 = int(math.floor((max(xs) - grid.west) / grid.px - 1e-6))
            r0 = int(math.floor((grid.north - max(ys)) / grid.px + 1e-6))
            r1 = int(math.floor((grid.north - min(ys)) / grid.px - 1e-6))
            for r in range(r0, r1 + 1):
                for c in range(c0, c1 + 1):
                    if 0 <= r < grid.h and 0 <= c < grid.w:
                        cx, cy = grid.center(grid.idx(r, c))
                        if point_in_ring(cx, cy, ring):
                            cells.add(grid.idx(r, c))
        out[f["properties"].get("id") or f.get("id")] = cells
    return out


def cells_to_multipolygon(grid: Grid, cells) -> dict:
    """MultiPolygon of horizontal runs of cells, each inset by INSET degrees."""
    rows: dict = {}
    for i in cells:
        r, c = grid.rc(i)
        rows.setdefault(r, []).append(c)
    polys = []
    for r in sorted(rows):
        cols = sorted(rows[r])
        start = prev = cols[0]
        for c in cols[1:] + [None]:
            if c is not None and c == prev + 1:
                prev = c
                continue
            w = grid.west + start * grid.px + INSET
            e = grid.west + (prev + 1) * grid.px - INSET
            n = grid.north - r * grid.px - INSET
            s = grid.north - (r + 1) * grid.px + INSET
            polys.append([[[round(w, 7), round(s, 7)], [round(e, 7), round(s, 7)], [round(e, 7), round(n, 7)],
                           [round(w, 7), round(n, 7)], [round(w, 7), round(s, 7)]]])
            if c is not None:
                start = prev = c
    return {"type": "MultiPolygon", "coordinates": polys}


# ---------------------------------------------------------------- geometry

def ring_area_m2(ring) -> float:
    """Area of a lon/lat ring on a local equirectangular projection (WGS84 radii)."""
    if len(ring) < 4:
        return 0.0
    lat0 = math.radians(sum(p[1] for p in ring) / len(ring))
    sin2 = math.sin(lat0) ** 2
    nrad = WGS84_A / math.sqrt(1 - WGS84_E2 * sin2)
    mrad = WGS84_A * (1 - WGS84_E2) / (1 - WGS84_E2 * sin2) ** 1.5
    kx = math.radians(1) * nrad * math.cos(lat0)
    ky = math.radians(1) * mrad
    s = 0.0
    for k in range(len(ring) - 1):
        x1, y1 = ring[k][0] * kx, ring[k][1] * ky
        x2, y2 = ring[k + 1][0] * kx, ring[k + 1][1] * ky
        s += x1 * y2 - x2 * y1
    return abs(s) / 2


def polygon_area_m2(geom) -> float:
    polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
    total = 0.0
    for poly in polys:
        if not poly:
            continue
        total += ring_area_m2(poly[0]) - sum(ring_area_m2(h) for h in poly[1:])
    return total


def geom_centroid(geom):
    polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
    xs, ys = [], []
    for poly in polys:
        for p in poly[0][:-1]:
            xs.append(p[0])
            ys.append(p[1])
    return sum(xs) / len(xs), sum(ys) / len(ys)


def distance_m(lon1, lat1, lon2, lat2) -> float:
    r = 6371008.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def percentile(values, q: float) -> float:
    vals = sorted(values)
    if not vals:
        return float("nan")
    k = (len(vals) - 1) * q / 100
    f = math.floor(k)
    c = min(f + 1, len(vals) - 1)
    return vals[f] + (vals[c] - vals[f]) * (k - f)


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, indent=1, ensure_ascii=False)
        fh.write("\n")
