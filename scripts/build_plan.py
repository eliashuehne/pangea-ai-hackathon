#!/usr/bin/env python3
"""Housing plan v1 for Valencia: every resident housed outside the counted zones.

Inputs (all in data/raw, every file from the call log data/calllog.jsonl):
- 100 m grid with population, built surface and the counted zone bands
  (export_grid 6b9539797ece4388) and the 100 m land-cover grid
  (export_grid 28b471bd4bc88dc6); both share one cell layout.
- 50 m grid with flood_river:in_zone and flood_coast zone shares
  (export_grid b208de52e1b9ee72); its no-data mask is the city boundary.
- 20 m grids with wildfire:in_zone and land cover, north and south tile
  (export_grid f918acca8b8e9845, 3196f065595ece15).
- OSM buildings (export_features 1c93ea29099c3ea4) for the footprint split.

Rules (v1; the v0 rules are kept where not named here):
- Counted zones: flood_river, flood_coast, liquefaction, landslide, wildfire.
  Heat and quake shaking are not counted.
- Work lattice: every 100 m cell is cut into 10 x 10 sub-cells (about
  7.7 m x 9.9 m). The 50 m and 20 m grids nest exactly in this lattice.
- A sub-cell is blocked when it lies in a zone cell of the finest grid for
  that hazard, or within one cell of it (8 neighbours): 50 m for river and
  coast, 20 m for wildfire, 100 m for liquefaction and landslide (only
  100 m exists there; no Valencia cell is in either zone today). A 100 m
  zone cell without any fine zone cell inside is blocked whole (none today).
- A sub-cell is inside the city when its 50 m cell and all 8 neighbours carry
  data in the 50 m grid (that grid is masked to the city boundary). This
  replaces v0's rule that moved everybody out of a city-edge cell.
- A housing cell keeps its unblocked inside sub-cells. Residents of a cell
  that is cut stay in proportion to the OSM building footprint on the kept
  sub-cells (footprint sampled on a 2 x 2 point lattice per sub-cell). A cell
  with no mapped building keeps the share of kept sub-cells instead.
- Residents of blocked parts move to receiving cells: fully kept cells, or
  cut cells keeping at least half of their sub-cells, that are already
  built (GHSL built surface above 0; WorldCover built-up share at least 0.5
  and green share below 0.5, over the kept part at 20 m for cut cells and at
  100 m for whole cells). No receiving cell is green land.
- Density cap (unchanged from v0): P90 of residents per hectare over today's
  populated interior 100 m cells. A receiving cell is filled up to the cap
  on its kept area; cells already above the cap keep their residents and
  take nobody new.
- Allocation: greedy shortest move. Sources are served hardest first: the
  source whose nearest receiving cell is farthest away chooses first (v0
  served the largest source first, which left remote villages with
  receivers 20 km away). Both orders are computed; the meta lists both.
- Districts: housing cells grouped in blocks of 10 x 10 cells; geometry is a
  MultiPolygon of sub-cell rectangles inset by 0.1 m. Declared residents are
  rounded with the largest-remainder method to the check_city population.
- built_m2 is today's GHSL built surface of the kept part (footprint share).
- A self-check reads every district rectangle back against every grid and
  fails the build if one touches a counted zone or its one-cell margin.

Usage: python3 -I scripts/build_plan.py [--sample N]
       python3 -I scripts/build_plan.py --margin-flood-subcells N [--write]
       (variant margin for river and coast in 10 m sub-cells; recorded in
       plan/margin_variants.json, plan files written only with --write)
Outputs: plan/districts.geojson, plan/freed_land.geojson, plan/moves.json,
plan/plan_meta.json, data/numbers.d/housing.json.
"""
from __future__ import annotations

import json
import math
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fine_grid import read_bands  # noqa: E402
from grid_stats import COMPARED, num, read_grid  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PLAN = ROOT / "plan"
RAW = ROOT / "data/raw"
GRID_A = RAW / "6b9539797ece4388_export-grid-population-built-surface-flo.tif"
GRID_B = RAW / "28b471bd4bc88dc6_export-grid-land-cover-elevation-slope-s.tif"
GRID_50 = RAW / "b208de52e1b9ee72_export-grid-flood-coast-flood-river-elev.tif"
GRID_20N = RAW / "f918acca8b8e9845_export-grid-land-cover-wildfire.tif"
GRID_20S = RAW / "3196f065595ece15_export-grid-land-cover-wildfire.tif"
BUILDINGS = RAW / "1c93ea29099c3ea4_export-features-buildings.geojson"
EXPOSURE = ROOT / "data/derived/valencia_exposure_100m.json"
SOURCES = {
    "grid_people_hazards": "6b9539797ece4388",
    "grid_land_cover": "28b471bd4bc88dc6",
    "grid_flood_50m": "b208de52e1b9ee72",
    "grid_wildfire_20m_north": "f918acca8b8e9845",
    "grid_wildfire_20m_south": "3196f065595ece15",
    "buildings": "1c93ea29099c3ea4",
    "check_city": "9924905561477caa",
    "boundary_find_place": "6d3ee25abd3381f0",
    "boundary_ref": "e39384d8b7900f24",
}
CALL_IDS = [SOURCES[k] for k in ("grid_people_hazards", "grid_land_cover", "grid_flood_50m",
                                  "grid_wildfire_20m_north", "grid_wildfire_20m_south",
                                  "buildings", "check_city")]
POPULATION_2025 = 860025  # check_city 9924905561477caa reports 860,025.26
CAP_PERCENTILE = 90
BLOCK = 10
SUB = 10        # sub-cells per 100 m cell edge
NATIVE = {"flood_river:in_zone": 3, "flood_coast": 3}  # zone pixel edge in sub-cells (30 m)
MARGIN_SUB = {"flood_river:in_zone": 2, "flood_coast": 2,  # 20 m: two cells of read_sites' 10 m raster
              "wildfire:in_zone": 2,                       # 20 m: one cell of the 20 m wildfire grid
              "liquefaction:in_zone": 10, "landslide:in_zone": 10}  # one 100 m cell (no zone today)
MIN_KEPT_TO_RECEIVE = 50  # a cut cell receives only if it keeps >= 50 of 100 sub-cells
INSET = 1e-6    # degrees, about 0.1 m
GREEN = ("tree cover", "shrubland", "grassland", "cropland", "wetland", "mangroves",
         "moss and lichen")
USE = {
    "flood_river:in_zone": "floodable river park",
    "flood_coast": "tidal shoreline and dune park",
    "wildfire:in_zone": "irrigated fire break with orchards",
    "liquefaction:in_zone": "park on soft ground",
    "landslide:in_zone": "slope forest",
}
BIT = {"flood_river:in_zone": 1, "flood_coast": 2, "wildfire:in_zone": 4,
       "liquefaction:in_zone": 8, "landslide:in_zone": 16}


def largest_remainder(values: dict, total: int) -> dict:
    floors = {k: math.floor(v) for k, v in values.items()}
    rest = total - sum(floors.values())
    order = sorted(values, key=lambda k: values[k] - floors[k], reverse=True)
    for k in order[:rest]:
        floors[k] += 1
    return floors


def rectangles(cells, width: int):
    """Row runs merged vertically into rectangles: (x0, y0, x1, y1), inclusive."""
    rows = defaultdict(list)
    for i in cells:
        y, x = divmod(i, width)
        rows[y].append(x)
    runs = []
    for y in sorted(rows):
        xs = sorted(rows[y])
        start = prev = xs[0]
        for x in xs[1:] + [None]:
            if x is not None and x == prev + 1:
                prev = x
                continue
            runs.append((y, start, prev))
            if x is not None:
                start = prev = x
    open_rects, done = {}, []
    for y, x0, x1 in runs:
        key = (x0, x1)
        if key in open_rects and open_rects[key][3] == y - 1:
            r = open_rects[key]
            open_rects[key] = (r[0], r[1], r[2], y)
        else:
            if key in open_rects:
                done.append(open_rects[key])
            open_rects[key] = (x0, y, x1, y)
    done.extend(open_rects.values())
    return sorted(done, key=lambda r: (r[1], r[0]))


def wquant(pairs, q):
    """Resident-weighted quantile of (value, weight) pairs."""
    pairs = sorted(pairs)
    total = sum(w for _, w in pairs)
    acc = 0.0
    for v, w in pairs:
        acc += w
        if acc >= q * total - 1e-9:
            return v
    return pairs[-1][0] if pairs else 0.0


class Lattice:
    """10 x 10 sub-cells per 100 m cell; other grids nest by integer offsets."""

    def __init__(self, meta100):
        self.W, self.H = meta100["width"], meta100["height"]
        self.px, self.west, self.north = meta100["pixel_deg"], meta100["west"], meta100["north"]
        self.ps = self.px / SUB
        self.SX, self.SY = self.W * SUB, self.H * SUB

    def nest(self, meta):
        k = meta["pixel_deg"] / self.ps
        oy = (self.north - meta["north"]) / self.ps
        ox = (meta["west"] - self.west) / self.ps
        for v in (k, oy, ox):
            assert abs(v - round(v)) < 1e-3, f"grid does not nest in the lattice: {meta}"
        return round(k), round(oy), round(ox)


def raster_rects(band, meta, nest, only=None):
    """Sub-cell rectangles (Y0, X0, Y1, X1) of raster cells with a share above 0,
    merged along rows. `only(i)` can veto single cells."""
    k, oy, ox = nest
    w = meta["width"]
    rects, run = [], None
    for i, v in enumerate(band):
        hit = v == v and v > 0 and (only is None or only(i))
        r, c = divmod(i, w)
        if run and (not hit or c == 0 or r != run[0]):
            rects.append((oy + k * run[0], ox + k * run[1], oy + k * run[0] + k - 1,
                          ox + k * run[2] + k - 1))
            run = None
        if hit:
            run = (r, c, c) if run is None else (run[0], run[1], c)
    if run:
        rects.append((oy + k * run[0], ox + k * run[1], oy + k * run[0] + k - 1,
                      ox + k * run[2] + k - 1))
    return rects


def possible_pixels(n, gy0, gx0, rasters):
    """Native n x n sub-cell pixels (aligned to the global 10 m lattice) that may hold zone.

    A zone share is a count of zone sub-cells, and the zone is uniform inside one
    native pixel, so a zone pixel puts a share above 0 into every raster cell it
    overlaps. A pixel that overlaps any cell with share exactly 0 holds no zone.
    rasters: [(band, meta, nest)], the finest first. Returns sub-cell rectangles."""
    band, meta, (k, oy, ox) = rasters[0]
    w = meta["width"]
    cand = set()
    for i, v in enumerate(band):
        if v == v and v > 0:
            r, c = divmod(i, w)
            y0, x0 = oy + k * r, ox + k * c
            for gy in range((y0 + gy0) // n, (y0 + k - 1 + gy0) // n + 1):
                for gx in range((x0 + gx0) // n, (x0 + k - 1 + gx0) // n + 1):
                    cand.add((gy, gx))
    out = []
    for gy, gx in sorted(cand):
        y0, x0 = gy * n - gy0, gx * n - gx0
        y1, x1 = y0 + n - 1, x0 + n - 1
        ok = True
        for band_r, meta_r, (kr, oyr, oxr) in rasters:
            wr, hr = meta_r["width"], meta_r["height"]
            for r in range((y0 - oyr) // kr, (y1 - oyr) // kr + 1):
                for c in range((x0 - oxr) // kr, (x1 - oxr) // kr + 1):
                    if 0 <= r < hr and 0 <= c < wr:
                        v = band_r[r * wr + c]
                        if v == v and v <= 0:
                            ok = False
        if ok:
            out.append((y0, x0, y1, x1))
    return out


def paint(lat, arr: bytearray, rects, grow: int):
    SX, SY = lat.SX, lat.SY
    for y0, x0, y1, x1 in rects:
        xa, xb = max(0, x0 - grow), min(SX - 1, x1 + grow)
        if xa > xb:
            continue
        seg = b"\x01" * (xb - xa + 1)
        for yy in range(max(0, y0 - grow), min(SY - 1, y1 + grow) + 1):
            arr[yy * SX + xa: yy * SX + xb + 1] = seg


def count_in(lat, arr, y0, x0, y1, x1):
    SX = lat.SX
    y0, x0, y1, x1 = max(0, y0), max(0, x0), min(lat.SY - 1, y1), min(SX - 1, x1)
    if y0 > y1 or x0 > x1:
        return 0
    return sum(arr[yy * SX + x0: yy * SX + x1 + 1].count(1) for yy in range(y0, y1 + 1))


def lattice_evidence(lat, f50, m50, n50, ba, A, ma, f20s, m20s, gy0):
    """Evidence for the 10 m lattice, recomputed on every build.

    (1) zone shares are whole counts of 10 m sub-cells; (2) in horizontal flood strips
    (a partial 50 m cell with share 0 above and 1 below) the zone edge falls on a
    global sub-cell row divisible by 3 (30 m) and, for the river, mostly by 9 (90 m)."""
    out = {}
    for name, band, per in (("flood_river:in_zone@50m", f50["flood_river:in_zone"], 25),
                            ("flood_coast@50m", f50["flood_coast"], 25),
                            ("flood_river:in_zone@100m", ba[A["flood_river:in_zone"]], 100),
                            ("flood_coast@100m", ba[A["flood_coast"]], 100),
                            ("wildfire:in_zone@100m", ba[A["wildfire:in_zone"]], 100),
                            ("wildfire:in_zone@20m_south", f20s["wildfire:in_zone"], 4)):
        vals = [v for v in band if v == v and v > 0]
        whole = sum(1 for v in vals if abs(v * per - round(v * per)) < 1e-3)
        out[f"whole_counts_{name}"] = [whole, len(vals)]
    k, oy, ox = n50
    w, h = m50["width"], m50["height"]
    for hz in ("flood_river:in_zone", "flood_coast"):
        arr = f50[hz]
        mod3 = mod9 = cases = 0
        for r in range(1, h - 1):
            for c in range(w):
                v, up, dn = arr[r * w + c], arr[(r - 1) * w + c], arr[(r + 1) * w + c]
                if v == v and 0 < v < 1 and up == 0 and dn == 1 and abs(v * k - round(v * k)) < 1e-3:
                    first = oy + k * r + k - round(v * k)   # first zone sub-cell row
                    g = first + gy0
                    cases += 1
                    mod3 += g % 3 == 0
                    mod9 += g % 9 == 0
        out[f"edge_rows_{hz}"] = {"cases": cases, "on_30m_rows": mod3, "on_90m_rows": mod9}
    return out


def calibrate(lat, zmask, band50, meta50, nest50):
    """Re-count a logged read_sites receipt on the 10 m lattice.

    save_shapes cbfeb3748c7412d0 stored a test rectangle; read_sites 80c57338d4b30dcc
    returned its area and flood_river zone_share. If read_sites counts zone sub-cells
    over the sub-cells whose centres fall inside the polygon, then (a) the number of
    such sub-cells times the share is a whole number of zone sub-cells and (b) that
    number lies inside the interval the 50 m zone counts allow for the polygon."""
    log = {}
    for line in (ROOT / "data/calllog.jsonl").read_text().splitlines():
        r = json.loads(line)
        if r.get("call_id") in ("cbfeb3748c7412d0", "80c57338d4b30dcc"):
            log[r["call_id"]] = r
    if len(log) < 2:
        return {"available": False}
    feat = log["cbfeb3748c7412d0"]["args"]["features"][0]
    site = [x for x in log["80c57338d4b30dcc"]["response"]["payload"]["sites"]
            if x["id"] == feat["id"]][0]
    ring = feat["geometry"]["coordinates"][0]
    lons, lats = [p[0] for p in ring], [p[1] for p in ring]
    ps = lat.ps
    xs = [x for x in range(math.floor((min(lons) - lat.west) / ps) - 1,
                           math.ceil((max(lons) - lat.west) / ps) + 1)
          if min(lons) <= lat.west + (x + 0.5) * ps <= max(lons)]
    ys = [y for y in range(math.floor((lat.north - max(lats)) / ps) - 1,
                           math.ceil((lat.north - min(lats)) / ps) + 1)
          if min(lats) <= lat.north - (y + 0.5) * ps <= max(lats)]
    X0, X1, Y0, Y1 = xs[0], xs[-1], ys[0], ys[-1]
    total = len(xs) * len(ys)
    k, oy, ox = nest50
    w = meta50["width"]
    lo = hi = 0
    for r in range((Y0 - oy) // k, (Y1 - oy) // k + 1):
        for c in range((X0 - ox) // k, (X1 - ox) // k + 1):
            ya, xa = oy + k * r, ox + k * c
            o = (min(ya + k - 1, Y1) - max(ya, Y0) + 1) * (min(xa + k - 1, X1) - max(xa, X0) + 1)
            z = round(num(band50[r * w + c]) * k * k)
            lo += max(0, z - (k * k - o))
            hi += min(z, o)
    reported = site["exposure"]["flood_river"]["zone_share"]
    zone_rs = reported * total
    mask = sum(zmask["flood_river:in_zone"][y * lat.SX + x] for y in ys for x in xs)
    return {"available": True, "save_shapes": "cbfeb3748c7412d0", "read_sites": "80c57338d4b30dcc",
            "site": feat["id"], "subcells_in_polygon": total,
            "read_sites_zone_share": reported, "read_sites_zone_subcells": round(zone_rs, 6),
            "zone_subcells_allowed_by_50m_counts": [lo, hi],
            "zone_subcells_in_superset_mask": mask,
            "match": abs(zone_rs - round(zone_rs)) < 1e-6 and lo <= round(zone_rs) <= hi <= mask}


def footprint_samples(lat: Lattice, path: Path) -> bytearray:
    """OSM building footprint on a 2 x 2 point lattice per sub-cell (0..4 hits)."""
    foot = bytearray(lat.SX * lat.SY)
    feats = json.loads(path.read_text())["features"]
    for f in feats:
        g = f["geometry"]
        polys = [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]
        for poly in polys:
            rings = [[((lon - lat.west) / lat.ps, (lat.north - la) / lat.ps) for lon, la in ring]
                     for ring in poly]
            ys = [p[1] for ring in rings for p in ring]
            j0 = max(0, math.ceil(2 * min(ys) - 0.5))
            j1 = min(2 * lat.SY - 1, math.floor(2 * max(ys) - 0.5))
            edges = [(ring[n], ring[n + 1]) for ring in rings for n in range(len(ring) - 1)]
            for j in range(j0, j1 + 1):
                yc = (j + 0.5) / 2
                xs = []
                for (x1, y1), (x2, y2) in edges:
                    if (y1 <= yc < y2) or (y2 <= yc < y1):
                        xs.append(x1 + (yc - y1) * (x2 - x1) / (y2 - y1))
                xs.sort()
                row = (j // 2) * lat.SX
                for a, b in zip(xs[0::2], xs[1::2]):
                    i0 = max(0, math.ceil(2 * a - 0.5))
                    i1 = min(2 * lat.SX, math.ceil(2 * b - 0.5))
                    for i in range(i0, i1):
                        idx = row + i // 2
                        if foot[idx] < 255:
                            foot[idx] += 1
    return foot


def allocate(sources, need, receive, room0, cell_xy, kx, ky, order):
    """Greedy nearest fill. Returns moved_in, flows (cell pairs), per-flow distances."""
    room = dict(room0)
    rxy = {r: cell_xy(r) for r in receive}

    def d2(s, r):
        sy, sx = cell_xy(s)
        ry, rx = rxy[r]
        return ((rx - sx) * kx) ** 2 + ((ry - sy) * ky) ** 2

    if order == "largest_first":
        seq = sorted(sources, key=lambda s: need[s], reverse=True)
    elif order == "hardest_first":
        nearest = {s: min(d2(s, r) for r in receive if room[r] > 0) for s in sources}
        seq = sorted(sources, key=lambda s: (nearest[s], need[s]), reverse=True)
    else:
        raise ValueError(order)
    moved_in = defaultdict(float)
    flows = []  # (source cell, receiving cell, residents, metres)
    for s in seq:
        left = need[s]
        cand = sorted((d2(s, r), r) for r in receive if room[r] > 0)
        for dd, r in cand:
            if left <= 1e-9:
                break
            take = min(left, room[r])
            room[r] -= take
            left -= take
            moved_in[r] += take
            flows.append((s, r, take, math.sqrt(dd)))
        if left > 1e-6:
            raise SystemExit(f"capacity exhausted with {left:.0f} residents left ({order})")
    return moved_in, flows


def move_stats(flows):
    pairs = [(d, w) for _, _, w, d in flows if w > 0]
    total = sum(w for _, w in pairs)
    if not total:
        return {"residents_moved": 0}
    return {
        "residents_moved": round(total),
        "move_distance_mean_m": round(sum(d * w for d, w in pairs) / total),
        "move_distance_median_m": round(wquant(pairs, 0.5)),
        "move_distance_p95_m": round(wquant(pairs, 0.95)),
        "move_distance_max_m": round(max(d for d, _ in pairs)),
        "residents_moved_over_5km": round(sum(w for d, w in pairs if d > 5000)),
    }


VARIANTS = PLAN / "margin_variants.json"
NUMBERS = ROOT / "data/numbers.d/housing.json"
DATA_VERSION = "2026-12-02b"


def write_numbers(meta: dict) -> None:
    """Register fragment data/numbers.d/housing.json in the team's ID schema.

    Every value is read back from plan/plan_meta.json (or plan/margin_variants.json)
    by its `path`, so the register can re-check it."""
    raw = {k: f"data/raw/{v}" for k, v in (
        ("grid_people_hazards", GRID_A.name), ("grid_land_cover", GRID_B.name),
        ("grid_flood_50m", GRID_50.name), ("grid_wildfire_20m_north", GRID_20N.name),
        ("grid_wildfire_20m_south", GRID_20S.name), ("buildings", BUILDINGS.name))}
    all_ids = CALL_IDS
    people = [SOURCES["grid_people_hazards"], SOURCES["check_city"]]
    v0_ids = [SOURCES["grid_people_hazards"], SOURCES["grid_land_cover"], SOURCES["check_city"]]
    step = ("100 m cells are cut into 10 x 10 sub-cells; sub-cells within the margin of a zone mask "
            "(50 m river and coast grid, 20 m wildfire grid) or outside the 50 m boundary mask are "
            "cleared; residents of a cut cell stay in proportion to the OSM building footprint on "
            "the kept part; the others move to the nearest safe built cell with room under the "
            "density cap, farthest sources first.")

    def get(obj, path):
        for k in path.split("."):
            obj = obj[k]
        return obj

    out = []

    def add(id_, path, unit, text, formula, call_ids=all_ids, note=None, scale=None, rnd=0,
            output="plan/plan_meta.json", obj=meta, command="python3 -I scripts/build_plan.py"):
        value = get(obj, path)
        if scale:
            value = value * scale
        value = round(value, rnd) if rnd else round(value)
        src = {"kind": "script", "script": "scripts/build_plan.py", "command": command,
               "inputs": sorted(raw.values()), "call_ids": call_ids, "step": step,
               "output": output, "path": path, "round": rnd}
        if scale:
            src["scale"] = scale
        out.append({"id": id_, "value": value, "unit": unit, "text": text, "source": src,
                    "data_version": DATA_VERSION, "call_ids": call_ids, "formula": formula,
                    "note": note, "used_in": ["readme", "twin"]})

    add("valencia.plan.population.residents", "population_declared", "residents",
        "Residents over all housing districts of plan v1, equal to check_city's 860,025.",
        "sum of districts.geojson residents; block totals rounded by largest remainder", people)
    add("valencia.plan.districts.count", "districts", "districts",
        "Housing districts (blocks of 10 x 10 cells of 100 m) in plan v1.", "count")
    add("valencia.plan.housing.area_km2", "district_area_m2", "km2",
        "Area of all housing districts of plan v1, counted in 10 m sub-cells.",
        "sum of kept sub-cell areas", scale=1e-6, rnd=2)
    add("valencia.plan.housing.built_m2", "district_built_m2", "m2",
        "GHSL built surface today on the kept part of all housing districts.",
        "sum over housing cells of built surface x share kept")
    add("valencia.plan.moves.residents", "residents_moved", "residents",
        "Residents who move in plan v1.",
        "sum over 100 m cells of population x (1 - share kept)")
    add("valencia.plan.moves_from_zone_cells.residents", "residents_moved_from_zone_cells_100m",
        "residents", "Residents who move from 100 m cells with a counted zone share above 0.",
        "sum over those cells of population x (1 - share kept)")
    add("valencia.plan.moves_from_safe_cells.residents", "residents_moved_from_safe_cells_100m",
        "residents", "Residents who move from 100 m cells without a zone share, because of the "
        "margin or the city edge.", "sum over those cells of population x (1 - share kept)")
    add("valencia.plan.cut_cells.residents_staying", "residents_staying_in_cut_cells", "residents",
        "Residents who keep their homes on the safe part of a cut 100 m cell.",
        "sum over cut cells of population x share kept",
        note="share kept = OSM footprint on kept sub-cells / footprint on the cell, at most today's "
             "cell density or the cap on the kept area")
    add("valencia.plan.cut_cells.count", "cells_cut", "cells",
        "Populated 100 m cells cut at a zone edge or at the city edge.", "count")
    for key, unit, what in (("move_distance_mean_m", "m", "Mean move, weighted by residents"),
                            ("move_distance_median_m", "m", "Median move, weighted by residents"),
                            ("move_distance_p95_m", "m", "95th percentile of moves, weighted by residents"),
                            ("move_distance_max_m", "m", "Longest move"),
                            ("residents_moved_over_5km", "residents", "Residents moving more than 5 km")):
        short = {"move_distance_mean_m": "mean_distance_m", "move_distance_median_m": "median_distance_m",
                 "move_distance_p95_m": "p95_distance_m", "move_distance_max_m": "max_distance_m",
                 "residents_moved_over_5km": "over_5km_residents"}[key]
        f = "straight line between 100 m cell centres, equirectangular at the grid's mid latitude"
        add(f"valencia.plan.moves.{short}", key, unit, f"{what} in plan v1.", f)
        add(f"valencia.plan.moves_v0.{short}", f"v0_baseline.{key}", unit,
            f"{what} in plan v0 (whole 100 m cells, edge cells move), recomputed by the same build.",
            f, v0_ids)
    add("valencia.plan.moves_v0.residents", "v0_baseline.residents_moved", "residents",
        "Residents who move in plan v0, recomputed by the same build.",
        "v0 rules: everyone in a 100 m cell with a zone share or on the city edge moves", v0_ids)
    add("valencia.plan.density.cap_per_ha", "density_cap_per_ha", "residents/ha",
        "Density cap for move-ins: the 90th percentile of residents per hectare over Valencia's "
        "populated interior 100 m cells today.", meta["density_cap_rule"],
        [SOURCES["grid_people_hazards"]], rnd=1)
    add("valencia.plan.density.max_receiving_cell_per_ha", "self_check.max_receiving_cell_density_per_ha",
        "residents/ha", "Densest receiving cell after the moves, on its kept area.",
        "max over receiving cells of residents / kept area", rnd=1)
    add("valencia.plan.density.max_district_per_ha", "max_district_density_per_ha", "residents/ha",
        "Densest housing district of plan v1.", "max over districts of residents / kept area",
        note="above the cap because cells denser than the cap today keep their residents", rnd=1)
    add("valencia.plan.density.max_cell_today_per_ha", "max_cell_density_today_per_ha",
        "residents/ha", "Densest populated 100 m cell in Valencia today.",
        "max of population / cell area", [SOURCES["grid_people_hazards"]], rnd=1)
    add("valencia.plan.cells_above_cap_today.count", "cells_above_cap_today", "cells",
        "100 m cells denser than the cap today; they keep their residents and take nobody new.",
        "count", [SOURCES["grid_people_hazards"]])
    add("valencia.plan.cells_above_cap_today.residents", "residents_in_cells_above_cap_today",
        "residents", "Residents today in 100 m cells denser than the cap.", "sum",
        [SOURCES["grid_people_hazards"]])
    add("valencia.plan.receiving_cells.count", "receiving_cells_used", "cells",
        "Receiving cells that take residents in plan v1.", "count")
    add("valencia.plan.eligible_cells.count", "receiving_cells_eligible", "cells",
        "Safe, built, non-green cells that may receive residents in plan v1.", "count")
    add("valencia.plan.freed_land.area_km2", "freed_area_m2", "km2",
        "Freed land: zone and margin parts of cells that held residents or buildings.",
        "sum of cleared sub-cell areas", scale=1e-6, rnd=2)
    add("valencia.plan.freed_land.built_m2", "freed_built_m2_before", "m2",
        "GHSL built surface today on the freed land; the plan sets it to 0.",
        "sum over cells of built surface x (1 - share kept)")
    add("valencia.plan.margin.distance_m", "self_check.margin.flood_river:in_zone.margin_subcells", "m",
        "Clearance between every housing district and the river, coast and wildfire zone masks.",
        "margin in 10 m sub-cells x 10", scale=10)
    add("valencia.plan.south.residents_moved", "south.residents_moved", "residents",
        "Residents who move from the south of the municipality, south of 39.42346 N (Albufera villages).",
        "sum of moved residents over cells in block rows 16 and below")
    add("valencia.plan.south.eligible_cells", "south.receiving_cells_eligible", "cells",
        "Receiving cells south of 39.42346 N.", "count")
    add("valencia.plan.south.residents_on_safe_parts", "south.residents_on_cells_with_a_safe_part",
        "residents", "Residents today on cells south of 39.42346 N that have any safe part.", "sum")
    cal = meta["self_check"]["read_sites_calibration"]
    if cal.get("available"):
        cids = [cal["save_shapes"], cal["read_sites"]]
        add("valencia.plan.calibration.subcells_in_test_polygon",
            "self_check.read_sites_calibration.subcells_in_polygon", "sub-cells",
            "10 m sub-cells whose centres fall inside the logged read_sites test rectangle.",
            "count on the 10 m lattice", cids,
            note="read_sites zone_share x this count is the whole number "
                 f"{round(cal['read_sites_zone_subcells'])}")
        add("valencia.plan.calibration.read_sites_zone_subcells",
            "self_check.read_sites_calibration.read_sites_zone_subcells", "sub-cells",
            "Zone sub-cells in the test rectangle by read_sites: its zone_share times the sub-cell count.",
            "zone_share x sub-cells in polygon", cids,
            note="the 50 m counts allow " + " to ".join(map(str, cal["zone_subcells_allowed_by_50m_counts"])))
    if VARIANTS.exists():
        variants = json.loads(VARIANTS.read_text())
        for key, v in sorted(variants.items()):
            add(f"valencia.plan.variant_{key}.residents_moved", f"{key}.residents_moved", "residents",
                f"Residents who move with a river and coast margin of {key.rsplit('_', 1)[1]}0 m.",
                "same build, other margin", output="plan/margin_variants.json", obj=variants,
                command=v["command"])
    NUMBERS.parent.mkdir(parents=True, exist_ok=True)
    NUMBERS.write_text(json.dumps({"area": "housing", "numbers": out}, indent=1, ensure_ascii=False) + "\n")


def main(argv) -> int:
    sample = int(argv[argv.index("--sample") + 1]) if "--sample" in argv else None
    if "--margin-flood-subcells" in argv:  # variant (e.g. 5 = one 50 m cell); outputs not written
        m_ = int(argv[argv.index("--margin-flood-subcells") + 1])
        MARGIN_SUB["flood_river:in_zone"] = MARGIN_SUB["flood_coast"] = m_
        if "--write" not in argv:
            sample = sample or -1
    na, ba, ma = read_grid(str(GRID_A))
    nb, bb, mb = read_grid(str(GRID_B))
    assert all(ma[k] == mb[k] for k in ("width", "height", "pixel_deg", "west", "north"))
    lat = Lattice(ma)
    W, H, px, west, north = lat.W, lat.H, lat.px, lat.west, lat.north
    SX, SY = lat.SX, lat.SY
    A = {n: i for i, n in enumerate(na)}
    B = {n: i for i, n in enumerate(nb)}
    n_cells = W * H
    pop, built = ba[A["population"]], ba[A["built_surface"]]
    counted = [h for h in COMPARED if h in A]
    inside = [not math.isnan(v) for v in pop]
    zone100 = [max(num(ba[A[h]][i]) for h in counted) for i in range(n_cells)]
    builtup = bb[B["land_cover:built-up"]]
    green = [sum(num(bb[B["land_cover:" + g]][i]) for g in GREEN) for i in range(n_cells)]

    lc_bands = ["land_cover:built-up"] + ["land_cover:" + g for g in GREEN]
    f50, m50 = read_bands(str(GRID_50), ["flood_coast", "flood_river:in_zone"])
    f20n, m20n = read_bands(str(GRID_20N), ["wildfire:in_zone"] + lc_bands)
    f20s, m20s = read_bands(str(GRID_20S), ["wildfire:in_zone"] + lc_bands)

    def area_ha(i):
        la = north - (i // W + 0.5) * px
        return (px * 111320 * math.cos(math.radians(la))) * (px * 110574) / 1e4

    def is_edge(i):
        y, x = divmod(i, W)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                yy, xx = y + dy, x + dx
                if not (0 <= yy < H and 0 <= xx < W) or not inside[yy * W + xx]:
                    return True
        return False

    edge = [inside[i] and is_edge(i) for i in range(n_cells)]
    dens = sorted(num(pop[i]) / area_ha(i) for i in range(n_cells)
                  if inside[i] and not edge[i] and num(pop[i]) > 0)
    cap = dens[int(round(CAP_PERCENTILE / 100 * (len(dens) - 1)))]
    lat0 = math.radians(north - H * px / 2)
    kx, ky = px * 111320 * math.cos(lat0), px * 110574  # metres per 100 m cell step

    def cell_xy(i):
        return divmod(i, W)

    # ---------------- v0 baseline (whole 100 m cells, edge cells move) ----------------
    v0_receive = [i for i in range(n_cells)
                  if inside[i] and not edge[i] and zone100[i] == 0 and num(built[i]) > 0
                  and num(builtup[i]) >= 0.5 and green[i] < 0.5]
    v0_sources = [i for i in range(n_cells)
                  if inside[i] and num(pop[i]) > 0 and (zone100[i] > 0 or edge[i])]
    v0_room = {i: max(0.0, cap * area_ha(i) - num(pop[i])) for i in v0_receive}
    _, v0_flows = allocate(v0_sources, {i: num(pop[i]) for i in v0_sources}, v0_receive,
                           v0_room, cell_xy, kx, ky, "largest_first")
    v0_stats = move_stats(v0_flows)
    v0_stats["residents_moved_from_zone_cells"] = round(
        sum(num(pop[i]) for i in v0_sources if zone100[i] > 0))
    v0_stats["residents_moved_from_safe_edge_cells"] = round(
        sum(num(pop[i]) for i in v0_sources if zone100[i] == 0))

    # ---------------- zone masks on the 10 m lattice, then the margin ----------------
    gy0, gx0 = round(-north / lat.ps), round(west / lat.ps)
    assert abs(-north / lat.ps - gy0) < 1e-3 and abs(west / lat.ps - gx0) < 1e-3
    n50, n20n, n20s, n100 = lat.nest(m50), lat.nest(m20n), lat.nest(m20s), lat.nest(ma)
    zmask = {h: bytearray(SX * SY) for h in counted}   # zone (superset), no margin
    dmask = {h: bytearray(SX * SY) for h in counted}   # zone plus margin
    zone_info = {}
    for h in ("flood_river:in_zone", "flood_coast"):
        rects = possible_pixels(NATIVE[h], gy0, gx0,
                                [(f50[h], m50, n50), (ba[A[h]], ma, n100)])
        paint(lat, zmask[h], rects, 0)
        zone_info[h] = {"native_pixel_subcells": NATIVE[h], "possible_zone_pixels": len(rects),
                        "grid_cells_with_share_50m": sum(1 for v in f50[h] if v == v and v > 0)}
    rects_w = (raster_rects(f20n["wildfire:in_zone"], m20n, n20n)
               + raster_rects(f20s["wildfire:in_zone"], m20s, n20s))
    paint(lat, zmask["wildfire:in_zone"], rects_w, 0)
    zone_info["wildfire:in_zone"] = {
        "grid_cells_with_share_20m": sum(1 for f in (f20n, f20s) for v in f["wildfire:in_zone"]
                                         if v == v and v > 0)}
    for h in ("liquefaction:in_zone", "landslide:in_zone"):
        paint(lat, zmask[h], raster_rects(ba[A[h]], ma, n100), 0)
        zone_info[h] = {"grid_cells_with_share_100m": sum(1 for v in ba[A[h]] if v == v and v > 0)}

    # tightness and safety net: the mask must hold at least the zone count of every cell
    for h, grids_h in (("flood_river:in_zone", [(f50[h_], m50, n50, 25) for h_ in ["flood_river:in_zone"]]
                        + [(ba[A["flood_river:in_zone"]], ma, n100, 100)]),
                       ("flood_coast", [(f50["flood_coast"], m50, n50, 25),
                                        (ba[A["flood_coast"]], ma, n100, 100)]),
                       ("wildfire:in_zone", [(f20n["wildfire:in_zone"], m20n, n20n, 4),
                                             (f20s["wildfire:in_zone"], m20s, n20s, 4),
                                             (ba[A["wildfire:in_zone"]], ma, n100, 100)])):
        exact = over = short = 0
        net = []
        for band, meta, (k, oy, ox), per in grids_h:
            w = meta["width"]
            for i, v in enumerate(band):
                if not (v == v and v > 0):
                    continue
                r, c = divmod(i, w)
                y0, x0 = oy + k * r, ox + k * c
                got = count_in(lat, zmask[h], y0, x0, y0 + k - 1, x0 + k - 1)
                want = v * per
                if abs(want - round(want)) > 1e-3:   # boundary cell, share over its valid part
                    want = math.floor(want)
                want = round(want)
                if got == want:
                    exact += 1
                elif got > want:
                    over += 1
                else:
                    short += 1
                    net.append((y0, x0, y0 + k - 1, x0 + k - 1))
        paint(lat, zmask[h], net, 0)
        zone_info[h].update({"cells_count_exact": exact, "cells_count_above": over,
                             "cells_count_short_blocked_whole": short})
    for h in counted:
        nz = zmask[h].count(1)
        zone_info[h]["zone_subcells"] = nz
        zone_info[h]["margin_subcells"] = MARGIN_SUB[h]
    for h in counted:
        rows = []
        zm = zmask[h]
        # dilate by painting every zone run grown by the margin
        for yy in range(SY):
            row = zm[yy * SX:(yy + 1) * SX]
            x = row.find(1)
            while x != -1:
                e = row.find(0, x)
                e = SX if e == -1 else e
                rows.append((yy, x, yy, e - 1))
                x = row.find(1, e) if e < SX else -1
        paint(lat, dmask[h], rows, MARGIN_SUB[h])
    calibration = calibrate(lat, zmask, f50["flood_river:in_zone"], m50, n50)
    evidence = lattice_evidence(lat, f50, m50, n50, ba, A, ma, f20s, m20s, gy0)

    acc = 0
    for bit_i, h in enumerate(counted):
        acc |= int.from_bytes(dmask[h], "little") << bit_i
    blk = bytearray(acc.to_bytes(SX * SY, "little"))
    BITS = {h: 1 << bit_i for bit_i, h in enumerate(counted)}

    # inside the city: the 50 m cell and its 8 neighbours carry data (boundary mask)
    k50, oy50, ox50 = lat.nest(m50)
    w50, h50 = m50["width"], m50["height"]
    valid50 = [v == v for v in f50["flood_river:in_zone"]]
    inb = bytearray(SX * SY)   # deep inside: usable for housing
    anyb = bytearray(SX * SY)  # any 50 m data: inside or on the boundary (freed land)
    for i, ok in enumerate(valid50):
        if not ok:
            continue
        r, c = divmod(i, w50)
        y0, x0 = oy50 + k50 * r, ox50 + k50 * c
        for yy in range(max(0, y0), min(SY, y0 + k50)):
            a, b = yy * SX + max(0, x0), yy * SX + min(SX, x0 + k50)
            if a < b:
                anyb[a:b] = b"\x01" * (b - a)
        deep = True
        for dr in (-1, 0, 1):
            for dc in (-1, 0, 1):
                rr, cc = r + dr, c + dc
                if not (0 <= rr < h50 and 0 <= cc < w50) or not valid50[rr * w50 + cc]:
                    deep = False
        if not deep:
            continue
        for yy in range(max(0, y0), min(SY, y0 + k50)):
            a, b = yy * SX + max(0, x0), yy * SX + min(SX, x0 + k50)
            if a < b:
                inb[a:b] = b"\x01" * (b - a)

    def area50_km2(i):
        la = m50["north"] - (i // w50 + 0.5) * m50["pixel_deg"]
        return (m50["pixel_deg"] * 111320 * math.cos(math.radians(la))) * (m50["pixel_deg"] * 110574) / 1e6

    boundary_mask = {"valid_cells_50m": sum(valid50),
                     "area_km2": round(sum(area50_km2(i) for i, ok in enumerate(valid50) if ok), 1)}
    foot = footprint_samples(lat, BUILDINGS)

    # 20 m land cover over kept sub-cells (for cut receiving cells)
    lc20 = []
    for f20, m20 in ((f20n, m20n), (f20s, m20s)):
        k, oy, ox = lat.nest(m20)
        lc20.append((f20, m20, k, oy, ox))

    def lc_share(subs):
        bu = gr = n = 0.0
        for s in subs:
            yy, xx = divmod(s, SX)
            for f20, m20, k, oy, ox in lc20:
                r, c = (yy - oy) // k, (xx - ox) // k
                if 0 <= r < m20["height"] and 0 <= c < m20["width"]:
                    j = r * m20["width"] + c
                    v = f20["land_cover:built-up"][j]
                    if v == v:
                        bu += v
                        gr += sum(num(f20["land_cover:" + g][j]) for g in GREEN)
                        n += 1
                        break
        return (bu / n, gr / n) if n else (0.0, 1.0)

    # ---------------- per-cell split ----------------
    kept = {}      # cell -> list of kept sub-cell indices (only cells with 0 < kept < 100)
    share = {}     # cell -> resident share that stays (footprint rule)
    n_kept = [0] * n_cells
    freed_subs = defaultdict(list)
    capped_cut = 0
    for i in range(n_cells):
        if not inside[i]:
            continue
        y, x = divmod(i, W)
        ks, total_f, kept_f, fr = [], 0, 0, []
        for yy in range(y * SUB, y * SUB + SUB):
            base = yy * SX
            for xx in range(x * SUB, x * SUB + SUB):
                s = base + xx
                total_f += foot[s]
                if blk[s] == 0 and inb[s]:
                    ks.append(s)
                    kept_f += foot[s]
                elif blk[s] and anyb[s]:
                    fr.append(s)
        n_kept[i] = len(ks)
        if 0 < len(ks) < SUB * SUB:
            kept[i] = ks
        if len(ks) == SUB * SUB:
            share[i] = 1.0
        elif not ks:
            share[i] = 0.0
        else:
            frac = len(ks) / (SUB * SUB)
            f_foot = kept_f / total_f if total_f else frac
            # no cut cell gets denser than today's cell or the cap, whichever is higher
            ceiling = max(frac, cap * area_ha(i) * frac / num(pop[i])) if num(pop[i]) > 0 else 1.0
            share[i] = min(f_foot, ceiling)
            if f_foot > ceiling:
                capped_cut += 1
        if fr and (num(pop[i]) > 0 or num(built[i]) > 0):
            freed_subs[i] = fr

    stay_res = {i: num(pop[i]) * share[i] for i in range(n_cells) if inside[i]}
    sources = [i for i in range(n_cells) if inside[i] and num(pop[i]) * (1 - share[i]) > 1e-9]
    need = {i: num(pop[i]) * (1 - share[i]) for i in sources}

    south = [i for i in range(n_cells) if inside[i] and i // W >= 16 * BLOCK]
    south_kept = [i for i in south if n_kept[i] > 0]
    south_stats = {
        "south_of_lat": round(north - 16 * BLOCK * px, 5),
        "cells": len(south),
        "cells_with_a_safe_part": len(south_kept),
        "residents_on_cells_with_a_safe_part": round(sum(num(pop[i]) for i in south_kept)),
        "built_m2_on_safe_parts": round(sum(num(built[i]) * share[i] for i in south_kept)),
        "cells_with_a_safe_part_green_share_at_least_0_5": sum(1 for i in south_kept if green[i] >= 0.5),
    }
    receive, room0, rec_lc = [], {}, {}
    for i in range(n_cells):
        if not inside[i] or num(built[i]) <= 0 or n_kept[i] < MIN_KEPT_TO_RECEIVE:
            continue
        if n_kept[i] == SUB * SUB:
            ok = num(builtup[i]) >= 0.5 and green[i] < 0.5
        else:
            bu, gr = lc_share(kept[i])
            rec_lc[i] = (bu, gr)
            ok = bu >= 0.5 and gr < 0.5
        if ok:
            receive.append(i)
            room0[i] = max(0.0, cap * area_ha(i) * n_kept[i] / (SUB * SUB) - stay_res[i])

    runs = {}
    for order in ("largest_first", "hardest_first"):
        mi, fl = allocate(sources, need, receive, room0, cell_xy, kx, ky, order)
        runs[order] = (mi, fl, move_stats(fl))
    # choose the order with the lower P95 move; ties go to the lower mean
    chosen = min(runs, key=lambda o: (runs[o][2]["move_distance_p95_m"],
                                      runs[o][2]["move_distance_mean_m"]))
    moved_in, flows, stats = runs[chosen]

    housing = {i for i in range(n_cells) if inside[i] and stay_res[i] > 1e-9}
    housing |= {i for i, v in moved_in.items() if v > 0}
    cell_res = {i: stay_res.get(i, 0.0) + moved_in.get(i, 0.0) for i in housing}

    def subs_of(i):
        if i in kept:
            return kept[i]
        y, x = divmod(i, W)
        return [yy * SX + xx for yy in range(y * SUB, y * SUB + SUB)
                for xx in range(x * SUB, x * SUB + SUB)]

    def kept_area_m2(i):
        return area_ha(i) * 1e4 * n_kept[i] / (SUB * SUB)

    blocks = defaultdict(set)
    for i in housing:
        y, x = divmod(i, W)
        blocks[(x // BLOCK, y // BLOCK)].add(i)
    res_float = {b: sum(cell_res[i] for i in cs) for b, cs in blocks.items()}
    res_int = largest_remainder(res_float, POPULATION_2025)

    ps = lat.ps

    def rect_bounds(x0, y0, x1, y1):
        lon0, lon1 = west + x0 * ps + INSET, west + (x1 + 1) * ps - INSET
        lat1, lat0_ = north - y0 * ps - INSET, north - (y1 + 1) * ps + INSET
        return lon0, lat0_, lon1, lat1

    def rect_ring(x0, y0, x1, y1):
        lon0, lat0_, lon1, lat1 = rect_bounds(x0, y0, x1, y1)
        r = [[lon0, lat0_], [lon1, lat0_], [lon1, lat1], [lon0, lat1], [lon0, lat0_]]
        return [[[round(a, 7), round(b, 7)] for a, b in r]]

    features, all_rects = [], []
    for b in sorted(blocks, key=lambda k: (k[1], k[0])):
        cs = blocks[b]
        subs = [s for i in cs for s in subs_of(i)]
        rects = rectangles(subs, SX)
        all_rects.extend((f"D-{b[0]:02d}-{b[1]:02d}", r) for r in rects)
        area = sum(kept_area_m2(i) for i in cs)
        today = sum(stay_res.get(i, 0.0) for i in cs)
        new = sum(moved_in.get(i, 0.0) for i in cs)
        fid = f"D-{b[0]:02d}-{b[1]:02d}"
        features.append({
            "type": "Feature", "id": fid,
            "geometry": {"type": "MultiPolygon",
                         "coordinates": [rect_ring(*r) for r in rects]},
            "properties": {
                "id": fid,
                "residents": res_int[b],
                "built_m2": round(sum(num(built[i]) * share[i] if i in kept else num(built[i])
                                      for i in cs)),
                "receipt": None,
                "verified": False,
                "residents_today": round(today),
                "residents_moved_in": round(new),
                "cells": len(cs),
                "cells_cut": sum(1 for i in cs if i in kept),
                "area_m2": round(area),
                "density_per_ha": round(res_int[b] / (area / 1e4), 1),
                "vertices": 5 * len(rects),
                "call_ids": CALL_IDS,
            },
        })

    # ---------------- self-check: read every rectangle back against every grid ----------------
    grids = [("100m", ba, A, ma, counted)]
    grids.append(("50m", f50, None, m50, ["flood_river:in_zone", "flood_coast"]))
    grids.append(("20m_north", f20n, None, m20n, ["wildfire:in_zone"]))
    grids.append(("20m_south", f20s, None, m20s, ["wildfire:in_zone"]))
    finest = {"flood_river:in_zone": "50m", "flood_coast": "50m",
              "wildfire:in_zone": "20m", "liquefaction:in_zone": "100m",
              "landslide:in_zone": "100m"}
    check = {}
    for gname, data, idx, meta, bands in grids:
        w, h, p, gw, gn = meta["width"], meta["height"], meta["pixel_deg"], meta["west"], meta["north"]
        for band in bands:
            arr = data[idx[band]] if idx else data[band]
            touch = 0
            for fid, r in all_rects:
                lon0, lat0_, lon1, lat1 = rect_bounds(*r)
                c0, c1 = math.floor((lon0 - gw) / p), math.floor((lon1 - gw) / p)
                r0, r1 = math.floor((gn - lat1) / p), math.floor((gn - lat0_) / p)
                hit_ = False
                for rr in range(max(0, r0), min(h - 1, r1) + 1):
                    for cc in range(max(0, c0), min(w - 1, c1) + 1):
                        v = arr[rr * w + cc]
                        if v == v and v > 0:
                            hit_ = True
                touch += hit_
            # a 50 m cell with a share above 0 lies wholly inside the margin only when the
            # margin spans the rest of the cell (4 sub-cells); with a smaller margin the
            # sub-cell mask check below decides and this count is for information
            span = round(p / lat.ps) - 1
            decisive = gname.startswith(finest[band]) and (
                finest[band] != "50m" or MARGIN_SUB[band] >= span)
            check[f"{band}@{gname}"] = {"rectangles_on_cells_with_zone_share": touch,
                                        "decisive": decisive}
    margin_check = {}
    for hz in counted:
        bad = 0
        m_ = MARGIN_SUB[hz]
        for fid, (x0, y0, x1, y1) in all_rects:
            if count_in(lat, zmask[hz], y0 - m_, x0 - m_, y1 + m_, x1 + m_):
                bad += 1
        margin_check[hz] = {"margin_subcells": m_, "rectangles_closer_than_margin": bad}
    # raster-only count check, independent of the zone mask: in every housing cell the
    # zone sub-cells (share x 100) and the kept sub-cells must fit into the 100 sub-cells
    count_room = {}
    for hz in counted:
        band = ba[A[hz]]
        count_room[hz] = sum(1 for i in housing
                             if round(num(band[i]) * 100) + n_kept[i] > SUB * SUB)
    zone_ok = (all(v["rectangles_on_cells_with_zone_share"] == 0 for v in check.values() if v["decisive"])
               and all(v["rectangles_closer_than_margin"] == 0 for v in margin_check.values())
               and all(v == 0 for v in count_room.values()))

    # density checks on receiving cells
    rec_after = [(cell_res[i] / (kept_area_m2(i) / 1e4), i) for i in moved_in if moved_in[i] > 0]
    max_rec_density = max(d for d, _ in rec_after)
    above_cap_today = [i for i in range(n_cells) if inside[i] and num(pop[i]) / area_ha(i) > cap]
    stay_dens = [(cell_res[i] / (kept_area_m2(i) / 1e4), i) for i in housing if moved_in.get(i, 0) <= 0]

    population_declared = sum(f["properties"]["residents"] for f in features)
    self_check = {
        "zone_check_passed": zone_ok,
        "zone_check_rule": ("(1) every district rectangle, read back by its lon/lat bounds, overlaps "
                            "no cell with a zone share above 0 on the finest grid of each hazard "
                            "(decisive: 50 m river and coast, 20 m wildfire, 100 m liquefaction and "
                            "landslide); the 100 m river, coast and wildfire bands are listed for "
                            "information only: a cut cell overlaps a 100 m cell whose zone share is "
                            "above 0 while its own sub-cells lie outside the zone. (2) no rectangle "
                            "comes closer than the margin to the 10 m zone mask. (3) in every housing cell the "
                            "100 m zone count plus the kept sub-cells fits into 100 sub-cells"),
        "per_band": check,
        "margin": margin_check,
        "housing_cells_where_zone_count_plus_kept_exceeds_100": count_room,
        "read_sites_calibration": calibration,
        "lattice_evidence": evidence,
        "population_ok": population_declared == POPULATION_2025,
        "max_receiving_cell_density_per_ha": round(max_rec_density, 1),
        "receiving_cells_within_cap": max_rec_density <= cap + 1e-6,
    }

    PLAN.mkdir(exist_ok=True)
    meta_props = {"plan": "valencia_housing_v1", "sources": SOURCES,
                  "geometry": "MultiPolygon of sub-cell rectangles (1/10 of a 100 m cell), inset 0.1 m"}
    if sample == -1:
        variant = {"command": "python3 -I " + " ".join(["scripts/build_plan.py"] + argv[1:]),
                   "margin_subcells": MARGIN_SUB, **stats,
                   "cells_cut": sum(1 for i in kept if num(pop[i]) > 0),
                   "residents_staying_in_cut_cells": round(sum(stay_res[i] for i in kept)),
                   "zone_check_passed": zone_ok}
        known = json.loads(VARIANTS.read_text()) if VARIANTS.exists() else {}
        known[f"margin_flood_subcells_{MARGIN_SUB['flood_coast']}"] = variant
        VARIANTS.write_text(json.dumps(known, indent=1, sort_keys=True) + "\n")
        print(json.dumps(variant, indent=1))
        return 0
    if sample:
        out = {"type": "FeatureCollection", "name": "valencia_housing_v1_districts_sample",
               "plan": meta_props, "features": features[:sample]}
        (PLAN / "districts.geojson").write_text(json.dumps(out, indent=1))
        print(f"sample with {sample} districts -> plan/districts.geojson")
        return 0

    # ---------------- freed land: blocked sub-cells of cells that held residents or buildings ----
    freed = defaultdict(list)
    freed_cells_haz = {}
    for i, fr in freed_subs.items():
        bits = 0
        for s in fr:
            bits |= blk[s]
        haz = tuple(h for h in counted if bits & BITS[h])
        y, x = divmod(i, W)
        freed[((x // BLOCK, y // BLOCK), haz)].append(i)
        freed_cells_haz[i] = haz
    freed_features = []
    for (b, haz), cs in sorted(freed.items(), key=lambda kv: (kv[0][0][1], kv[0][0][0], kv[0][1])):
        fid = f"F-{b[0]:02d}-{b[1]:02d}-" + "+".join(h.split(":")[0] for h in haz)
        subs = [s for i in cs for s in freed_subs[i]]
        freed_features.append({
            "type": "Feature", "id": fid,
            "geometry": {"type": "MultiPolygon",
                         "coordinates": [rect_ring(*r) for r in rectangles(subs, SX)]},
            "properties": {
                "id": fid, "residents": 0, "built_m2": 0,
                "hazards": [h.split(":")[0] for h in haz],
                "new_use": " / ".join(USE.get(h, "green space") for h in haz),
                "residents_before": round(sum(num(pop[i]) * (1 - share[i]) for i in cs)),
                "built_m2_before": round(sum(num(built[i]) * (1 - share[i]) for i in cs)),
                "cells": len(cs),
                "area_m2": round(sum(area_ha(i) * 1e4 * len(freed_subs[i]) / (SUB * SUB)
                                     for i in cs)),
                "call_ids": CALL_IDS,
                "verified": False,
            },
        })

    # moves aggregated by block pair, with the resident-weighted mean distance
    agg = defaultdict(lambda: [0.0, 0.0, 0.0])
    for s, r, w, d in flows:
        sy, sx = divmod(s, W)
        ry, rx = divmod(r, W)
        a = agg[((sx // BLOCK, sy // BLOCK), (rx // BLOCK, ry // BLOCK))]
        a[0] += w
        a[1] += w * d
        a[2] = max(a[2], d)
    moves = [{"from_block": f"{a[0]:02d}-{a[1]:02d}", "to_block": f"{c[0]:02d}-{c[1]:02d}",
              "residents": round(v[0]), "distance_m_mean": round(v[1] / v[0]),
              "distance_m_max": round(v[2])}
             for (a, c), v in sorted(agg.items()) if round(v[0]) > 0]

    (PLAN / "districts.geojson").write_text(json.dumps(
        {"type": "FeatureCollection", "name": "valencia_housing_v1_districts",
         "plan": meta_props, "features": features}, indent=1))
    (PLAN / "freed_land.geojson").write_text(json.dumps(
        {"type": "FeatureCollection", "name": "valencia_housing_v1_freed_land",
         "plan": meta_props, "features": freed_features}, indent=1))
    (PLAN / "moves.json").write_text(json.dumps(moves, indent=1))

    exposure = json.loads(EXPOSURE.read_text())
    cut_cells = [i for i in kept if num(pop[i]) > 0]
    src_zone = [i for i in sources if zone100[i] > 0]
    meta = {
        **meta_props,
        "density_cap_per_ha": round(cap, 1),
        "density_cap_rule": f"P{CAP_PERCENTILE} of residents per ha over {len(dens)} populated interior cells",
        "population_declared": population_declared,
        "population_grid": round(sum(num(pop[i]) for i in range(n_cells) if inside[i]), 2),
        "residents_in_zone_today_lower": exposure["residents_in_any_zone_lower"],
        "residents_in_zone_today_upper": exposure["residents_in_any_zone_upper"],
        **stats,
        "residents_moved_from_zone_cells_100m": round(sum(need[i] for i in src_zone)),
        "residents_moved_from_safe_cells_100m": round(sum(need[i] for i in sources if zone100[i] == 0)),
        "allocation_order": chosen,
        "allocation_orders_compared": {o: runs[o][2] for o in runs},
        "v0_baseline": v0_stats,
        "cells_cut": len(cut_cells),
        "residents_staying_in_cut_cells": round(sum(stay_res[i] for i in cut_cells)),
        "cut_cells_capped_at_today_density_or_cap": capped_cut,
        "south": {**south_stats,
                  "receiving_cells_eligible": sum(1 for i in receive if i // W >= 16 * BLOCK),
                  "residents_moved": round(sum(need[i] for i in sources if i // W >= 16 * BLOCK))},
        "zone_mask": zone_info,
        "boundary_mask_50m": boundary_mask,
        "receiving_cells_used": sum(1 for v in moved_in.values() if v > 0),
        "receiving_cells_eligible": len(receive),
        "receiving_cells_eligible_cut": sum(1 for i in receive if i in kept),
        "districts": len(features),
        "district_area_m2": sum(f["properties"]["area_m2"] for f in features),
        "district_built_m2": sum(f["properties"]["built_m2"] for f in features),
        "district_rectangles_total": len(all_rects),
        "district_vertices_total": sum(f["properties"]["vertices"] for f in features),
        "district_vertices_max": max(f["properties"]["vertices"] for f in features),
        "freed_features": len(freed_features),
        "freed_cells": len(freed_cells_haz),
        "freed_area_m2": sum(f["properties"]["area_m2"] for f in freed_features),
        "freed_built_m2_before": sum(f["properties"]["built_m2_before"] for f in freed_features),
        "max_district_density_per_ha": max(f["properties"]["density_per_ha"] for f in features),
        "cells_above_cap_today": len(above_cap_today),
        "residents_in_cells_above_cap_today": round(sum(num(pop[i]) for i in above_cap_today)),
        "max_cell_density_today_per_ha": round(max(num(pop[i]) / area_ha(i)
                                                   for i in range(n_cells) if inside[i]), 1),
        "max_staying_cell_density_per_ha": round(max(d for d, _ in stay_dens), 1),
        "self_check": self_check,
    }
    (PLAN / "plan_meta.json").write_text(json.dumps(meta, indent=1))
    write_numbers(meta)
    print(json.dumps(meta, indent=1))
    if not (zone_ok and self_check["population_ok"] and self_check["receiving_cells_within_cap"]):
        print("SELF-CHECK FAILED", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
