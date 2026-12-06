"""Transit inputs for the network model, and how many residents live near a line.

Valencia, plan read from plan/districts.geojson (any plan in that format).

1. Demand points. Each housing district of the plan is sampled on a 50 m
   lattice (the centres of the 50 m sub-cells of the 100 m grid). The plan
   declares residents per district only, so a district's residents are spread
   evenly over its samples. Samples are pooled into bins of 4 x 5 cells of the
   100 m grid (about 400 m north-south by 390 m east-west) and split by road
   part (step 2), so each point belongs to exactly one part; a point sits at
   its residents' centroid. Residents are rounded with the largest-remainder
   method so the points add up to the plan total.
2. Road components. The street network without the segments that run through
   a counted zone, rebuilt as twin_api.network builds its variant
   without_paths_bridge_at_0.5: footways, paths, steps, cycleways, pedestrian
   ways, bridleways and tracks are left out; a segment is cut when a 25 m
   sample falls in a 100 m cell whose largest counted zone share is at least
   0.5, unless both ends lie outside and at most 250 m run inside. A cell
   belongs to the part of the first kept segment that touches it (or touches
   a neighbouring cell). The script reproduces that variant's two largest
   parts for today's residents (data/derived/valencia_network_check.json)
   and stops if it cannot.
3. Crossings. From every node where a populated part meets the rest of the
   network, the shortest way (at most 3 km) over cut road segments, or along
   the railways, to the nearest node of each other populated part. Ways
   between the same two parts are duplicates when they share an in-zone
   edge, their in-zone midpoints are less than 120 m apart, they carry the
   same bridge name, or they share at least 30 % of their 50 m zone cells;
   the way with less length in the zones stays. Each crossing gets its
   length inside the counted zones (river and coast from the 50 m grid, the
   other zones from the 100 m grid, any share above 0), the deepest river
   flood depth on it (1-in-500 years from the 50 m grid; for a like-for-like
   comparison 1-in-500, 1-in-100 and 1-in-10 years from the 100 m grid), the
   residents of the two parts it joins and its catchment on each side: the
   plan residents of that part (50 m samples) for whom its end on their side
   is the nearest end among crossings of the same mode and pair. A crossing
   links the smaller of its two catchments; crossings are ranked by linked
   residents per metre inside the zones.
4. Reach. Share of residents within 400 m (and 800 m as a sensitivity) of a
   line: today's railways by type, and any line file passed with --lines.
   Distance is to the line, not to stations (the toolkit has no station
   layer), so it is an upper bound for access.

Usage:
  uv run python -m twin_api.systems.transit (from backend/) [--plan plan/districts.geojson]
         [--lines lines.geojson ...] [--radius 400]
Relative paths in the options are read from the repository root.
Outputs: systems/demand_points.geojson, systems/crossings.geojson,
systems/transit_coverage.json, data/numbers.d/transit.json and the generated
block of systems/transit.md. Standard library only.
"""
from __future__ import annotations

import hashlib
import heapq
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

from ..paths import REPO_ROOT as ROOT
from ..grid import COMPARED, num, read_grid

SCRIPT = "backend/twin_api/systems/transit.py"
COMMAND = "cd backend && uv run python -m twin_api.systems.transit"
CALL = {
    "grid_100m": "6b9539797ece4388",
    "grid_50m": "b208de52e1b9ee72",
    "grid_rp": "9c59901d217b616d",
    "roads": "b0896891eb575025",
    "railways": "b7d392255c5ea965",
    "check_city": "9924905561477caa",
    "boundary_ref": "e39384d8b7900f24",
}
FILES = {
    "grid_100m": "data/raw/6b9539797ece4388_export-grid-population-built-surface-flo.tif",
    "grid_50m": "data/raw/b208de52e1b9ee72_export-grid-flood-coast-flood-river-elev.tif",
    "grid_rp": "data/raw/9c59901d217b616d_export-grid-flood-river-rp100-flood-rive.tif",
    "roads": "data/raw/b0896891eb575025_export-features-roads.geojson",
    "railways": "data/raw/b7d392255c5ea965_export-features-railways.geojson",
}
REFERENCE = "data/derived/valencia_network_check.json"
REFERENCE_VARIANT = "without_paths_bridge_at_0.5"
OUT = {
    "demand": "systems/demand_points.geojson",
    "crossings": "systems/crossings.geojson",
    "coverage": "systems/transit_coverage.json",
    "numbers": "data/numbers.d/transit.json",
    "doc": "systems/transit.md",
}

# Shared with the network check so both build the same network.
# TODO: the network-building steps below still mirror twin_api.network.main;
# move them into one function there and call it from both.
from ..network import BRIDGE_MAX_M, CUT_SHARE, M_LAT, M_LON, STEP_M, WALK_CLASSES  # noqa: E402

BIN_ROWS, BIN_COLS = 4, 5   # demand bins in 100 m grid cells
RADIUS_M = 400.0            # team proposal (Briefing-Peter, Aufgabe 3)
SENSITIVITY_M = 800.0
MAX_CROSSING_M = 3000.0
DEDUP_M = 120.0
DEDUP_CELL_SHARE = 0.3
SUSPECT_DEPTH_M = 10.0      # layers.json: depths over 10 m are suspect
HAZARDS = ["flood_river", "flood_coast", "liquefaction", "landslide", "wildfire"]
RAIL_TYPE = {"subway": "metro", "tram": "tram", "standard_gauge": "rail", "unknown": "unknown"}
BASELINE_GROUPS = {
    "metro": {"subway"},
    "tram": {"tram"},
    "metro_and_tram": {"subway", "tram"},
    "rail": {"standard_gauge"},
    "metro_tram_rail": {"subway", "tram", "standard_gauge"},
}
BRIDGE_WORDS = ("pont", "puente", "pasarel")
OTHER_WRITER_PREFIXES = ("valencia.transit.events_", "valencia.transit.moves")  # ids written by transit_events
NEAR_GROUPS = {"metro_tram": "metro_and_tram", "rail_any": "metro_tram_rail"}  # per-point fields
NEAREST_MAX_M = 20000.0     # beyond this the per-point distance is null
DOC_BEGIN = "<!-- BEGIN GENERATED BY backend/twin_api/systems/transit.py -->"
DOC_END = "<!-- END GENERATED -->"


# ---------------------------------------------------------------- helpers

class Grid:
    def __init__(self, path: Path):
        self.names, self.bands, m = read_grid(str(path))
        self.col = {n: i for i, n in enumerate(self.names)}
        self.w, self.h = m["width"], m["height"]
        self.px, self.west, self.north = m["pixel_deg"], m["west"], m["north"]

    def cell(self, lon, lat):
        """Same rounding as cell_of in network_check.py."""
        x, y = int((lon - self.west) / self.px), int((self.north - lat) / self.px)
        return y * self.w + x if 0 <= x < self.w and 0 <= y < self.h else None

    def band(self, name):
        return self.bands[self.col[name]]


class UnionFind:
    def __init__(self):
        self.parent = {}

    def find(self, a):
        p = self.parent.setdefault(a, a)
        while p != self.parent[p]:
            self.parent[p] = self.parent[self.parent[p]]
            p = self.parent[p]
        self.parent[a] = p
        return p

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


def metres(lon1, lat1, lon2, lat2):
    dx = (lon2 - lon1) * M_LON * math.cos(math.radians(lat1))
    dy = (lat2 - lat1) * M_LAT
    return math.hypot(dx, dy)


def largest_remainder(values: dict, total: int) -> dict:
    floors = {k: math.floor(v) for k, v in values.items()}
    rest = total - sum(floors.values())
    order = sorted(values, key=lambda k: (values[k] - floors[k], str(k)), reverse=True)
    for k in order[:rest]:
        floors[k] += 1
    return floors


def point_in_rings(x, y, rings):
    inside = False
    for ring in rings:
        j = len(ring) - 1
        for i in range(len(ring)):
            xi, yi = ring[i][0], ring[i][1]
            xj, yj = ring[j][0], ring[j][1]
            if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
                inside = not inside
            j = i
    return inside


def polygons(geom):
    if geom["type"] == "Polygon":
        return [geom["coordinates"]]
    if geom["type"] == "MultiPolygon":
        return geom["coordinates"]
    raise ValueError(f"district geometry {geom['type']} is not a polygon")


def lines_of(geom):
    if geom["type"] == "LineString":
        return [geom["coordinates"]]
    if geom["type"] == "MultiLineString":
        return geom["coordinates"]
    return []


def merge_fragment(path: Path, own: list, keep) -> dict:
    """Registry fragment data/numbers.d/transit.json with the entries `own` of one writer plus the
    entries of the other writers of the same file that `keep` accepts, sorted by id."""
    others = []
    if path.exists():
        try:
            others = [n for n in json.load(open(path, encoding="utf-8")).get("numbers", []) if keep(n)]
        except ValueError:
            others = []
    return {"area": "transit", "numbers": sorted(list(own) + others, key=lambda n: n["id"])}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ---------------------------------------------------------------- reach

class LineIndex:
    """Line segments in a bucket grid of radius_m, in local metres."""

    def __init__(self, polylines, lat0, radius_m):
        self.k = M_LON * math.cos(math.radians(lat0))
        self.r = radius_m
        self.buckets = defaultdict(list)
        self.length_m = 0.0
        for pl in polylines:
            pts = [self.xy(p[0], p[1]) for p in pl]
            for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
                self.length_m += math.hypot(x2 - x1, y2 - y1)
                for bx in range(int(min(x1, x2) // self.r), int(max(x1, x2) // self.r) + 1):
                    for by in range(int(min(y1, y2) // self.r), int(max(y1, y2) // self.r) + 1):
                        self.buckets[(bx, by)].append((x1, y1, x2, y2))

    def xy(self, lon, lat):
        return lon * self.k, lat * M_LAT

    def near(self, lon, lat):
        x, y = self.xy(lon, lat)
        bx, by = int(x // self.r), int(y // self.r)
        r2 = self.r * self.r
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for x1, y1, x2, y2 in self.buckets.get((bx + dx, by + dy), ()):
                    vx, vy = x2 - x1, y2 - y1
                    L = vx * vx + vy * vy
                    t = 0.0 if L == 0 else max(0.0, min(1.0, ((x - x1) * vx + (y - y1) * vy) / L))
                    ex, ey = x1 + t * vx - x, y1 + t * vy - y
                    if ex * ex + ey * ey <= r2:
                        return True
        return False

    def distance(self, lon, lat, max_m):
        """Distance in metres to the nearest line, or None if none lies within max_m.
        Searches rings of buckets outwards: a segment first met in ring k+1 is at least
        k bucket widths away, so the search stops once the best distance is below that."""
        x, y = self.xy(lon, lat)
        bx, by = int(x // self.r), int(y // self.r)
        best = math.inf
        for k in range(int(max_m // self.r) + 2):
            ring = [(bx + dx, by + dy) for dx in range(-k, k + 1) for dy in range(-k, k + 1)
                    if max(abs(dx), abs(dy)) == k]
            for key in ring:
                for x1, y1, x2, y2 in self.buckets.get(key, ()):
                    vx, vy = x2 - x1, y2 - y1
                    L = vx * vx + vy * vy
                    t = 0.0 if L == 0 else max(0.0, min(1.0, ((x - x1) * vx + (y - y1) * vy) / L))
                    best = min(best, math.hypot(x1 + t * vx - x, y1 + t * vy - y))
            if best <= k * self.r:
                break
        return best if best <= max_m else None


def reach(samples, polylines, lat0, radius_m):
    """samples: (lon, lat, residents). Residents within radius_m of any line."""
    idx = LineIndex(polylines, lat0, radius_m)
    total = sum(s[2] for s in samples)
    within = sum(s[2] for s in samples if idx.near(s[0], s[1]))
    return {
        "residents_within": round(within),
        "residents_total": round(total),
        "share": round(within / total, 4) if total else None,
        "line_km": round(idx.length_m / 1000, 1),
        "lines": len(polylines),
    }


def coverage_function(path, plan_samples, today_samples, lat0, radius_m):
    """Read a GeoJSON line file; share of residents within radius_m of its lines,
    in total and per mode (property mode, kind, class or type, if present)."""
    fc = json.load(open(ROOT / path, encoding="utf-8"))
    groups = defaultdict(list)
    allp = []
    for f in fc["features"]:
        props = f.get("properties") or {}
        mode = next((props[k] for k in ("mode", "kind", "class", "type") if props.get(k)), None)
        for pl in lines_of(f["geometry"]):
            allp.append(pl)
            if mode is not None:
                groups[str(mode)].append(pl)
    res = {"file": str(path), "radius_m": radius_m,
           "plan": reach(plan_samples, allp, lat0, radius_m),
           "today": reach(today_samples, allp, lat0, radius_m),
           "by_mode": {}}
    for mode, pls in sorted(groups.items()):
        res["by_mode"][mode] = {"plan": reach(plan_samples, pls, lat0, radius_m),
                                "today": reach(today_samples, pls, lat0, radius_m)}
    return res


# ---------------------------------------------------------------- main

def main(argv) -> int:
    # relative paths in the options are read from the repository root, wherever the module runs from
    plan_path = ROOT / argv[argv.index("--plan") + 1] if "--plan" in argv else ROOT / "plan/districts.geojson"
    radius = float(argv[argv.index("--radius") + 1]) if "--radius" in argv else RADIUS_M
    line_files = [argv[i + 1] for i, a in enumerate(argv) if a == "--lines"]

    g = Grid(ROOT / FILES["grid_100m"])
    g50 = Grid(ROOT / FILES["grid_50m"])
    grp = Grid(ROOT / FILES["grid_rp"])
    assert (grp.w, grp.h, grp.px, grp.west, grp.north) == (g.w, g.h, g.px, g.west, g.north)
    n = g.w * g.h
    pop = g.band("population")
    present = [h for h in COMPARED if h in g.col]
    zone = [max(num(g.bands[g.col[h]][i]) for h in present) for i in range(n)]
    inside = [not math.isnan(v) for v in pop]
    water = g.band("wildfire:water")
    haz100 = {"liquefaction": g.band("liquefaction:in_zone"),
              "landslide": g.band("landslide:in_zone"),
              "wildfire": g.band("wildfire:in_zone")}
    cut_band = {"flood_river": g.band("flood_river:in_zone"), "flood_coast": g.band("flood_coast"),
                **haz100}
    river50, coast50, depth50 = (g50.band("flood_river:in_zone"), g50.band("flood_coast"),
                                 g50.band("flood_river"))
    rp100, rp10 = grp.band("flood_river_rp100"), grp.band("flood_river_rp10")
    rp500_100 = g.band("flood_river")
    lat0 = g.north - g.h * g.px / 2

    # ---- 2. road network without zone segments (network_check variant)
    roads = json.load(open(ROOT / FILES["roads"], encoding="utf-8"))["features"]
    segs = []
    for f in roads:
        coords = f["geometry"]["coordinates"]
        props = f.get("properties") or {}
        cls = props.get("class")
        cells, len_half = set(), 0.0
        haz_m = Counter()
        for (lon1, lat1, *_), (lon2, lat2, *_) in zip(coords, coords[1:]):
            dist = metres(lon1, lat1, lon2, lat2)
            steps = max(1, math.ceil(dist / STEP_M))
            for k in range(steps + 1):
                c = g.cell(lon1 + (lon2 - lon1) * k / steps, lat1 + (lat2 - lat1) * k / steps)
                if c is not None:
                    cells.add(c)
                    if k < steps:
                        len_half += dist / steps if zone[c] >= CUT_SHARE else 0.0
                        for h, b in cut_band.items():
                            if num(b[c]) >= CUT_SHARE:
                                haz_m[h] += dist / steps
        ends = [g.cell(*coords[0][:2]), g.cell(*coords[-1][:2])]
        end_zone = max((zone[c] for c in ends if c is not None), default=0.0)
        keys = [(round(lon, 7), round(lat, 7)) for lon, lat, *_ in coords]
        zmax = max((zone[c] for c in cells), default=0.0)
        walk = cls in WALK_CLASSES
        hit = zmax >= CUT_SHARE
        if hit:
            hit = end_zone >= CUT_SHARE or len_half > BRIDGE_MAX_M
        segs.append({"cls": cls, "name": props.get("name"), "keys": keys, "coords": coords,
                     "cells": cells, "walk": walk, "cut": hit, "haz_m": haz_m})

    def on_edge(i):
        y, x = divmod(i, g.w)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                yy, xx = y + dy, x + dx
                if not (0 <= yy < g.h and 0 <= xx < g.w) or not inside[yy * g.w + xx]:
                    return True
        return False

    uf, cell_node, kept_keys = UnionFind(), {}, set()
    for s in segs:
        if s["walk"] or s["cut"]:
            continue
        keys = s["keys"]
        for k in keys[1:]:
            uf.union(keys[0], k)
        kept_keys.update(keys)
        for c in s["cells"]:
            cell_node.setdefault(c, keys[0])

    edge_roots = set()
    for s in segs:
        if not (s["walk"] or s["cut"]) and any(on_edge(c) for c in s["cells"]):
            edge_roots.add(uf.find(s["keys"][0]))

    cell_root_cache = {}

    def cell_root(i):
        if i in cell_root_cache:
            return cell_root_cache[i]
        node = cell_node.get(i)
        if node is None:
            y, x = divmod(i, g.w)
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    j = (y + dy) * g.w + (x + dx)
                    if node is None and 0 <= y + dy < g.h and 0 <= x + dx < g.w:
                        node = cell_node.get(j)
        r = uf.find(node) if node is not None else None
        cell_root_cache[i] = r
        return r

    # reproduce the reference variant for today's residents on safe cells
    safe = [i for i in range(n) if inside[i] and zone[i] == 0 and num(water[i]) < 0.5 and num(pop[i]) > 0]
    today_root = defaultdict(float)
    today_lon, today_lat = defaultdict(float), defaultdict(float)
    today_no_road = 0.0
    for i in safe:
        r = cell_root(i)
        p = num(pop[i])
        if r is None:
            today_no_road += p
            continue
        y, x = divmod(i, g.w)
        today_root[r] += p
        today_lon[r] += p * (g.west + (x + 0.5) * g.px)
        today_lat[r] += p * (g.north - (y + 0.5) * g.px)
    safe_total = sum(num(pop[i]) for i in safe)
    order = sorted(today_root, key=today_root.get, reverse=True)
    ref_all = json.load(open(ROOT / REFERENCE, encoding="utf-8"))["networks"]
    ref = ref_all[REFERENCE_VARIANT]
    walk_ref = ref_all["all_ways_bridge_at_0.5"]
    outside_with_paths = (walk_ref["safe_residents"] - walk_ref["largest_part_residents"]
                          - walk_ref["second_part_residents"])
    got = (round(today_root[order[0]]), round(today_root[order[1]]), round(today_no_road), round(safe_total))
    want = (ref["largest_part_residents"], ref["second_part_residents"],
            ref["residents_without_road"], ref["safe_residents"])
    if got != want:
        print(f"network does not reproduce {REFERENCE} {REFERENCE_VARIANT}: {got} != {want}", file=sys.stderr)
        return 1

    # names of the parts: the two largest by today's residents are north and south
    a, b = order[0], order[1]
    lat_a, lat_b = today_lat[a] / today_root[a], today_lat[b] / today_root[b]
    label = {a: "north" if lat_a > lat_b else "south", b: "south" if lat_a > lat_b else "north"}
    for rank, r in enumerate(order[2:], start=3):
        label[r] = f"part_{rank:02d}"

    def lab(r):
        if r is None:
            return "no_road"
        if r not in label:
            label[r] = "part_z" + hashlib.sha1(repr(r).encode()).hexdigest()[:6]
        return label[r]

    # ---- 1. plan samples and demand points
    plan = json.load(open(plan_path, encoding="utf-8"))
    plan_meta = plan.get("plan") or {}
    logged = set()
    for line in open(ROOT / "data/calllog.jsonl", encoding="utf-8"):
        if line.strip():
            logged.add(json.loads(line).get("call_id"))
    plan_sources = plan_meta.get("sources", {})
    plan_info = {
        "file": str(plan_path.relative_to(ROOT)) if plan_path.is_absolute() and ROOT in plan_path.parents else str(plan_path),
        "version": plan_meta.get("plan") or plan.get("name"),
        "sha256": sha256(plan_path),
        "districts": len(plan["features"]),
        # only the plan's sources that are toolkit calls in the call log (the boundary is a shapes_ref)
        "sources": {k: v for k, v in plan_sources.items() if v in logged},
        "other_refs": {k: v for k, v in plan_sources.items() if v not in logged},
    }
    step = g.px / 2
    sample_m2 = (step * M_LON * math.cos(math.radians(lat0))) * (step * M_LAT)
    plan_samples = []   # (lon, lat, residents, district_id)
    plan_total = 0
    for f in plan["features"]:
        props = f["properties"]
        did = props.get("id") or f.get("id")
        res = int(props["residents"])
        plan_total += res
        pts = []
        for poly in polygons(f["geometry"]):
            xs = [p[0] for p in poly[0]]
            ys = [p[1] for p in poly[0]]
            ix0 = math.floor((min(xs) - g.west) / step - 0.5)
            ix1 = math.ceil((max(xs) - g.west) / step - 0.5)
            iy0 = math.floor((g.north - max(ys)) / step - 0.5)
            iy1 = math.ceil((g.north - min(ys)) / step - 0.5)
            for iy in range(iy0, iy1 + 1):
                lat = g.north - (iy + 0.5) * step
                for ix in range(ix0, ix1 + 1):
                    lon = g.west + (ix + 0.5) * step
                    if point_in_rings(lon, lat, poly):
                        pts.append((lon, lat))
        if not pts:  # polygon smaller than the lattice: use its first ring's mean vertex
            ring = polygons(f["geometry"])[0][0]
            pts = [(sum(p[0] for p in ring) / len(ring), sum(p[1] for p in ring) / len(ring))]
        for lon, lat in pts:
            plan_samples.append((lon, lat, res / len(pts), did))
    plan_comp = defaultdict(float)
    sample_comp = []
    for lon, lat, r, did in plan_samples:
        c = g.cell(lon, lat)
        sample_comp.append(lab(cell_root(c) if c is not None else None))
        plan_comp[sample_comp[-1]] += r
    # one point per bin and road part, so each point belongs to exactly one part
    bins = {}
    sample_bin = []
    for (lon, lat, r, did), comp in zip(plan_samples, sample_comp):
        bx = int((lon - g.west) / (g.px * BIN_COLS))
        by = int((g.north - lat) / (g.px * BIN_ROWS))
        sample_bin.append((by, bx, comp))
        bb = bins.setdefault((by, bx, comp), {"r": 0.0, "lon": 0.0, "lat": 0.0, "n": 0, "districts": set()})
        bb["r"] += r
        bb["lon"] += r * lon
        bb["lat"] += r * lat
        bb["n"] += 1
        bb["districts"].add(did)
    rounded = largest_remainder({k: v["r"] for k, v in bins.items()}, plan_total)
    points = []
    point_bins = {}
    for (by, bx, comp), bb in sorted(bins.items()):
        if rounded[(by, bx, comp)] <= 0:
            continue
        lon, lat = bb["lon"] / bb["r"], bb["lat"] / bb["r"]
        pid = f"DP-{by:03d}-{bx:03d}-{comp}"
        points.append({
            "type": "Feature", "id": pid,
            "geometry": {"type": "Point", "coordinates": [round(lon, 6), round(lat, 6)]},
            "properties": {
                "id": pid,
                "system": "transit",
                "kind": "demand_point",
                "residents": rounded[(by, bx, comp)],
                "component": comp,
                "housing_area_m2": round(bb["n"] * sample_m2),
                "district_ids": sorted(bb["districts"]),
                "call_ids": sorted(set(plan_info["sources"].values()) | {CALL["roads"], CALL["railways"]}),
                "receipt": None,
                "verified": False,
            }})
        point_bins[(by, bx, comp)] = points[-1]
    point_comp_res = Counter()
    for p in points:
        point_comp_res[p["properties"]["component"]] += p["properties"]["residents"]
    populated = {k for k, v in plan_comp.items() if v >= 1 and k != "no_road"}

    # ---- 3. crossings
    def edge_metrics(coords):
        lon1, lat1 = coords[0][0], coords[0][1]
        lon2, lat2 = coords[1][0], coords[1][1]
        dist = metres(lon1, lat1, lon2, lat2)
        steps = max(1, math.ceil(dist / STEP_M))
        m = {"length_m": dist, "zone_m": 0.0, "cut_m": 0.0, "depth_rp500": 0.0, "depth_rp500_100m": 0.0,
             "depth_rp100": 0.0, "depth_rp10": 0.0, "cells": set(), **{h: 0.0 for h in HAZARDS}}
        for k in range(steps):
            t = (k + 0.5) / steps
            lon, lat = lon1 + (lon2 - lon1) * t, lat1 + (lat2 - lat1) * t
            d = dist / steps
            c, c50 = g.cell(lon, lat), g50.cell(lon, lat)
            hz = {}
            if c50 is not None:
                hz["flood_river"] = num(river50[c50]) > 0
                hz["flood_coast"] = num(coast50[c50]) > 0
                if hz["flood_river"]:
                    m["depth_rp500"] = max(m["depth_rp500"], num(depth50[c50]))
            if c is not None:
                for h, band in haz100.items():
                    hz[h] = num(band[c]) > 0
                m["cut_m"] += d if zone[c] >= CUT_SHARE else 0.0
                if hz.get("flood_river"):
                    m["depth_rp500_100m"] = max(m["depth_rp500_100m"], num(rp500_100[c]))
                    m["depth_rp100"] = max(m["depth_rp100"], num(rp100[c]))
                    m["depth_rp10"] = max(m["depth_rp10"], num(rp10[c]))
            for h, v in hz.items():
                if v:
                    m[h] += d
            if any(hz.values()):
                m["zone_m"] += d
                if c50 is not None:
                    m["cells"].add(c50)
        return m

    def build_graph(features):
        """features: (coords, info). Nodes are rounded vertex keys."""
        adj, edges = defaultdict(list), []
        for fi, (coords, info) in enumerate(features):
            keys = [(round(c[0], 7), round(c[1], 7)) for c in coords]
            for j in range(len(keys) - 1):
                if keys[j] == keys[j + 1]:
                    continue
                e = len(edges)
                edges.append({"a": keys[j], "b": keys[j + 1], "f": fi,
                              "coords": (coords[j][:2], coords[j + 1][:2]),
                              "length_m": metres(coords[j][0], coords[j][1], coords[j + 1][0], coords[j + 1][1])})
                adj[keys[j]].append((keys[j + 1], e))
                adj[keys[j + 1]].append((keys[j], e))
        return adj, edges

    def search(adj, edges, comp_of):
        found = []
        cache = {}

        def cof(k):
            if k not in cache:
                cache[k] = comp_of(k)
            return cache[k]

        portals = [k for k in adj if cof(k) not in (None, "blocked")
                   and any(cof(v) != cof(k) and cof(v) != "blocked" for v, _ in adj[k])]
        for p in portals:
            a0 = cof(p)
            dist, prev, heap, hits = {p: 0.0}, {}, [(0.0, p)], {}
            while heap:
                d, u = heapq.heappop(heap)
                if d > dist.get(u, math.inf):
                    continue
                if u != p:
                    cu = cof(u)
                    if cu is not None:
                        if cu != a0 and cu not in hits:
                            hits[cu] = u
                        continue
                for v, e in adj[u]:
                    if cof(v) == "blocked":
                        continue
                    nd = d + edges[e]["length_m"]
                    if nd <= MAX_CROSSING_M and nd < dist.get(v, math.inf):
                        dist[v] = nd
                        prev[v] = (u, e)
                        heapq.heappush(heap, (nd, v))
            for hit in hits.values():
                path_e, nodes, u = [], [hit], hit
                while u != p:
                    u, e = prev[u]
                    path_e.append(e)
                    nodes.append(u)
                found.append((a0, cof(hit), path_e[::-1], nodes[::-1]))
        return found

    # roads: all non-walk segments; a node belongs to a part when a kept segment holds it
    road_feats = [(s["coords"], s) for s in segs if not s["walk"]]
    road_adj, road_edges = build_graph(road_feats)

    def road_comp(k):
        if k not in kept_keys:
            return None
        lb = lab(uf.find(k))
        return lb if lb in populated else None

    rails_fc = json.load(open(ROOT / FILES["railways"], encoding="utf-8"))["features"]
    rail_feats = [(f["geometry"]["coordinates"], f["properties"]) for f in rails_fc
                  if f["geometry"]["type"] == "LineString"]
    rail_adj, rail_edges = build_graph(rail_feats)

    def rail_comp(k):
        c = g.cell(k[0], k[1])
        if c is None or not inside[c]:
            return "blocked"
        if zone[c] >= CUT_SHARE:
            return None
        lb = lab(cell_root(c))
        return lb if lb in populated else None

    metric_cache = {}

    def emetric(mode, edges, e):
        if (mode, e) not in metric_cache:
            metric_cache[(mode, e)] = edge_metrics(edges[e]["coords"])
        return metric_cache[(mode, e)]

    candidates = []
    for mode, adj, edges, comp_of, feats in (("road", road_adj, road_edges, road_comp, road_feats),
                                              ("rail", rail_adj, rail_edges, rail_comp, rail_feats)):
        for a0, b0, path_e, nodes in search(adj, edges, comp_of):
            ms = [emetric(mode, edges, e) for e in path_e]
            tot = {k: sum(m[k] for m in ms) for k in ("length_m", "zone_m", "cut_m", *HAZARDS)}
            if tot["zone_m"] <= 0 and tot["cut_m"] <= 0:
                continue
            zone_edges = {e for e, m in zip(path_e, ms) if m["zone_m"] > 0 or m["cut_m"] > 0}
            # midpoint of the in-zone stretch
            half, acc, mid = (tot["zone_m"] or tot["cut_m"]) / 2, 0.0, None
            for e, m in zip(path_e, ms):
                z = m["zone_m"] or m["cut_m"]
                if acc + z >= half and z > 0:
                    (x1, y1), (x2, y2) = edges[e]["coords"]
                    t = (half - acc) / z
                    mid = (x1 + (x2 - x1) * t, y1 + (y2 - y1) * t)
                    break
                acc += z
            coords = [list(nodes[0])] + [list(k) for k in nodes[1:]]
            names, classes, tunnel_m, bridge_m = Counter(), Counter(), 0.0, 0.0
            for e, m in zip(path_e, ms):
                info = feats[edges[e]["f"]][1]
                zl = m["zone_m"] or m["cut_m"]
                if mode == "road":
                    classes[info["cls"]] += zl
                    if info.get("name"):
                        names[info["name"]] += zl
                else:
                    classes[RAIL_TYPE.get(info.get("class"), str(info.get("class")))] += zl
                    if info.get("name"):
                        names[info["name"]] += zl
                    tunnel_m += zl if info.get("is_tunnel") else 0.0
                    bridge_m += zl if info.get("is_bridge") else 0.0
            candidates.append({
                "mode": mode, "pair": tuple(sorted((a0, b0))), "side_a": a0, "side_b": b0,
                "path_e": path_e, "zone_edges": zone_edges, "coords": coords, "mid": mid,
                "tot": tot,
                "depth_rp500": max(m["depth_rp500"] for m in ms),
                "depth_rp500_100m": max(m["depth_rp500_100m"] for m in ms),
                "depth_rp100": max(m["depth_rp100"] for m in ms),
                "depth_rp10": max(m["depth_rp10"] for m in ms),
                "names": names, "classes": classes, "tunnel_m": tunnel_m, "bridge_m": bridge_m,
                "cells": set().union(*(m["cells"] for m in ms)),
                "bridges": {k for k in names if k.lower().startswith(BRIDGE_WORDS)},
            })
    candidates.sort(key=lambda c: (c["tot"]["zone_m"], c["tot"]["length_m"]))
    kept_c, used = [], defaultdict(set)
    def same(o, c):
        if (o["mode"], o["pair"]) != (c["mode"], c["pair"]):
            return False
        if o["mid"] and c["mid"] and metres(o["mid"][0], o["mid"][1], c["mid"][0], c["mid"][1]) < DEDUP_M:
            return True
        if o["bridges"] & c["bridges"]:
            return True
        small = min(len(o["cells"]), len(c["cells"]))
        return small > 0 and len(o["cells"] & c["cells"]) / small >= DEDUP_CELL_SHARE

    for c in candidates:
        if c["zone_edges"] & used[(c["mode"], c["pair"])]:
            continue
        if any(same(o, c) for o in kept_c):
            continue
        used[(c["mode"], c["pair"])] |= c["zone_edges"]
        kept_c.append(c)

    # catchment: plan residents whose nearest crossing end on their side it is (same mode and pair)
    for c in kept_c:
        c["catch"] = Counter()
    groups = defaultdict(list)
    for c in kept_c:
        groups[(c["mode"], c["pair"])].append(c)
    for (mode, pair), cs in groups.items():
        ends = {side: [(c, c["coords"][0] if c["side_a"] == side else c["coords"][-1]) for c in cs]
                for side in pair}
        for (lon, lat, r, _), comp in zip(plan_samples, sample_comp):
            if comp not in pair:
                continue
            best = min(ends[comp], key=lambda ce: metres(lon, lat, ce[1][0], ce[1][1]))[0]
            best["catch"][comp] += r
    for c in kept_c:
        zl = c["tot"]["zone_m"]
        c["catch"] = Counter({k: round(v) for k, v in c["catch"].items()})
        c["linked"] = min(c["catch"][c["side_a"]], c["catch"][c["side_b"]])
        c["benefit"] = c["linked"] / zl if zl > 0 else None
    kept_c.sort(key=lambda c: (-(c["benefit"] or 0), c["tot"]["zone_m"]))

    crossing_features = []
    for rank, c in enumerate(kept_c, start=1):
        key = "|".join(f"{x:.7f},{y:.7f}" for x, y in c["coords"])
        cid = f"X-{c['mode']}-{hashlib.sha1(key.encode()).hexdigest()[:8]}"
        c["id"] = cid
        ra, rb = round(plan_comp.get(c["side_a"], 0)), round(plan_comp.get(c["side_b"], 0))
        props = {
            "id": cid, "system": "transit", "kind": "crossing", "mode": c["mode"], "rank": rank,
            "crosses_river_zone": c["tot"]["flood_river"] > 0,
            "side_a": c["side_a"], "side_b": c["side_b"],
            "residents_side_a": ra, "residents_side_b": rb,
            "residents_joined": min(ra, rb),
            "residents_catchment_a": c["catch"][c["side_a"]],
            "residents_catchment_b": c["catch"][c["side_b"]],
            "residents_linked": c["linked"],
            "benefit_residents_per_m": round(c["benefit"], 1) if c["benefit"] is not None else None,
            "length_m": round(c["tot"]["length_m"]),
            "length_in_zone_m": round(c["tot"]["zone_m"]),
            "length_in_cut_cells_m": round(c["tot"]["cut_m"]),
            **{f"length_in_{h}_m": round(c["tot"][h]) for h in HAZARDS},
            "max_depth_rp500_m": round(c["depth_rp500"], 2),
            "max_depth_rp500_100m_m": round(c["depth_rp500_100m"], 2),
            "max_depth_rp100_m": round(c["depth_rp100"], 2),
            "max_depth_rp10_m": round(c["depth_rp10"], 2),
            "depth_suspect": c["depth_rp500"] > SUSPECT_DEPTH_M,
            "names": [k for k, _ in c["names"].most_common(3)],
            "bridge_names": sorted(c["bridges"]),
            "classes": [k for k, _ in c["classes"].most_common()],
            "zone_mid_lonlat": [round(c["mid"][0], 6), round(c["mid"][1], 6)],
            "call_ids": sorted({CALL["roads"] if c["mode"] == "road" else CALL["railways"],
                                CALL["grid_100m"], CALL["grid_50m"], CALL["grid_rp"]}),
            "receipt": None,
            "verified": False,
        }
        if c["mode"] == "rail":
            props["tunnel_in_zone_m"] = round(c["tunnel_m"])
            props["bridge_in_zone_m"] = round(c["bridge_m"])
        crossing_features.append({"type": "Feature", "id": cid, "properties": props,
                                  "geometry": {"type": "LineString",
                                               "coordinates": [[round(x, 7), round(y, 7)] for x, y in c["coords"]]}})

    # what joining the parts does: largest connected part as road crossings are added by rank
    def growth(mode):
        uf2 = UnionFind()
        size = {k: v for k, v in point_comp_res.items() if k != "no_road"}
        for k in size:
            uf2.find(k)
        steps = []
        for f in crossing_features:
            pr = f["properties"]
            if pr["mode"] != mode:
                continue
            uf2.union(pr["side_a"], pr["side_b"])
            agg = Counter()
            for k, v in size.items():
                agg[uf2.find(k)] += v
            steps.append({"rank": pr["rank"], "id": pr["id"], "largest_part_residents": max(agg.values())})
        return steps

    # ---- the residents outside the two halves, and why
    def adjacent_hazards(root):
        hm = Counter()
        for s in segs:
            if s["walk"] or not s["cut"]:
                continue
            if any(k in kept_keys and uf.find(k) == root for k in (s["keys"][0], s["keys"][-1])):
                hm.update(s["haz_m"])
        return hm

    parts_today = []
    for r in order[2:]:
        if today_root[r] < 1000:
            continue
        hm = adjacent_hazards(r)
        tot_m = sum(hm.values()) or 1
        parts_today.append({
            "component": label[r], "residents_today": round(today_root[r]),
            "residents_plan": round(plan_comp.get(label[r], 0)),
            "centre_lonlat": [round(today_lon[r] / today_root[r], 4), round(today_lat[r] / today_root[r], 4)],
            "touches_boundary_edge": r in edge_roots,
            "cut_by_m": {h: round(v) for h, v in hm.most_common()},
            "cut_by_share": {h: round(v / tot_m, 2) for h, v in hm.most_common()},
        })
    small = [r for r in order[2:] if today_root[r] < 1000]
    small_haz = Counter()
    for r in small:
        hm = adjacent_hazards(r)
        small_haz[max(hm, key=hm.get) if hm else ("boundary_edge" if r in edge_roots else "none")] += today_root[r]
    outside_today = safe_total - today_root[order[0]] - today_root[order[1]]

    # ---- 4. reach
    today_samples = []
    for i in range(n):
        p = num(pop[i])
        if not inside[i] or p <= 0:
            continue
        y, x = divmod(i, g.w)
        for sy in (0.25, 0.75):
            for sx in (0.25, 0.75):
                today_samples.append((g.west + (x + sx) * g.px, g.north - (y + sy) * g.px, p / 4))
    plan_s = [(lon, lat, r) for lon, lat, r, _ in plan_samples]
    rail_lines = defaultdict(list)
    for f in rails_fc:
        for pl in lines_of(f["geometry"]):
            rail_lines[f["properties"].get("class")].append(pl)
    baseline = {}
    for gname, classes in BASELINE_GROUPS.items():
        pls = [pl for cl in classes for pl in rail_lines.get(cl, [])]
        baseline[gname] = {f"{int(radius)}m": {"plan": reach(plan_s, pls, lat0, radius),
                                               "today": reach(today_samples, pls, lat0, radius)},
                           f"{int(SENSITIVITY_M)}m": {"plan": reach(plan_s, pls, lat0, SENSITIVITY_M),
                                                      "today": reach(today_samples, pls, lat0, SENSITIVITY_M)}}
    # per demand point: distance from the point to the nearest line, and its residents near a
    # line = its rounded residents x the share of its 50 m samples' residents within the radius,
    # rounded by largest remainder over the points (never above the point's residents)
    near_info = {"radius_m": radius, "max_distance_m": NEAREST_MAX_M, "groups": {}}
    for gkey, gname in NEAR_GROUPS.items():
        classes = BASELINE_GROUPS[gname]
        idx = LineIndex([pl for cl in classes for pl in rail_lines.get(cl, [])], lat0, radius)
        near = defaultdict(float)
        for (lon, lat, r, _), key in zip(plan_samples, sample_bin):
            if key in point_bins and idx.near(lon, lat):
                near[key] += r
        share_x = {k: pt["properties"]["residents"] * near.get(k, 0.0) / bins[k]["r"] for k, pt in point_bins.items()}
        near_r = largest_remainder(share_x, round(sum(share_x.values())))
        for key, pt in point_bins.items():
            pr = pt["properties"]
            assert near_r[key] <= pr["residents"], (key, near_r[key], pr["residents"])
            d = idx.distance(*pt["geometry"]["coordinates"], NEAREST_MAX_M)
            pr[f"{gkey}_distance_m"] = None if d is None else int(round(d / 10.0) * 10)
            pr[f"residents_near_{gkey}"] = near_r[key]
        near_info["groups"][gkey] = {
            "classes": sorted(classes), "baseline_group": gname,
            "residents_near_total": sum(near_r.values()),
            "city_figure": baseline[gname][f"{int(radius)}m"]["plan"]["residents_within"],
            "points_with_residents_near": sum(1 for v in near_r.values() if v > 0),
        }
    order = ["id", "system", "kind", "residents", "component", "housing_area_m2", "district_ids"]
    for pt in points:
        pr = pt["properties"]
        new_keys = [k for k in pr if k.endswith("_distance_m") or k.startswith("residents_near_")]
        pt["properties"] = {k: pr[k] for k in order + new_keys + [k for k in pr if k not in order and k not in new_keys]}
    proposals = {}
    for lf in line_files:
        proposals[lf] = coverage_function(lf, plan_s, today_samples, lat0, radius)

    # ---- receipts: read_sites checks recorded by twin_api.systems.receipts, kept while a
    # site's geometry is unchanged
    from .receipts import LEDGER, apply_ledger, load_json
    apply_ledger(points + crossing_features, load_json(LEDGER, {}))

    # ---- write outputs
    meta_common = {"plan": plan_info, "generated_by": SCRIPT, "data_version": "2026-12-02b",
                   "boundary_ref": CALL["boundary_ref"]}
    demand_fc = {
        "type": "FeatureCollection", "name": "valencia_transit_demand_points",
        **meta_common,
        "residents_total": sum(p["properties"]["residents"] for p in points),
        "method": (f"plan districts sampled every {step * M_LAT:.0f} m (centres of 50 m sub-cells of the "
                   f"100 m grid), district residents spread evenly over its samples, pooled in bins of "
                   f"{BIN_ROWS} x {BIN_COLS} grid cells and split by road part ({REFERENCE_VARIANT} of "
                   f"twin_api.network); point = centroid of the residents of one bin in one part"),
        "call_ids": sorted(set(plan_info["sources"].values()) | {CALL["roads"], CALL["railways"]}),
        "near_lines": near_info,
        "features": points,
    }
    crossings_fc = {
        "type": "FeatureCollection", "name": "valencia_transit_crossings",
        **meta_common,
        "method": ("shortest way (max 3 km) over cut road segments or along railways between two populated "
                   "road parts; length in zone = river and coast from the 50 m grid, other zones from the "
                   "100 m grid, any share above 0; depth = deepest river flood cell on the way (RP500 50 m, "
                   "RP500, RP100 and RP10 100 m, on river-zone samples); catchment = plan residents of each "
                   "part whose nearest crossing end on their side (same mode and pair) is this one; linked = the "
                   "smaller of the two catchments; rank = linked residents per metre in zone"),
        "depth_unit": "m (cell mean of JRC GloFAS v2.1 flood depth)",
        "connectivity_by_rank": {"road": growth("road"), "rail": growth("rail")},
        "call_ids": sorted({CALL["roads"], CALL["railways"], CALL["grid_100m"], CALL["grid_50m"], CALL["grid_rp"]}),
        "features": crossing_features,
    }
    comps_plan = {k: round(v) for k, v in sorted(plan_comp.items(), key=lambda kv: -kv[1])}
    coverage = {
        **meta_common,
        "radius_m": radius, "sensitivity_radius_m": SENSITIVITY_M,
        "residents_plan": plan_total,
        "residents_today": round(sum(s[2] for s in today_samples)),
        "distance_to": "line (no station layer in the toolkit): an upper bound for access",
        "baseline_railways": {"source": FILES["railways"], "call_id": CALL["railways"],
                              "classes": {RAIL_TYPE.get(k, k): len(v) for k, v in rail_lines.items()},
                              "groups": baseline},
        "proposals": proposals,
        "network": {
            "reference_variant": REFERENCE_VARIANT, "reference_file": REFERENCE,
            "reference_reproduced": {"north_or_largest": got[0], "second": got[1],
                                     "without_road": got[2], "safe_residents": got[3]},
            "today_outside_two_halves": round(outside_today),
            "today_outside_two_halves_share": round(outside_today / safe_total, 4),
            "today_without_road": round(today_no_road),
            "today_outside_two_halves_with_footways": outside_with_paths,
            "today_outside_two_halves_with_footways_source": f"{REFERENCE} all_ways_bridge_at_0.5: "
                                                             "safe - largest - second",
            "today_parts_1000_plus": parts_today,
            "today_small_parts": {"count": len(small), "residents": round(sum(today_root[r] for r in small)),
                                  "residents_by_main_cut": {k: round(v) for k, v in small_haz.most_common()}},
            "plan_residents_by_component_samples": comps_plan,
            "plan_residents_by_component_points": dict(point_comp_res.most_common()),
        },
    }
    numbers, summary = build_numbers(coverage, crossing_features, points, plan_info, radius)
    coverage = {"summary": summary, **coverage}
    for k in ("demand", "crossings", "coverage", "numbers"):
        (ROOT / OUT[k]).parent.mkdir(parents=True, exist_ok=True)
    json.dump(demand_fc, open(ROOT / OUT["demand"], "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    json.dump(crossings_fc, open(ROOT / OUT["crossings"], "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    json.dump(coverage, open(ROOT / OUT["coverage"], "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    # keep the entries of twin_api.systems.transit_events, which writes to the same fragment
    numbers = merge_fragment(ROOT / OUT["numbers"], numbers["numbers"],
                             keep=lambda n: n["id"].startswith(OTHER_WRITER_PREFIXES))
    json.dump(numbers, open(ROOT / OUT["numbers"], "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    write_doc(coverage, crossing_features, crossings_fc, points, plan_info, radius)

    print(f"read plan {plan_info['version']} (sha256 {plan_info['sha256'][:16]}) from {plan_info['file']}: "
          f"{plan_info['districts']} districts, {plan_total} residents")
    print(f"network reproduces {REFERENCE_VARIANT}: {got}")
    print(f"{len(points)} demand points, {len(crossing_features)} crossings "
          f"({sum(1 for f in crossing_features if f['properties']['mode'] == 'road')} road, "
          f"{sum(1 for f in crossing_features if f['properties']['mode'] == 'rail')} rail)")
    m = baseline["metro_and_tram"][f"{int(radius)}m"]
    print(f"metro and tram within {int(radius)} m: plan {m['plan']['share']}, today {m['today']['share']}")
    for lf, r in proposals.items():
        print(f"{lf}: plan {r['plan']['share']}, today {r['today']['share']} within {int(radius)} m")
    return 0


# ---------------------------------------------------------------- registry and doc

def build_numbers(cov, crossings, points, plan_info, radius):
    """Registry fragment for data/numbers.d/transit.json (format of backend/twin_api/register.py)
    and the summary block it points into (transit_coverage.json, key summary)."""
    net = cov["network"]
    pc = net["plan_residents_by_component_points"]
    plan_cids = sorted(set(plan_info["sources"].values()))
    plan_file = plan_info["file"]
    net_cids = [CALL["grid_100m"], CALL["roads"]]
    net_inputs = [FILES["grid_100m"], FILES["roads"], REFERENCE]
    xc = [CALL["roads"], CALL["railways"], CALL["grid_100m"], CALL["grid_50m"], CALL["grid_rp"]]
    x_inputs = [FILES["roads"], FILES["railways"], FILES["grid_100m"], FILES["grid_50m"], FILES["grid_rp"]]
    summary, nums = {}, []

    def add(subject, measure, value, unit, text, call_ids, inputs, formula, note=""):
        key = f"{subject}_{measure}"
        summary[key] = value
        cids = sorted(set(call_ids))
        nums.append({
            "id": f"valencia.transit.{subject}.{measure}",
            "value": value, "unit": unit, "text": text,
            "source": {"kind": "script", "script": SCRIPT, "command": COMMAND,
                       "inputs": sorted(set(inputs)), "call_ids": cids, "step": formula,
                       "output": OUT["coverage"], "path": f"summary.{key}"},
            "data_version": "2026-12-02b",
            "call_ids": cids,
            "formula": formula,
            "note": (note + " " if note else "") + f"Plan {plan_info['version']}, sha256 {plan_info['sha256'][:16]}.",
        })

    add("plan", "residents", cov["residents_plan"], "residents",
        "Residents in the housing districts of the plan that the transit script read.",
        plan_cids, [plan_file], "sum of residents over the plan districts")
    add("demand_points", "count", len(points), "count",
        "Demand points that the transit script hands to the network model, one per bin of about 400 m and road part.",
        plan_cids + [CALL["roads"]], [plan_file, FILES["roads"]],
        f"bins of {BIN_ROWS} x {BIN_COLS} cells of the 100 m grid, split by road part, holding plan residents")
    ref = net["reference_reproduced"]
    add("today_north", "residents", ref["north_or_largest"], "residents",
        "Residents on safe cells today in the north half of the road network once segments in counted zones are cut.",
        net_cids, net_inputs, f"{REFERENCE_VARIANT} rebuilt from twin_api.network",
        f"Equals largest_part_residents of {REFERENCE_VARIANT} in {REFERENCE}.")
    add("today_south", "residents", ref["second"], "residents",
        "Residents on safe cells today in the south half of the road network once segments in counted zones are cut.",
        net_cids, net_inputs, f"{REFERENCE_VARIANT} rebuilt from twin_api.network",
        f"Equals second_part_residents of {REFERENCE_VARIANT} in {REFERENCE}.")
    add("today_outside_halves", "residents", net["today_outside_two_halves"], "residents",
        "Residents on safe cells today who are in neither half of the cut road network.",
        net_cids, net_inputs, "safe residents - north - south")
    add("today_outside_halves", "share", net["today_outside_two_halves_share"], "share",
        "Share of the residents on safe cells today who are in neither half of the cut road network.",
        net_cids, net_inputs, "(safe residents - north - south) / safe residents")
    add("today_outside_halves_with_footways", "residents", net["today_outside_two_halves_with_footways"],
        "residents",
        "Residents on safe cells today in neither half when footways, paths, steps, cycleways, pedestrian ways and tracks stay in the network.",
        net_cids, net_inputs, "safe - largest - second of all_ways_bridge_at_0.5", f"Read from {REFERENCE}.")
    add("today_without_road", "residents", net["today_without_road"], "residents",
        "Residents on safe cells today with no kept road segment in their 100 m cell or a neighbouring cell.",
        net_cids, net_inputs, "rule of twin_api.network: kept road in the cell or one of its 8 neighbours")
    for comp in ("north", "south"):
        add(f"plan_{comp}", "residents", pc.get(comp, 0), "residents",
            f"Residents of the plan in the {comp} half of the cut road network, summed over the demand points.",
            plan_cids + net_cids, [plan_file] + net_inputs, "sum of demand point residents with that component")
    add("plan_outside_halves", "residents", sum(v for k, v in pc.items() if k not in ("north", "south")),
        "residents", "Residents of the plan in neither half of the cut road network.",
        plan_cids + net_cids, [plan_file] + net_inputs, "plan total - plan north - plan south")
    add("plan_without_road", "residents", pc.get("no_road", 0), "residents",
        "Residents of the plan with no kept road segment in their 100 m cell or a neighbouring cell.",
        plan_cids + net_cids, [plan_file] + net_inputs, "sum of demand point residents with component no_road")
    road = [f["properties"] for f in crossings if f["properties"]["mode"] == "road"]
    rail = [f["properties"] for f in crossings if f["properties"]["mode"] == "rail"]
    ns_road = [q for q in road if q["crosses_river_zone"] and {q["side_a"], q["side_b"]} == {"north", "south"}]
    ns_rail = [q for q in rail if q["crosses_river_zone"] and {q["side_a"], q["side_b"]} == {"north", "south"}]
    add("crossings_road", "count", len(road), "count",
        "Road crossing candidates between two populated parts of the cut road network.",
        xc + plan_cids, x_inputs + [plan_file], "deduplicated shortest ways over cut road segments")
    add("crossings_rail", "count", len(rail), "count",
        "Railway crossing candidates between two populated parts of the cut road network.",
        xc + plan_cids, x_inputs + [plan_file], "deduplicated shortest ways along railways")
    add("crossings_north_south_road", "count", len(ns_road), "count",
        "Road crossing candidates that join the north and south halves over the river zone.",
        xc + plan_cids, x_inputs + [plan_file], "road candidates between north and south with length in flood_river above 0")
    add("crossings_north_south_rail", "count", len(ns_rail), "count",
        "Railway crossing candidates that join the north and south halves over the river zone.",
        xc + plan_cids, x_inputs + [plan_file], "rail candidates between north and south with length in flood_river above 0")
    if ns_road:
        best = ns_road[0]
        name = (best["bridge_names"] or best["names"] or [best["id"]])[0]
        add("best_crossing", "length_in_zone_m", best["length_in_zone_m"], "m",
            f"Length in a counted zone of the top-ranked north-south road crossing, {name} ({best['id']}).",
            xc, x_inputs, "sum of 25 m samples in a zone cell (river and coast 50 m, other zones 100 m)")
        add("best_crossing", "max_depth_rp500_m", best["max_depth_rp500_m"], "m",
            f"Deepest 1-in-500-year river flood depth on the 50 m cells that {name} ({best['id']}) crosses.",
            [CALL["grid_50m"]], [FILES["grid_50m"]], "max of flood_river over the 50 m river-zone cells on the crossing")
        add("best_crossing", "residents_linked", best["residents_linked"], "residents",
            f"Smaller of the two plan-resident catchments of {name} ({best['id']}), counting per side the residents "
            "whose nearest north-south road crossing end it is.",
            plan_cids + xc, [plan_file] + x_inputs, "min(catchment north, catchment south), straight-line distance")
        add("north_south_road_crossings", "min_max_depth_rp500_m", min(q["max_depth_rp500_m"] for q in ns_road), "m",
            "Smallest maximum 1-in-500-year river flood depth among the north-south road crossing candidates.",
            [CALL["grid_50m"]] + xc, x_inputs, "min over north-south road crossings of max flood_river (50 m)")
        add("plan_halves_joined", "residents", pc.get("north", 0) + pc.get("south", 0), "residents",
            "Residents of the plan in one connected road network once any one north-south crossing is hardened.",
            plan_cids + xc, [plan_file] + x_inputs, "plan north + plan south")
        add("plan_halves_joined", "share",
            round((pc.get("north", 0) + pc.get("south", 0)) / cov["residents_plan"], 4), "share",
            "Share of the plan residents in one connected road network once any one north-south crossing is hardened.",
            plan_cids + xc, [plan_file] + x_inputs, "(plan north + plan south) / plan total")
    for gname, label in (("metro_and_tram", "a metro or tram line"),
                         ("metro_tram_rail", "a metro, tram or standard-gauge railway line")):
        for who in ("plan", "today"):
            r = cov["baseline_railways"]["groups"][gname][f"{int(radius)}m"][who]
            whose = "Residents of the plan" if who == "plan" else "Residents today"
            add(f"{gname}_{int(radius)}m", f"{who}_share", r["share"], "share",
                f"Share of {whose.lower()} who live within {int(radius)} m of {label} in today's railway data.",
                (plan_cids if who == "plan" else [CALL["grid_100m"]]) + [CALL["railways"]],
                ([plan_file] if who == "plan" else [FILES["grid_100m"]]) + [FILES["railways"]],
                "residents of 50 m samples within the radius of a line / all residents",
                "Distance to the line, not to stations, so an upper bound for access.")
    for lf, r in cov["proposals"].items():
        stem = "".join(ch if ch.isalnum() else "_" for ch in Path(lf).stem.lower())
        add(f"lines_{stem}_{int(radius)}m", "plan_share", r["plan"]["share"], "share",
            f"Share of the plan residents who live within {int(radius)} m of a line in {lf}.",
            plan_cids, [plan_file, lf], "residents of 50 m samples within the radius of a line / all residents")
    return {"area": "transit", "numbers": nums}, summary


def write_doc(cov, crossings, cfc, points, plan_info, radius):
    path = ROOT / OUT["doc"]
    text = path.read_text(encoding="utf-8") if path.exists() else f"# Transit\n\n{DOC_BEGIN}\n{DOC_END}\n"
    if DOC_BEGIN not in text or DOC_END not in text:
        text += f"\n{DOC_BEGIN}\n{DOC_END}\n"
    net = cov["network"]
    ref = net["reference_reproduced"]
    pc = net["plan_residents_by_component_points"]
    L = [DOC_BEGIN, "",
         f"Plan read: `{plan_info['file']}`, version `{plan_info['version']}`, sha256 `{plan_info['sha256'][:16]}`, "
         f"{plan_info['districts']} districts, {cov['residents_plan']:,} residents. "
         f"Rebuild: `{COMMAND}`.", "",
         "### Network halves", "",
         "| | today (safe cells) | plan |", "|---|---:|---:|",
         f"| north | {ref['north_or_largest']:,} | {pc.get('north', 0):,} |",
         f"| south | {ref['second']:,} | {pc.get('south', 0):,} |",
         f"| neither half | {net['today_outside_two_halves']:,} ({net['today_outside_two_halves_share']:.1%}) | "
         f"{sum(v for k, v in pc.items() if k not in ('north', 'south')):,} |",
         f"| of which no road nearby | {net['today_without_road']:,} | {pc.get('no_road', 0):,} |", "",
         "Parts with 1,000 or more residents today besides the two halves, and the zones on the cut road "
         "segments that touch them (metres of cut segment in cells where that zone's share is at least 0.5):", "",
         "| part | centre (lon, lat) | residents today | plan | cut by |", "|---|---|---:|---:|---|"]
    for p in net["today_parts_1000_plus"]:
        cut = ", ".join(f"{h} {s:.0%}" for h, s in list(p["cut_by_share"].items())[:3]) or "no zone"
        if p["touches_boundary_edge"]:
            cut += "; reaches the city boundary"
        L.append(f"| {p['component']} | {p['centre_lonlat'][0]}, {p['centre_lonlat'][1]} | "
                 f"{p['residents_today']:,} | {p['residents_plan']:,} | {cut} |")
    L += ["", f"With footways, paths, steps, cycleways, pedestrian ways and tracks kept (variant "
              f"all_ways_bridge_at_0.5 in `{REFERENCE}`), {net['today_outside_two_halves_with_footways']:,} of "
              f"today's safe residents are in neither half."]
    sp = net["today_small_parts"]
    L += ["", f"Smaller parts today: {sp['count']} with {sp['residents']:,} residents; by the zone with the most "
              "metres on the cut segments that touch them: "
              + ", ".join(f"{k} {v:,}" for k, v in sp["residents_by_main_cut"].items()) + ".", "",
          "### North-south crossings over the river zone, ranked by linked residents per metre in a zone", "",
          "| rank | id | mode | names | in zone m | max depth RP500 50 m | RP500 / RP100 / RP10 100 m | catchment N / S | linked per m |",
          "|---:|---|---|---|---:|---:|---|---|---:|"]
    ns = [f["properties"] for f in crossings
          if {f["properties"]["side_a"], f["properties"]["side_b"]} == {"north", "south"}]
    for p in ns:
        ca = p["residents_catchment_a"] if p["side_a"] == "north" else p["residents_catchment_b"]
        cb = p["residents_catchment_b"] if p["side_a"] == "north" else p["residents_catchment_a"]
        extra = ""
        if p["mode"] == "rail":
            extra = f" ({', '.join(p['classes'])}; tunnel {p['tunnel_in_zone_m']} m)"
        L.append(f"| {p['rank']} | `{p['id']}` | {p['mode']}{extra} | "
                 f"{'; '.join(p['names'][:2]) or 'no name'} | {p['length_in_zone_m']:,} | {p['max_depth_rp500_m']} | "
                 f"{p['max_depth_rp500_100m_m']} / {p['max_depth_rp100_m']} / {p['max_depth_rp10_m']} | "
                 f"{ca:,} / {cb:,} | {p['benefit_residents_per_m']} |")
    others = [f["properties"] for f in crossings if f["properties"] not in ns]
    by_pair = Counter((p["mode"], p["side_a"] if p["side_a"] in ("north", "south") else p["side_b"]
                       if p["side_b"] in ("north", "south") else "parts") for p in others)
    L += ["", f"Besides these, `{OUT['crossings']}` holds {len(others)} crossings to or between the smaller "
              "parts: " + ", ".join(f"{v} {m} to {side}" for (m, side), v in sorted(by_pair.items())) + "."]
    steps = cfc["connectivity_by_rank"]["road"]
    if steps:
        L += ["", f"Largest connected part once road crossings are hardened in rank order: "
                  + ", ".join(f"{s['rank']}: {s['largest_part_residents']:,}" for s in steps[:6]) + "."]
    L += ["", f"### Reach: residents within {int(radius)} m of a line", "",
          "Track km sums every line feature inside the boundary, so parallel tracks count more than once.", "",
          f"| lines | track km | plan {int(radius)} m | today {int(radius)} m | plan {int(SENSITIVITY_M)} m | today {int(SENSITIVITY_M)} m |",
          "|---|---:|---:|---:|---:|---:|"]
    for gname, r in cov["baseline_railways"]["groups"].items():
        a, b = r[f"{int(radius)}m"], r[f"{int(SENSITIVITY_M)}m"]
        L.append(f"| {gname.replace('_', ' ')} (today's railways) | {a['plan']['line_km']} | "
                 f"{a['plan']['share']:.1%} | {a['today']['share']:.1%} | {b['plan']['share']:.1%} | {b['today']['share']:.1%} |")
    for lf, r in cov["proposals"].items():
        L.append(f"| `{lf}` | {r['plan']['line_km']} | {r['plan']['share']:.1%} | {r['today']['share']:.1%} | not run | not run |")
    far = sorted(((pt["properties"]["residents"] - pt["properties"]["residents_near_metro_tram"], pt["properties"])
                  for pt in points), key=lambda t: (-t[0], t[1]["id"]))
    far_total = sum(v for v, _ in far)
    far_points = [pr for v, pr in far if v > 0 and pr["residents_near_metro_tram"] == 0]
    L += ["", f"Per demand point (`metro_tram_distance_m`, `residents_near_metro_tram`): {far_total:,} plan residents "
              f"have no metro or tram line within {int(radius)} m. {len(far_points)} points have none of their "
              f"residents near such a line; together they hold {sum(pr['residents'] for pr in far_points):,} residents. "
              "The ten points with the most residents beyond the radius:", "",
          "| point | road part | residents | of them beyond the radius | distance of the point to metro or tram (m) |",
          "|---|---|---:|---:|---:|"]
    for v, pr in far[:10]:
        d = pr["metro_tram_distance_m"]
        L.append(f"| `{pr['id']}` | {pr['component']} | {pr['residents']:,} | {v:,} | {'over 20 km' if d is None else f'{d:,}'} |")
    L += ["", DOC_END]
    pre, rest = text.split(DOC_BEGIN, 1)
    post = rest.split(DOC_END, 1)[1]
    path.write_text(pre + "\n".join(L) + post, encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
