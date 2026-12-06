"""Shelters and routes out on safe ground for Valencia (Smart: shelters).

The brief asks for shelters and routes out on safe ground, close to the
people who need them; every site names the numbers that place it.

Inputs (paths and call_ids in systems/shelters_config.json):
- plan/districts.geojson: declared residents per district after the move.
- plan/freed_land.geojson: freed land. Nobody lives there; its parks are visited.
- 100 m grid (export_grid 6b9539797ece4388): population, built_surface and
  the counted zone bands.
- 50 m grid (export_grid b208de52e1b9ee72): flood_coast, flood_river:in_zone
  and elevation.
- streets (export_features b0896891eb575025) and buildings (export_features
  1c93ea29099c3ea4), both Overture 2026-11-18.0.

Method:
1. Safe ground. A point is on safe ground when its 100 m cell lies inside the
   city and every counted zone band is 0 (river, coast, liquefaction,
   landslide, wildfire), and its 50 m cell has flood_coast and
   flood_river:in_zone at 0. Heat and quake shaking are city-wide and not
   counted.
2. Walk graph. Every street except the classes in walk_exclude_classes, split
   at its vertices. An edge is safe when points every sample_step_m along it
   lie on safe ground. Residents walk on safe edges only.
3. Residents. Each district's declared residents are spread over its 100 m
   cells: residents_today in proportion to today's population of the cell,
   residents_moved_in in proportion to its built surface (without these two
   fields, all residents by built surface), rounded to whole people per
   cell that add up to the district total. A cell's residents start at the
   cell centre and join the street at the nearest safe street node of up to
   snap_k street components within snap_max_m; the straight line to the node
   must stay on safe 100 m cells and counts in the walk. A site within
   snap_max_m in a straight line over safe cells is reached directly.
4. Candidate sites. In every safe 100 m cell away from the city edge, the
   existing building with the most floor area (footprint x floors) whose
   footprint, widened by site_margin_m, lies on safe ground in both grids.
   Floors come from num_floors, else height_m / metres_per_floor, else 1.
5. Selection. Greedy cover: take the candidate that brings the most residents
   not yet within walk_limit_m, until no candidate adds anyone; then drop
   sites whose residents all have another site within the limit.
6. Catchments. Every cell goes to its nearest site by walk on safe streets.
   Capacity = residents of the catchment x design_share (persons); floor
   area = capacity x m2_per_person (source cited in the config).
7. Routes. For every district, the walk from its most populated cell to its
   site. For every park on freed land in a flood zone (park_exit_hazards),
   the shortest walk from the park to safe ground from which safe streets
   lead on to a shelter, starting at the park's
   street node farthest from safety (all walkable streets are allowed there,
   the park lies in the zone), the same from the node nearest the park
   centre, and the onward walk on safe streets to the nearest site.

Outputs: systems/shelters.geojson (sites), systems/shelter_buildings.geojson
(their footprints), systems/shelter_routes.geojson, systems/shelters_meta.json
and the register fragment data/numbers.d/shelters.json. Receipts from
read_sites (backend/twin_api/systems/shelter_receipts.py) are merged from
systems/shelter_receipts.json when present, keyed by the site position.

Usage: uv run python -m twin_api.systems.shelters (from backend/) [--config FILE] [--limit M]
       [--districts FILE] [--freed-land FILE] [--sensitivity] [--dry-run]
Standard library only.
"""
from __future__ import annotations

import argparse
import hashlib
import heapq
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

from ..grid import COMPARED, num, read_grid

from ..paths import REPO_ROOT as ROOT
CITY = "valencia"
AREA = "shelters"
INF = float("inf")
HAZARD_NAME = {"flood_river:in_zone": "flood_river", "flood_coast": "flood_coast",
               "liquefaction:in_zone": "liquefaction", "landslide:in_zone": "landslide",
               "wildfire:in_zone": "wildfire"}


def load_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def write_json(path, obj, indent=1):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, indent=indent, ensure_ascii=False)
        fh.write("\n")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------- geometry

class Metric:
    """Metres per degree at one latitude (good to well under 1 % city-wide)."""

    def __init__(self, lat0):
        p = math.radians(lat0)
        self.kx = 111412.84 * math.cos(p) - 93.5 * math.cos(3 * p) + 0.118 * math.cos(5 * p)
        self.ky = 111132.92 - 559.82 * math.cos(2 * p) + 1.175 * math.cos(4 * p)

    def d(self, a, b):
        return math.hypot((a[0] - b[0]) * self.kx, (a[1] - b[1]) * self.ky)


def polygons(geom):
    if not geom:
        return []
    if geom.get("type") == "Polygon":
        return [geom["coordinates"]]
    if geom.get("type") == "MultiPolygon":
        return geom["coordinates"]
    return []


def point_in_ring(x, y, ring):
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def ring_area_centroid(ring, metric):
    x0, y0 = ring[0][0], ring[0][1]
    pts = [((p[0] - x0) * metric.kx, (p[1] - y0) * metric.ky) for p in ring]
    a = cx = cy = 0.0
    for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]):
        cr = x1 * y2 - x2 * y1
        a += cr
        cx += (x1 + x2) * cr
        cy += (y1 + y2) * cr
    a *= 0.5
    if abs(a) < 1e-9:
        return 0.0, x0, y0
    return abs(a), x0 + cx / (6 * a) / metric.kx, y0 + cy / (6 * a) / metric.ky


def interior_point(ring, cx, cy):
    """The centroid if it lies inside the ring, else the middle of the widest
    inside stretch of the horizontal line through it."""
    if point_in_ring(cx, cy, ring):
        return cx, cy
    xs = []
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > cy) != (yj > cy):
            xs.append((xj - xi) * (cy - yi) / (yj - yi) + xi)
        j = i
    xs.sort()
    best = None
    for a, b in zip(xs[0::2], xs[1::2]):
        if best is None or b - a > best[1] - best[0]:
            best = (a, b)
    if best is None:
        return ring[0][0], ring[0][1]
    return (best[0] + best[1]) / 2, cy


# ---------------------------------------------------------------- grids

class Grid:
    def __init__(self, path):
        names, bands, meta = read_grid(str(path))
        self.col = {n: i for i, n in enumerate(names)}
        self.bands = bands
        self.w, self.h = meta["width"], meta["height"]
        self.px, self.west, self.north = meta["pixel_deg"], meta["west"], meta["north"]

    def band(self, name):
        return self.bands[self.col[name]]

    def index(self, lon, lat):
        c = math.floor((lon - self.west) / self.px)
        r = math.floor((self.north - lat) / self.px)
        if 0 <= c < self.w and 0 <= r < self.h:
            return r * self.w + c
        return None

    def centre(self, i):
        r, c = divmod(i, self.w)
        return self.west + (c + 0.5) * self.px, self.north - (r + 0.5) * self.px

    def cells(self, x0, y0, x1, y1, clamp=False):
        """Cells overlapping a lon/lat box. None if the box leaves the grid
        (unless clamp)."""
        c0 = math.floor((x0 - self.west) / self.px)
        c1 = math.floor((x1 - self.west) / self.px)
        r0 = math.floor((self.north - y1) / self.px)
        r1 = math.floor((self.north - y0) / self.px)
        if clamp:
            c0, r0 = max(c0, 0), max(r0, 0)
            c1, r1 = min(c1, self.w - 1), min(r1, self.h - 1)
        elif c0 < 0 or r0 < 0 or c1 >= self.w or r1 >= self.h:
            return None
        return [r * self.w + c for r in range(r0, r1 + 1) for c in range(c0, c1 + 1)]


class Ground:
    """Safe ground from the 100 m and 50 m grids."""

    def __init__(self, g100, g50):
        self.g100, self.g50 = g100, g50
        n = g100.w * g100.h
        pop = g100.band("population")
        self.inside = [not math.isnan(v) for v in pop]
        self.counted = [h for h in COMPARED if h in g100.col]
        zb = [g100.band(h) for h in self.counted]
        self.zone100 = [max(num(b[i]) for b in zb) for i in range(n)]
        self.safe100 = [self.inside[i] and self.zone100[i] == 0 for i in range(n)]
        w, h = g100.w, g100.h

        def is_edge(i):  # same rule as build_plan.py
            y, x = divmod(i, w)
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    yy, xx = y + dy, x + dx
                    if not (0 <= yy < h and 0 <= xx < w) or not self.inside[yy * w + xx]:
                        return True
            return False

        self.edge = [self.inside[i] and is_edge(i) for i in range(n)]
        dry = [g100.band(h) for h in self.counted if h not in ("flood_river:in_zone", "flood_coast")]
        self.safe100_dry = [self.inside[i] and max([num(b[i]) for b in dry] or [0]) == 0 for i in range(n)]
        self.street_rule = "both_grids"
        self.elev = g50.band("elevation")
        fc, fr = g50.band("flood_coast"), g50.band("flood_river:in_zone")
        m = g50.w * g50.h
        self.inside50 = [not math.isnan(self.elev[j]) for j in range(m)]
        self.safe50 = [self.inside50[j] and num(fc[j]) == 0 and num(fr[j]) == 0 for j in range(m)]

    def point(self, lon, lat):
        i = self.g100.index(lon, lat)
        if i is None or not self.safe100[i]:
            return False
        j = self.g50.index(lon, lat)
        return j is not None and self.safe50[j]

    def walk_point(self, lon, lat):
        """Safe ground for walking. "both_grids": as point(). "flood_from_50m":
        river and coast from the 50 m grid only, the other hazards from the
        100 m grid (the rule of the network model)."""
        if self.street_rule == "both_grids":
            return self.point(lon, lat)
        i = self.g100.index(lon, lat)
        if i is None or not self.safe100_dry[i]:
            return False
        j = self.g50.index(lon, lat)
        return j is not None and self.safe50[j]

    def box(self, x0, y0, x1, y1):
        a = self.g100.cells(x0, y0, x1, y1)
        b = self.g50.cells(x0, y0, x1, y1)
        if a is None or b is None:
            return False
        return all(self.safe100[i] for i in a) and all(self.safe50[j] for j in b)

    def box_shares(self, x0, y0, x1, y1):
        """Largest zone share per counted hazard over the box, both grids."""
        out = {}
        a = self.g100.cells(x0, y0, x1, y1, clamp=True)
        for hz in self.counted:
            band = self.g100.band(hz)
            out[HAZARD_NAME[hz]] = max(num(band[i]) for i in a)
        b = self.g50.cells(x0, y0, x1, y1, clamp=True)
        fc, fr = self.g50.band("flood_coast"), self.g50.band("flood_river:in_zone")
        out["flood_coast"] = max(out.get("flood_coast", 0), max(num(fc[j]) for j in b))
        out["flood_river"] = max(out.get("flood_river", 0), max(num(fr[j]) for j in b))
        return out


def raster_cells(geom, grid):
    cells = set()
    for poly in polygons(geom):
        outer = poly[0]
        xs = [p[0] for p in outer]
        ys = [p[1] for p in outer]
        for i in grid.cells(min(xs), min(ys), max(xs), max(ys), clamp=True):
            x, y = grid.centre(i)
            if point_in_ring(x, y, outer) and not any(point_in_ring(x, y, hole) for hole in poly[1:]):
                cells.add(i)
    return cells


# ---------------------------------------------------------------- walk graph

class Graph:
    def __init__(self):
        self.key = {}
        self.lon, self.lat = [], []
        self.adj_all, self.adj_safe = [], []
        self.safe_node = []

    def node(self, lon, lat):
        k = (round(lon * 1e7), round(lat * 1e7))
        i = self.key.get(k)
        if i is None:
            i = len(self.lon)
            self.key[k] = i
            self.lon.append(lon)
            self.lat.append(lat)
            self.adj_all.append([])
            self.adj_safe.append([])
        return i

    def xy(self, i):
        return (self.lon[i], self.lat[i])


def build_graph(roads, exclude, ground, metric, step):
    g = Graph()
    g.road_pairs = defaultdict(list)
    g.name_of = {}
    st = Counter()
    km = Counter()
    for f in roads:
        cls = (f.get("properties") or {}).get("class")
        rid = (f.get("properties") or {}).get("id")
        rname = (f.get("properties") or {}).get("name")
        geom = f.get("geometry") or {}
        if geom.get("type") == "LineString":
            lines = [geom["coordinates"]]
        elif geom.get("type") == "MultiLineString":
            lines = geom["coordinates"]
        else:
            continue
        if cls in exclude:
            st["segments_excluded"] += 1
            continue
        st["segments_used"] += 1
        for line in lines:
            prev = None
            for pt in line:
                n = g.node(pt[0], pt[1])
                if rname and n not in g.name_of:
                    g.name_of[n] = rname
                if prev is not None and n != prev:
                    a, b = g.xy(prev), g.xy(n)
                    w = metric.d(a, b)
                    k = max(1, math.ceil(w / step))
                    safe = all(ground.walk_point(a[0] + (b[0] - a[0]) * t / k, a[1] + (b[1] - a[1]) * t / k)
                               for t in range(k + 1))
                    g.adj_all[prev].append((n, w))
                    g.adj_all[n].append((prev, w))
                    g.road_pairs[rid].append((min(prev, n), max(prev, n)))
                    st["edges"] += 1
                    km["walkable"] += w / 1000
                    if safe:
                        g.adj_safe[prev].append((n, w))
                        g.adj_safe[n].append((prev, w))
                        st["edges_safe"] += 1
                        km["safe"] += w / 1000
                prev = n
    g.safe_node = [bool(g.adj_safe[i]) and ground.walk_point(g.lon[i], g.lat[i]) for i in range(len(g.lon))]
    stats = dict(st)
    stats["nodes"] = len(g.lon)
    stats["nodes_safe"] = sum(g.safe_node)
    stats["walkable_km"] = round(km["walkable"], 1)
    stats["safe_km"] = round(km["safe"], 1)
    return g, stats


def components(adj, nodes):
    comp = [-1] * len(adj)
    sizes = []
    for s in nodes:
        if comp[s] != -1:
            continue
        cid = len(sizes)
        comp[s] = cid
        stack, n = [s], 0
        while stack:
            u = stack.pop()
            n += 1
            for v, _ in adj[u]:
                if comp[v] == -1:
                    comp[v] = cid
                    stack.append(v)
        sizes.append(n)
    return comp, sizes


class NodeIndex:
    def __init__(self, g, metric, nodes, cell_m=50.0):
        self.g, self.m, self.cs = g, metric, cell_m
        self.buckets = defaultdict(list)
        for i in nodes:
            self.buckets[self.key(g.lon[i], g.lat[i])].append(i)

    def key(self, lon, lat):
        return (math.floor(lon * self.m.kx / self.cs), math.floor(lat * self.m.ky / self.cs))

    def near(self, lon, lat, k, rmax):
        kx, ky = self.key(lon, lat)
        r = math.ceil(rmax / self.cs)
        out = []
        for dx in range(-r, r + 1):
            for dy in range(-r, r + 1):
                for i in self.buckets.get((kx + dx, ky + dy), ()):
                    d = self.m.d((lon, lat), self.g.xy(i))
                    if d <= rmax:
                        out.append((d, i))
        out.sort()
        return out[:k]


class Snapper:
    """Where a home or a site joins the safe streets: the nearest safe node
    of each street component within snap_max_m, at most snap_k of them, and
    only when the straight line to it stays on safe 100 m cells."""

    def __init__(self, g, metric, ground, comp, cfg):
        self.g, self.m, self.ground, self.comp = g, metric, ground, comp
        self.k, self.rmax, self.step = cfg["snap_k"], cfg["snap_max_m"], cfg["sample_step_m"]
        self.idx = NodeIndex(g, metric, [i for i, s in enumerate(g.safe_node) if s])

    def line_safe(self, a, b, d):
        k = max(1, math.ceil(d / self.step))
        g100, safe = self.ground.g100, self.ground.safe100
        for t in range(k + 1):
            i = g100.index(a[0] + (b[0] - a[0]) * t / k, a[1] + (b[1] - a[1]) * t / k)
            if i is None or not safe[i]:
                return False
        return True

    def __call__(self, lon, lat):
        seen, out = set(), []
        for d, n in self.idx.near(lon, lat, 10 ** 6, self.rmax):
            c = self.comp[n]
            if c in seen or not self.line_safe((lon, lat), self.g.xy(n), d):
                continue
            seen.add(c)
            out.append((d, n))
            if len(out) >= self.k:
                break
        return out


def bounded_dijkstra(adj, seeds, limit):
    dist = {}
    heap = []
    for n, d0 in seeds:
        if d0 <= limit and d0 < dist.get(n, INF):
            dist[n] = d0
            heap.append((d0, n))
    heapq.heapify(heap)
    while heap:
        d, u = heapq.heappop(heap)
        if d > dist[u]:
            continue
        for v, w in adj[u]:
            nd = d + w
            if nd <= limit and nd < dist.get(v, INF):
                dist[v] = nd
                heapq.heappush(heap, (nd, v))
    return dist


def multi_source(adj, seeds):
    """seeds: (node, start distance, label). Returns dist, label, pred."""
    n = len(adj)
    dist, label, pred = [INF] * n, [-1] * n, [-1] * n
    heap = []
    for node, d0, lab in seeds:
        if d0 < dist[node]:
            dist[node], label[node], pred[node] = d0, lab, -1
            heap.append((d0, node))
    heapq.heapify(heap)
    while heap:
        d, u = heapq.heappop(heap)
        if d > dist[u]:
            continue
        for v, w in adj[u]:
            nd = d + w
            if nd < dist[v]:
                dist[v], label[v], pred[v] = nd, label[u], u
                heapq.heappush(heap, (nd, v))
    return dist, label, pred


def walk_back(pred, node):
    out = [node]
    while pred[out[-1]] != -1:
        out.append(pred[out[-1]])
    return out


# ---------------------------------------------------------------- plan inputs

def spread_residents(districts, g100):
    pop, built = g100.band("population"), g100.band("built_surface")
    res = defaultdict(float)
    cell_district = {}
    info = []
    warnings = []
    for f in districts:
        p = f.get("properties") or {}
        did = p.get("id") or f.get("id")
        cells = sorted(raster_cells(f.get("geometry"), g100))
        total = p.get("residents") or 0
        if not cells:
            warnings.append(f"district {did}: no grid cell found")
            continue
        if p.get("cells") is not None and p["cells"] != len(cells):
            warnings.append(f"district {did}: {len(cells)} cells found, {p['cells']} declared")

        def share(values, amount):
            s = sum(values)
            if s > 0:
                return [amount * v / s for v in values]
            return [amount / len(values)] * len(values)

        tw = [num(pop[i]) for i in cells]
        bw = [num(built[i]) for i in cells]
        rt, rm = p.get("residents_today"), p.get("residents_moved_in")
        if rt is not None and rm is not None and abs(rt + rm - total) < 0.5:
            parts = [a + b for a, b in zip(share(tw, rt), share(bw, rm))]
        else:
            parts = share(bw, total)
        # whole people per cell, adding up to the declared district total
        ints = largest_remainder(dict(enumerate(parts)), int(round(total)))
        parts = [ints[k] for k in range(len(parts))]
        for i, v in zip(cells, parts):
            if i in cell_district:
                warnings.append(f"cell {i} in {cell_district[i]} and {did}")
            res[i] += v
            cell_district[i] = did
        info.append({"id": did, "residents": total, "cells": cells})
    return res, cell_district, info, warnings


def floors_of(props, mpf):
    nf, hm = props.get("num_floors"), props.get("height_m")
    if isinstance(nf, (int, float)) and nf >= 1:
        return int(round(nf)), "num_floors"
    if isinstance(hm, (int, float)) and hm > 0:
        return max(1, int(round(hm / mpf))), "height_m"
    return 1, "assumed"


def building_candidates(buildings, ground, g100, metric, cfg):
    """Tier 1: footprint of at least min_footprint_m2 on safe ground with
    site_margin_m to spare. Tier 2 (only in cells without tier 1): footprint
    of at least min_footprint_relaxed_m2 on safe ground without margin.
    One candidate per tier and 100 m cell: the one with the most floor area."""
    best = {1: {}, 2: {}}
    pool = []  # every building on safe ground: (lon, lat, floor area)
    st = Counter()
    margins = {1: cfg["site_margin_m"], 2: cfg["site_margin_relaxed_m"]}
    minfp = {1: cfg["min_footprint_m2"], 2: cfg["min_footprint_relaxed_m2"]}
    for f in buildings:
        polys = polygons(f.get("geometry"))
        if not polys:
            st["no_geometry"] += 1
            continue
        rings = [(ring_area_centroid(poly[0], metric), poly[0]) for poly in polys]
        (area, cx, cy), ring = max(rings, key=lambda r: r[0][0])
        xs = [p[0] for p in ring]
        ys = [p[1] for p in ring]
        tier = None
        for t in (1, 2):
            mx, my = margins[t] / metric.kx, margins[t] / metric.ky
            if area >= minfp[t] and ground.box(min(xs) - mx, min(ys) - my, max(xs) + mx, max(ys) + my):
                tier = t
                break
        if tier is None:
            st["not_eligible"] += 1
            continue
        px, py = interior_point(ring, cx, cy)
        i = g100.index(px, py)
        if i is None or not ground.inside[i] or ground.edge[i] or not ground.point(px, py):
            st["city_edge"] += 1
            continue
        props = f.get("properties") or {}
        floors, src = floors_of(props, cfg["metres_per_floor"])
        fa = area * floors
        pool.append((px, py, fa))
        st[f"eligible_tier{tier}"] += 1
        cur = best[tier].get(i)
        if cur is None or fa > cur["floor_area_m2"]:
            best[tier][i] = {"kind": "existing_building", "tier": tier,
                             "building_id": props.get("id"), "lon": px, "lat": py, "cell": i,
                             "footprint_m2": area, "floors": floors, "floors_source": src,
                             "floor_area_m2": fa, "ring": ring,
                             "bbox": (min(xs), min(ys), max(xs), max(ys)), "margin_m": margins[tier]}
    out = [best[1][k] for k in sorted(best[1])]
    out += [best[2][k] for k in sorted(best[2]) if k not in best[1]]
    st["cells_tier1"] = len(best[1])
    st["cells_tier2_only"] = sum(1 for k in best[2] if k not in best[1])
    return out, dict(st), pool


def new_build_candidates(housing, taken, ground, g100):
    """Tier 3: a new shelter inside a home cell that has no building
    candidate, at the cell centre or the first safe quarter point."""
    out = []
    q = g100.px / 4
    for cell in housing:
        if cell in taken:
            continue
        x, y = g100.centre(cell)
        for dx, dy in ((0, 0), (-q, q), (q, q), (-q, -q), (q, -q)):
            if ground.point(x + dx, y + dy):
                out.append({"kind": "new_shelter", "tier": 3, "building_id": None,
                            "lon": x + dx, "lat": y + dy, "cell": cell, "footprint_m2": 0.0,
                            "floors": 0, "floors_source": "new", "floor_area_m2": 0.0,
                            "ring": None, "bbox": (x + dx, y + dy, x + dx, y + dy), "margin_m": 0})
                break
    return out


# ---------------------------------------------------------------- selection

def coverage(g, cands, node_cells, limit):
    """Per candidate: home cells within the limit and their walk, on safe
    streets or directly (c["direct"], straight lines over safe cells)."""
    cover = []
    for c in cands:
        best = {}
        if c["access"]:
            dist = bounded_dijkstra(g.adj_safe, c["access"], limit)
            for n, d in dist.items():
                for cell, ds in node_cells.get(n, ()):
                    wk = d + ds
                    if wk <= limit and wk < best.get(cell, INF):
                        best[cell] = wk
        for cell, wk in c["direct"]:
            if wk <= limit and wk < best.get(cell, INF):
                best[cell] = wk
        cover.append(best)
    return cover


def greedy_cover(cands, cover, weight, limit):
    """Greedy cover in tiers: existing large buildings first, then smaller
    buildings, then new shelters, each tier only for residents still
    uncovered. Redundant sites are dropped afterwards, new shelters first."""
    sets = [[cell for cell, wk in cv.items() if wk <= limit] for cv in cover]
    covered = set()
    chosen = []
    for tiers in ({1}, {1, 2}, {1, 2, 3}):
        heap = []
        for k, s in enumerate(sets):
            if s and cands[k]["tier"] in tiers:
                gain = sum(weight[x] for x in s if x not in covered)
                if gain > 0:
                    heap.append((-gain, cands[k]["tier"], -cands[k]["floor_area_m2"], k))
        heapq.heapify(heap)
        while heap:
            _, tier, nf, k = heapq.heappop(heap)
            gain = sum(weight[x] for x in sets[k] if x not in covered)
            if gain <= 0:
                continue
            if heap and gain < -heap[0][0] - 1e-9:
                heapq.heappush(heap, (-gain, tier, nf, k))
                continue
            chosen.append(k)
            covered.update(sets[k])
    count = Counter()
    for k in chosen:
        count.update(sets[k])
    keep = set(chosen)
    for k in sorted(chosen, key=lambda k: (-cands[k]["tier"], sum(weight[x] for x in sets[k]))):
        if all(count[x] >= 2 for x in sets[k]):
            keep.discard(k)
            for x in sets[k]:
                count[x] -= 1
    return [k for k in chosen if k in keep], covered


def largest_remainder(values, total):
    floors = {k: math.floor(v) for k, v in values.items()}
    rest = total - sum(floors.values())
    for k in sorted(values, key=lambda k: values[k] - floors[k], reverse=True)[:max(rest, 0)]:
        floors[k] += 1
    return floors


def rnd(x, nd=7):
    return round(x, nd)


# ---------------------------------------------------------------- main

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config", default=str(ROOT / "systems/shelters_config.json"))
    ap.add_argument("--limit", type=float, help="override walk_limit_m")
    ap.add_argument("--districts", help="override inputs.districts (another plan version)")
    ap.add_argument("--freed-land", help="override inputs.freed_land")
    ap.add_argument("--sensitivity", action="store_true",
                    help="also count the sites needed for sensitivity_limits_m")
    ap.add_argument("--dry-run", action="store_true", help="print the key figures, write nothing")
    args = ap.parse_args()
    cfg = load_json(args.config)
    if args.limit:
        cfg["walk_limit_m"] = args.limit
    if args.districts:
        cfg["inputs"]["districts"] = args.districts
    if args.freed_land:
        cfg["inputs"]["freed_land"] = args.freed_land
    limit = float(cfg["walk_limit_m"])
    inp = {k: (ROOT / v if v else None) for k, v in cfg["inputs"].items()}
    log = lambda *a: print(*a, file=sys.stderr)  # noqa: E731

    g100, g50 = Grid(inp["grid_100m"]), Grid(inp["grid_50m"])
    metric = Metric(g100.north - g100.h * g100.px / 2)
    ground = Ground(g100, g50)
    ground.street_rule = cfg.get("street_zone_rule", "both_grids")
    log(f"grids: {sum(ground.safe100)} safe of {sum(ground.inside)} inside 100 m cells")

    roads = load_json(inp["roads"])["features"]
    g, gstats = build_graph(roads, set(cfg["walk_exclude_classes"]), ground, metric,
                            cfg["sample_step_m"])
    del roads
    log(f"graph: {gstats}")
    comp, csizes = components(g.adj_safe, [i for i, s in enumerate(g.safe_node) if s])
    gstats["safe_components"] = len(csizes)
    gstats["largest_components_nodes"] = sorted(csizes)[-3:]
    snap = Snapper(g, metric, ground, comp, cfg)

    # Living City network (network/edges.geojson): graph edges it runs on
    net_pairs, net_nodes = set(), set()
    net_path = inp.get("network_edges")
    if net_path and net_path.exists():
        net_feats = load_json(net_path)["features"]
        for f in net_feats:  # matched by Overture road id; the edges carry road_ids
            for rid in (f.get("properties") or {}).get("road_ids") or []:
                for pair in g.road_pairs.get(rid, ()):
                    net_pairs.add(pair)
                    net_nodes.update(pair)
        gstats["network_edges"] = len(net_feats)
        gstats["network_edges_matched"] = sum(1 for f in net_feats if any(
            rid in g.road_pairs for rid in (f.get("properties") or {}).get("road_ids") or []))
        gstats["network_km_matched"] = round(sum(metric.d(g.xy(a), g.xy(b)) for a, b in net_pairs) / 1000, 1)

    def on_network(nodes):
        tot = 0.0
        for a, b in zip(nodes, nodes[1:]):
            if (min(a, b), max(a, b)) in net_pairs:
                tot += metric.d(g.xy(a), g.xy(b))
        return tot

    districts = load_json(inp["districts"])
    dfeat = districts["features"]
    res, cell_district, dinfo, warnings = spread_residents(dfeat, g100)
    declared = sum((f.get("properties") or {}).get("residents") or 0 for f in dfeat)
    housing = sorted(cell_district)
    homes = set(housing)
    node_cells = defaultdict(list)
    cell_snaps = {}
    for cell in housing:
        x, y = g100.centre(cell)
        snaps = snap(x, y)
        cell_snaps[cell] = snaps
        for d, n in snaps:
            node_cells[n].append((cell, d))
    no_snap = [c for c in housing if not cell_snaps[c]]
    log(f"residents: {declared} declared in {len(dfeat)} districts, {len(housing)} cells, "
        f"{len(no_snap)} cells without a safe street within {cfg['snap_max_m']} m")

    buildings = load_json(inp["buildings"])["features"]
    cands, cstats, pool = building_candidates(buildings, ground, g100, metric, cfg)
    del buildings
    cands += new_build_candidates(housing, {c["cell"] for c in cands}, ground, g100)
    home_idx = defaultdict(list)
    for cell in housing:
        x, y = g100.centre(cell)
        home_idx[snap.idx.key(x, y)].append(cell)

    def direct_cells(lon, lat):
        """Home cells whose centre is within snap_max_m in a straight line
        over safe 100 m cells (the same rule as the walk to a street)."""
        kx, ky = snap.idx.key(lon, lat)
        r = math.ceil(cfg["snap_max_m"] / snap.idx.cs)
        out = []
        for dx in range(-r, r + 1):
            for dy in range(-r, r + 1):
                for cell in home_idx.get((kx + dx, ky + dy), ()):
                    cxy = g100.centre(cell)
                    d = metric.d((lon, lat), cxy)
                    if d <= cfg["snap_max_m"] and (cell == g100.index(lon, lat) or snap.line_safe((lon, lat), cxy, d)):
                        out.append((cell, d))
        return out

    for c in cands:
        c["access"] = [(n, d) for d, n in snap(c["lon"], c["lat"])]
        c["direct"] = direct_cells(c["lon"], c["lat"])
    cands = [c for c in cands if c["access"] or c["direct"]]
    cstats["tier3_new_shelter_cells"] = sum(1 for c in cands if c["tier"] == 3)
    cstats["candidates"] = len(cands)
    log(f"candidates: {cstats}")

    lmax = limit
    sens_limits = sorted(set(float(x) for x in cfg.get("sensitivity_limits_m", []))) if args.sensitivity else []
    if sens_limits:
        lmax = max([limit] + sens_limits)
    cover = coverage(g, cands, node_cells, lmax)
    weight = {c: res[c] for c in housing}
    chosen, covered = greedy_cover(cands, cover, weight, limit)
    log(f"selection: {len(chosen)} sites at {limit:.0f} m, tiers "
        f"{dict(Counter(cands[k]['tier'] for k in chosen))}")
    sensitivity = {}
    for L in sens_limits:
        ch, cv = greedy_cover(cands, cover, weight, L)
        sensitivity[str(int(L))] = {"sites": len(ch),
                                    "residents_within": round(sum(res[c] for c in cv)),
                                    "new_shelters": sum(1 for k in ch if cands[k]["tier"] == 3)}
        log(f"  sensitivity {L:.0f} m: {sensitivity[str(int(L))]}")

    # catchments
    sites = [cands[k] for k in chosen]
    order = sorted(range(len(sites)), key=lambda s: (-sites[s]["lat"], sites[s]["lon"]))
    sites = [sites[s] for s in order]
    for n, s in enumerate(sites, 1):
        s["id"] = f"SH-{n:03d}"
    seeds = [(node, d0, s) for s, site in enumerate(sites) for node, d0 in site["access"]]
    dist, label, pred = multi_source(g.adj_safe, seeds)
    in_cell = defaultdict(list)
    for s, site in enumerate(sites):
        for cell, d in site["direct"]:
            in_cell[cell].append((s, d))
    assign = {}
    for cell in housing:
        best = None
        for ds, n in cell_snaps[cell]:
            if dist[n] < INF and (best is None or ds + dist[n] < best[0]):
                best = (ds + dist[n], n, label[n])
        for s, wk in in_cell.get(cell, ()):
            if best is None or wk < best[0]:
                best = (wk, None, s)
        if best:
            assign[cell] = best
    within = sum(res[c] for c, b in assign.items() if b[0] <= limit + 1e-6)
    unreached = sum(res[c] for c in housing if c not in assign)
    walk_max = max((b[0] for c, b in assign.items() if res[c] > 0), default=0.0)
    walk_mean = (sum(res[c] * b[0] for c, b in assign.items()) / max(sum(res[c] for c in assign), 1e-9))

    served = defaultdict(float)
    per_site = defaultdict(lambda: {"cells": 0, "wmax": 0.0, "wsum": 0.0, "districts": set()})
    for cell, (wk, n, s) in assign.items():
        served[s] += res[cell]
        ps = per_site[s]
        if res[cell] <= 0:
            continue
        ps["cells"] += 1
        ps["wmax"] = max(ps["wmax"], wk)
        ps["wsum"] += res[cell] * wk
        ps["districts"].add(cell_district[cell])
    served_int = largest_remainder({s: served[s] for s in range(len(sites))},
                                   round(sum(served.values())))
    within_any = defaultdict(float)
    for s, site in enumerate(sites):
        for cell, wk in cover[chosen[order[s]]].items():
            if wk <= limit:
                within_any[s] += res[cell]
    share = cfg["design_share"]
    m2pp = cfg["m2_per_person"]

    # walk from each shelter to the Living City network on safe streets
    to_net = None
    if net_nodes:
        nd, _, _ = multi_source(g.adj_safe, [(n, 0.0, 0) for n in net_nodes if g.safe_node[n]])
        to_net = [min((d0 + nd[n] for n, d0 in site["access"]), default=INF) for site in sites]

    # receipts from read_sites, merged when present
    rpath = ROOT / "systems/shelter_receipts.json"
    receipts = load_json(rpath) if rpath.exists() else {}
    rsites = receipts.get("sites", {})
    receipt_calls = sorted({v["call_id"] for v in receipts.get("groups", {}).values()})
    named_idx = NodeIndex(g, metric, list(g.name_of))
    liq_classes = [b for b in g100.col if b.startswith("liquefaction:") and b != "liquefaction:in_zone"]

    # floor area of the buildings on safe ground near each site (a shelter can
    # spread over its neighbours when one building is too small)
    rad = cfg["cluster_radius_m"]
    pool_idx = defaultdict(list)
    for b in pool:
        pool_idx[(math.floor(b[0] * metric.kx / rad), math.floor(b[1] * metric.ky / rad))].append(b)

    def nearby_floor_area(lon, lat):
        kx, ky = math.floor(lon * metric.kx / rad), math.floor(lat * metric.ky / rad)
        tot, n = 0.0, 0
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for b in pool_idx.get((kx + dx, ky + dy), ()):
                    if metric.d((lon, lat), (b[0], b[1])) <= rad:
                        tot += b[2]
                        n += 1
        return tot, n

    shelters, footprints = [], []
    site_calls = [cfg["call_ids"][k] for k in ("grid_100m", "grid_50m", "roads", "buildings")]
    for s, site in enumerate(sites):
        sid = site["id"]
        key = sid.lower().replace("-", "")
        cap = math.ceil(served_int[s] * share)
        fa_need = round(cap * m2pp)
        ps = per_site[s]
        x0, y0, x1, y1 = site["bbox"]
        mxd, myd = site["margin_m"] / metric.kx, site["margin_m"] / metric.ky
        zshare = ground.box_shares(x0 - mxd, y0 - myd, x1 + mxd, y1 + myd)
        j = g50.index(site["lon"], site["lat"])
        elev = None if j is None or math.isnan(ground.elev[j]) else round(ground.elev[j], 1)
        rec = rsites.get(f"{rnd(site['lon']):.7f},{rnd(site['lat']):.7f}")
        near_fa, near_n = nearby_floor_area(site["lon"], site["lat"])
        ci = g100.index(site["lon"], site["lat"])
        liq_data = ci is not None and sum(num(g100.band(b)[ci]) for b in liq_classes) > 0
        if site["tier"] == 3:
            what = "a new shelter inside a home block"
        elif site["floors_source"] != "assumed":
            what = f"an existing {site['floors']}-storey building"
        else:
            what = "an existing building"
        wmax = round(ps["wmax"])
        street = None
        near_named = named_idx.near(site["lon"], site["lat"], 1, cfg["snap_max_m"])
        if near_named:
            street = g.name_of[near_named[0][1]]
        word = "New shelter" if site["tier"] == 3 else "Shelter"
        name = f"{word} {sid}, {street}" if street else f"{word} {sid}"
        within_n = round(within_any[s])
        if site["tier"] == 1:
            why = (f"{sid} is the existing building with the most floor area ({round(site['floor_area_m2']):,} m2) "
                   f"in its 100 m cell, its footprint lies outside every counted zone with {site['margin_m']:g} m "
                   f"to spare, and {within_n:,} residents of the plan live within a {limit:.0f} m walk of it.")
        elif site["tier"] == 2:
            why = (f"{sid} is the largest building on safe ground in its 100 m cell, where no building of at least "
                   f"{cfg['min_footprint_m2']:g} m2 has {cfg['site_margin_m']:g} m to spare from every counted zone, "
                   f"and {within_n:,} residents of the plan live within a {limit:.0f} m walk of it.")
        else:
            why = (f"{sid} is a new shelter on safe ground because no existing building on safe ground reaches "
                   f"the {within_n:,} residents of the plan who live within a {limit:.0f} m walk of this place.")
        text = (f"Shelter {sid} is {what} on safe ground, outside every counted zone. "
                f"It serves {served_int[s]:,} residents within a {limit:.0f} m walk on safe streets, "
                f"and the longest walk to it is {wmax} m. At {m2pp:g} m2 per person it needs "
                f"{fa_need:,} m2 of floor area.")
        props = {
            "id": sid, "system": "shelters", "kind": site["kind"], "tier": site["tier"],
            "name": name, "why": why,
            "residents_served": served_int[s],
            "capacity_people": cap,
            "floor_area_needed_m2": fa_need,
            "walk_limit_m": round(limit),
            "walk_max_m": wmax,
            "walk_mean_m": round(ps["wsum"] / served[s]) if served[s] > 0 else 0,
            "residents_within_limit": round(within_any[s]),
            "cells_served": ps["cells"],
            "districts_served": sorted(ps["districts"]),
            "building_id": site["building_id"],
            "building_footprint_m2": round(site["footprint_m2"]),
            "building_floors": site["floors"],
            "building_floors_source": site["floors_source"],
            "building_floor_area_m2": round(site["floor_area_m2"]),
            "floor_area_nearby_m2": round(near_fa),
            "buildings_nearby": near_n,
            "need_covered_by_building": round(min(1.0, site["floor_area_m2"] / fa_need), 2) if fa_need else 1.0,
            "need_covered_nearby": round(min(1.0, near_fa / fa_need), 2) if fa_need else 1.0,
            "elevation_m": elev,
            "liquefaction_data": liq_data,
            "to_network_m": (round(to_net[s]) if to_net[s] < INF else None) if to_net else None,
            "zone_share_grid": {k: round(v, 4) for k, v in sorted(zshare.items())},
            "receipt": rec.get("call_id") if rec else None,
            "receipt_group": rec.get("group") if rec else None,
            "zone_share_receipt": rec.get("zone_share") if rec else None,
            "verified": bool(rec and rec.get("zone_free")),
            "call_ids": site_calls,
            "numbers": {"residents_served": f"{CITY}.{AREA}.{key}.residents",
                        "walk_max_m": f"{CITY}.{AREA}.{key}.walk_max_m",
                        "floor_area_needed_m2": f"{CITY}.{AREA}.{key}.floor_area_m2"},
            "text": text,
        }
        shelters.append({"type": "Feature", "id": sid,
                         "geometry": {"type": "Point", "coordinates": [rnd(site["lon"]), rnd(site["lat"])]},
                         "properties": props})
        if site["ring"] is None:
            continue
        footprints.append({"type": "Feature", "id": sid,
                           "geometry": {"type": "Polygon",
                                        "coordinates": [[[rnd(p[0]), rnd(p[1])] for p in site["ring"]]]},
                           "properties": {"id": sid, "building_id": site["building_id"],
                                          "floors": site["floors"],
                                          "floors_source": site["floors_source"],
                                          "height_m": site["floors"] * cfg["metres_per_floor"]}})

    # routes: district to its site
    routes = []
    site_xy = [(s["lon"], s["lat"]) for s in sites]

    def path_coords(start_xy, node, s):
        if node is None:  # shelter reached directly, straight over safe cells
            return [[rnd(start_xy[0]), rnd(start_xy[1])], [rnd(site_xy[s][0]), rnd(site_xy[s][1])]]
        nodes = walk_back(pred, node)
        pts = [start_xy] + [g.xy(n) for n in nodes] + [site_xy[s]]
        return [[rnd(p[0]), rnd(p[1])] for p in pts]

    dstats = []
    for d in dinfo:
        cells = d["cells"]
        got = [c for c in cells if c in assign]
        wmax_d = max((assign[c][0] for c in got if res[c] > 0), default=None)
        within_d = sum(res[c] for c in got if assign[c][0] <= limit + 1e-6)
        dstats.append({"id": d["id"], "residents": d["residents"],
                       "walk_max_m": None if wmax_d is None else round(wmax_d),
                       "share_within_limit": round(100 * within_d / max(sum(res[c] for c in cells), 1e-9), 1)})
        if not got:
            continue
        main_cell = max(got, key=lambda c: (res[c], -c))
        wk, n, s = assign[main_cell]
        onnet = on_network(walk_back(pred, n)) if n is not None else 0.0
        routes.append({"type": "Feature", "id": f"R-{d['id']}",
                       "geometry": {"type": "LineString",
                                    "coordinates": path_coords(g100.centre(main_cell), n, s)},
                       "properties": {"id": f"R-{d['id']}", "kind": "district_to_shelter",
                                      "district": d["id"], "shelter": sites[s]["id"],
                                      "length_m": round(wk),
                                      "on_network_m": round(onnet) if net_pairs else None,
                                      "district_walk_max_m": None if wmax_d is None else round(wmax_d),
                                      "start": "most populated cell of the district"}})

    # routes: parks on freed land in a flood zone, out to safe ground
    freed = load_json(inp["freed_land"])["features"]
    want = set(cfg["park_exit_hazards"])
    # safe ground counts as a way out when safe streets lead on from it to a shelter
    exit_seeds = [(n, 0.0, n) for n in range(len(g.lon)) if g.safe_node[n] and dist[n] < INF]
    dist2, origin, pred2 = multi_source(g.adj_all, exit_seeds)
    walk_nodes = defaultdict(list)
    for n in range(len(g.lon)):
        if g.adj_all[n]:
            c = g100.index(g.lon[n], g.lat[n])
            if c is not None:
                walk_nodes[c].append(n)
    all_idx = NodeIndex(g, metric, [n for n in range(len(g.lon)) if g.adj_all[n]], cell_m=100.0)
    parks = []
    for f in freed:
        p = f.get("properties") or {}
        hz = set(p.get("hazards") or [])
        if not hz & want:
            continue
        pid = p.get("id") or f.get("id")
        cells = raster_cells(f.get("geometry"), g100)
        nodes = [n for c in cells for n in walk_nodes.get(c, ()) if dist2[n] < INF]
        start_snap = 0.0
        how = "street node inside the park farthest from safe ground"
        centre_m = None
        if nodes:
            far = max(nodes, key=lambda n: dist2[n])
            sx, sy = g.xy(far)
            xs = [g100.centre(c)[0] for c in cells]
            ys = [g100.centre(c)[1] for c in cells]
            mid = (sum(xs) / len(xs), sum(ys) / len(ys))
            centre_m = round(dist2[min(nodes, key=lambda n: metric.d(mid, g.xy(n)))])
        else:
            if not cells:
                continue
            xs = [g100.centre(c)[0] for c in cells]
            ys = [g100.centre(c)[1] for c in cells]
            sx, sy = sum(xs) / len(xs), sum(ys) / len(ys)
            near = [(d, n) for d, n in all_idx.near(sx, sy, 5, cfg["park_snap_max_m"]) if dist2[n] < INF]
            if not near:
                parks.append({"id": pid, "hazards": sorted(hz), "exit_m": None})
                continue
            start_snap, far = near[0]
            how = "park centre, straight to the nearest street"
        exit_m = start_snap + dist2[far]
        if centre_m is None:
            centre_m = round(exit_m)
        seed = origin[far]
        onward = dist[seed] if dist[seed] < INF else None
        s = label[seed] if onward is not None else None
        chain = walk_back(pred2, far)
        exit_net = on_network(chain)
        pts = ([[rnd(sx), rnd(sy)]] if start_snap else []) + [[rnd(g.lon[n]), rnd(g.lat[n])] for n in chain]
        if len(pts) == 1:
            pts = pts * 2
        routes.append({"type": "Feature", "id": f"E-{pid}",
                       "geometry": {"type": "LineString", "coordinates": pts},
                       "properties": {"id": f"E-{pid}", "kind": "park_exit", "park": pid,
                                      "hazards": sorted(hz), "length_m": round(exit_m),
                                      "on_network_m": round(exit_net) if net_pairs else None,
                                      "from_centre_m": centre_m, "start": how,
                                      "onward_shelter": sites[s]["id"] if s is not None else None,
                                      "onward_m": round(onward) if onward is not None else None,
                                      "total_to_shelter_m": round(exit_m + onward) if onward is not None else None}})
        if s is not None:
            routes.append({"type": "Feature", "id": f"O-{pid}",
                           "geometry": {"type": "LineString", "coordinates": path_coords(g.xy(seed), seed, s)},
                           "properties": {"id": f"O-{pid}", "kind": "park_to_shelter", "park": pid,
                                          "shelter": sites[s]["id"], "length_m": round(onward)}})
        parks.append({"id": pid, "hazards": sorted(hz), "exit_m": round(exit_m), "from_centre_m": centre_m,
                      "exit_on_network_m": round(exit_net),
                      "onward_m": round(onward) if onward is not None else None,
                      "shelter": sites[s]["id"] if s is not None else None})

    # districts cut off from the two large parts of the safe street network
    # inside the city: is there a road way to them through the neighbouring
    # towns? (regional roads export; zones are only checked inside the city)
    regional = []
    reg_path = inp.get("roads_regional")
    if reg_path and reg_path.exists():
        by_d = defaultdict(list)
        for c in housing:
            by_d[cell_district[c]].append(c)
        lonely = sorted({d for d, cs in by_d.items() if all(not cell_snaps[c] for c in cs)}
                        | set(cfg.get("regional_check_districts", [])))
        main_comps = set(sorted(range(len(csizes)), key=lambda k: csizes[k])[-2:])
        rg = Graph()
        rg_out = {}  # edge -> metres outside the city
        for f in load_json(reg_path)["features"]:
            pr = f.get("properties") or {}
            geom = f.get("geometry") or {}
            if pr.get("class") in set(cfg["walk_exclude_classes"]) or geom.get("type") != "LineString":
                continue
            prev = None
            for pt in geom["coordinates"]:
                n = rg.node(pt[0], pt[1])
                if prev is not None and n != prev:
                    a_, b_ = rg.xy(prev), rg.xy(n)
                    w = metric.d(a_, b_)
                    k = max(1, math.ceil(w / cfg["sample_step_m"]))
                    ok, outside = True, 0
                    for t in range(k + 1):
                        x = a_[0] + (b_[0] - a_[0]) * t / k
                        y = a_[1] + (b_[1] - a_[1]) * t / k
                        i = g100.index(x, y)
                        if i is None or not ground.inside[i]:
                            outside += 1
                        elif not ground.walk_point(x, y):
                            ok = False
                            break
                    if ok:
                        rg.adj_safe[prev].append((n, w))
                        rg.adj_safe[n].append((prev, w))
                        rg_out[(min(prev, n), max(prev, n))] = w * outside / (k + 1)
                prev = n
        seeds = []
        for n in range(len(g.lon)):
            if g.safe_node[n] and dist[n] < INF and comp[n] in main_comps:
                m = rg.key.get((round(g.lon[n] * 1e7), round(g.lat[n] * 1e7)))
                if m is not None:
                    seeds.append((m, 0.0, n))
        rdist, rorig, rpred = multi_source(rg.adj_safe, seeds)
        ridx = NodeIndex(rg, metric, [n for n in range(len(rg.lon)) if rg.adj_safe[n]])
        for did in lonely:
            best = None
            for c in [c for c in housing if cell_district[c] == did]:
                x, y = g100.centre(c)
                for d0, n in ridx.near(x, y, 5, cfg["snap_max_m"]):
                    if rdist[n] < INF and (best is None or d0 + rdist[n] < best[0]):
                        best = (d0 + rdist[n], n, c)
            if best is None:
                regional.append({"district": did, "reaches_safe_ground": False})
                continue
            chain = walk_back(rpred, best[1])
            out_m = sum(rg_out.get((min(a_, b_), max(a_, b_)), 0) for a_, b_ in zip(chain, chain[1:]))
            seed = rorig[best[1]]
            regional.append({"district": did, "residents": sum(res[c] for c in housing if cell_district[c] == did),
                             "reaches_safe_ground": True, "walk_to_safe_ground_m": round(best[0]),
                             "outside_city_m": round(out_m), "onward_to_shelter_m": round(dist[seed]),
                             "shelter": sites[label[seed]]["id"]})
            routes.append({"type": "Feature", "id": f"X-{did}",
                           "geometry": {"type": "LineString", "coordinates":
                                        [[rnd(g100.centre(best[2])[0]), rnd(g100.centre(best[2])[1])]] +
                                        [[rnd(rg.lon[n]), rnd(rg.lat[n])] for n in chain]},
                           "properties": {"id": f"X-{did}", "kind": "district_regional_exit", "district": did,
                                          "length_m": round(best[0]), "outside_city_m": round(out_m),
                                          "note": "leaves the city boundary; only the part inside the boundary is judged"}})

    river = [q for q in parks if "flood_river" in q["hazards"] and q["exit_m"] is not None]
    coast = [q for q in parks if "flood_coast" in q["hazards"] and q["exit_m"] is not None]

    def median(xs):
        xs = sorted(xs)
        if not xs:
            return None
        m = len(xs) // 2
        return xs[m] if len(xs) % 2 else (xs[m - 1] + xs[m]) / 2

    total_res = sum(res.values())
    kpi = {
        "residents_declared": declared,
        "residents_spread": round(total_res),
        "residents_within_limit": round(within),
        "share_within_limit_pct": round(100 * within / total_res, 2),
        "residents_beyond_limit": round(total_res - within - unreached),
        "residents_unreached": round(unreached),
        "walk_limit_m": round(limit),
        "walk_max_m": round(walk_max),
        "walk_mean_m": round(walk_mean),
        "sites": len(sites),
        "capacity_total_persons": sum(math.ceil(served_int[s] * share) for s in range(len(sites))),
        "floor_area_total_m2": sum(f["properties"]["floor_area_needed_m2"] for f in shelters),
        "residents_served_max": max(served_int.values(), default=0),
        "residents_served_median": median(list(served_int.values())),
        "sites_floors_known": sum(1 for s in sites if s["floors_source"] not in ("assumed", "new")),
        "sites_building_alone_enough": sum(1 for f in shelters if f["properties"]["need_covered_by_building"] >= 1),
        "sites_nearby_enough": sum(1 for f in shelters if f["properties"]["need_covered_nearby"] >= 1),
        "need_covered_nearby_pct": round(100 * sum(min(f["properties"]["floor_area_nearby_m2"], f["properties"]["floor_area_needed_m2"])
                                                   for f in shelters) / max(1, sum(f["properties"]["floor_area_needed_m2"] for f in shelters)), 1),
        "sites_verified": sum(1 for f in shelters if f["properties"]["verified"]),
        "receipt_calls": receipt_calls,
        "sites_without_liquefaction_data": sum(1 for f in shelters if not f["properties"]["liquefaction_data"]),
        "park_exits_river": len(river),
        "park_exit_river_longest_m": max((q["exit_m"] for q in river), default=None),
        "park_exit_river_median_m": median([q["exit_m"] for q in river]),
        "park_exit_river_within_limit": sum(1 for q in river if q["exit_m"] <= limit),
        "park_exit_river_from_centre_median_m": median([q["from_centre_m"] for q in river]),
        "parks_river_total": sum(1 for q in parks if "flood_river" in q["hazards"]),
        "park_exits_coast": len(coast),
        "park_exit_coast_longest_m": max((q["exit_m"] for q in coast), default=None),
        "park_to_shelter_river_longest_m": max((q["exit_m"] + q["onward_m"] for q in river
                                                if q["onward_m"] is not None), default=None),
        "network_edges_matched": gstats.get("network_edges_matched"),
        "district_routes_on_network_pct": (round(100 * sum(r["properties"]["on_network_m"] or 0 for r in routes if r["properties"]["kind"] == "district_to_shelter")
                                                 / max(1, sum(r["properties"]["length_m"] for r in routes if r["properties"]["kind"] == "district_to_shelter")), 1)
                                           if net_pairs else None),
        "park_exits_river_on_network_pct": (round(100 * sum(q["exit_on_network_m"] for q in river) / max(1, sum(q["exit_m"] for q in river)), 1)
                                            if net_pairs else None),
        "sites_within_limit_of_network": (sum(1 for d in to_net if d <= limit) if to_net else None),
        "regional_exits": regional,
        "regional_checked": len(regional),
        "regional_reached": sum(1 for r in regional if r.get("reaches_safe_ground")),
        "regional_checked_residents": round(sum(res[c] for c in housing if cell_district[c] in {r["district"] for r in regional})),
        "safe_street_km": gstats["safe_km"],
        "walkable_street_km": gstats["walkable_km"],
    }
    log(json.dumps(kpi))
    if args.dry_run:
        return 0

    inputs = {}
    for k, v in cfg["inputs"].items():
        if v and (ROOT / v).exists():
            inputs[k] = {"path": v, "call_id": cfg["call_ids"].get(k), "sha256": sha256(ROOT / v)}
    meta = {
        "system": "shelters",
        "data_version": cfg["data_version"],
        "plan": districts.get("plan", {}).get("plan") or districts.get("name"),
        "command": "uv run python -m twin_api.systems.shelters (from backend/)",
        "inputs": inputs,
        "config": cfg,
        "kpi": kpi,
        "graph": gstats,
        "candidates": cstats,
        "sensitivity_sites_by_limit_m": sensitivity,
        "districts": dstats,
        "parks": parks,
        "warnings": warnings[:50],
        "warnings_total": len(warnings),
    }
    out = ROOT / "systems"
    write_json(out / "shelters.geojson", {"type": "FeatureCollection", "name": "valencia_shelters",
                                          "system": "shelters", "kpi": kpi, "features": shelters})
    write_json(out / "shelter_buildings.geojson", {"type": "FeatureCollection",
                                                   "name": "valencia_shelter_buildings",
                                                   "features": footprints})
    write_json(out / "shelter_routes.geojson", {"type": "FeatureCollection", "name": "valencia_shelter_routes",
                                                "features": routes}, indent=None)
    write_json(out / "shelters_meta.json", meta)
    write_json(ROOT / "data/numbers.d/shelters.json", register_fragment(cfg, kpi, shelters, inputs))
    log(f"wrote {len(shelters)} sites, {len(routes)} routes")
    return 0


def register_fragment(cfg, kpi, shelters, inputs):
    # the regional roads only feed the regional entries below
    core = {k: v for k, v in inputs.items() if k != "roads_regional"}
    files = [v["path"] for v in core.values()]
    calls = sorted({v["call_id"] for v in core.values() if v.get("call_id")})
    base = {"kind": "script", "script": "backend/twin_api/systems/shelters.py",
            "command": "uv run python -m twin_api.systems.shelters (from backend/)", "inputs": files, "call_ids": calls}

    def entry(subject, measure, unit, text, step, output, path, rnd_=None):
        src = dict(base, step=step, output=output, path=path)
        if rnd_ is not None:
            src["round"] = rnd_
        return {"id": f"{CITY}.{AREA}.{subject}.{measure}", "unit": unit, "text": text, "source": src}

    meta = "systems/shelters_meta.json"
    L = kpi["walk_limit_m"]
    reg_calls = [cfg["call_ids"].get("roads_regional")] if cfg["call_ids"].get("roads_regional") else []
    nums = [
        entry("sites", "count", "count", "Number of shelters the plan needs so that every resident reaches one within the walk limit on streets outside every counted zone.",
              "greedy cover of the plan's residents by candidate buildings on safe ground, then redundant sites dropped", meta, "kpi.sites"),
        entry("walk", "limit_m", "m", "Walking distance within which every resident should reach a shelter, a design choice of the plan.",
              "set in systems/shelters_config.json (walk_limit_m)", meta, "kpi.walk_limit_m"),
        entry("residents", "within_limit_pct", "%", "Share of the plan's residents who reach a shelter within the walk limit on streets outside every counted zone.",
              "residents of each 100 m cell, spread from the declared district totals, summed over cells whose walk to the nearest shelter is within the limit", meta, "kpi.share_within_limit_pct", 2),
        entry("walk", "longest_m", "m", "Longest walk from any home cell of the plan to its nearest shelter on safe streets.",
              "multi-source shortest paths from all shelters on the safe street graph, maximum over home cells with residents", meta, "kpi.walk_max_m"),
        entry("walk", "mean_m", "m", "Average walk from home to the nearest shelter, weighted by residents.",
              "resident-weighted mean of the walk per home cell", meta, "kpi.walk_mean_m"),
        entry("capacity", "people", "people", "Places in all shelters together, one for every resident of each catchment.",
              "sum over shelters of residents served times design_share", meta, "kpi.capacity_total_persons"),
        entry("capacity", "floor_area_m2", "m2", "Floor area all shelters need together at the minimum covered space per person.",
              "sum over shelters of places times m2_per_person", meta, "kpi.floor_area_total_m2"),
        entry("capacity", "nearby_pct", "%", "Share of the floor area all shelters need that existing buildings on safe ground near each shelter already provide.",
              f"per shelter, floor area (footprint times floors) of buildings on safe ground within {cfg['cluster_radius_m']} m, capped at the need, summed and divided by the total need", meta, "kpi.need_covered_nearby_pct", 1),
        entry("park_exit", "river_count", "count", "Parks on freed land in the river flood zone with a mapped walk out to safe ground that leads on to a shelter.",
              "parks of plan/freed_land.geojson with flood_river among their hazards that reach such ground on foot", meta, "kpi.park_exits_river"),
        entry("park_exit", "river_longest_m", "m", "Longest walk from a point inside a river-zone park to safe ground that leads on to a shelter.",
              "for each park, the street node farthest from safe ground by walk; maximum over the parks", meta, "kpi.park_exit_river_longest_m"),
        entry("park_exit", "river_median_m", "m", "Median of the longest walks out of the river-zone parks to safe ground.",
              "median over parks of the walk from the park's farthest street node to safe ground", meta, "kpi.park_exit_river_median_m"),
        entry("streets", "safe_km", "km", "Length of walkable streets that lie entirely on safe ground.",
              "street edges sampled every 10 m, kept when every sample lies outside all counted zones in the 100 m and 50 m grids", meta, "kpi.safe_street_km", 1),
        {"id": f"{CITY}.{AREA}.space.m2_per_person", "value": cfg["m2_per_person"], "unit": "m2",
         "text": "Minimum covered living space per person in a shelter in a warm climate, used to size every shelter.",
         "source": {"kind": "external", "url": cfg["m2_per_person_source"]["url"],
                    "title": cfg["m2_per_person_source"]["title"],
                    "step": cfg["m2_per_person_source"]["statement"]}},
    ]
    if kpi.get("sites_verified"):
        nums.append(entry("receipts", "zone_free_count", "count",
                          "Shelters whose read_sites receipt shows a zone share of 0 for every counted hazard.",
                          "count of sites in systems/shelter_receipts.json with zone_free true", meta, "kpi.sites_verified"))
        names = {"flood_river": "river flood", "flood_coast": "coastal flood", "liquefaction": "liquefaction",
                 "landslide": "landslide", "wildfire": "wildfire"}
        for hz, name in names.items():
            nums.append({"id": f"{CITY}.{AREA}.receipts.{hz}_zone_share", "unit": "share",
                         "text": f"Share of shelter points inside the {name} zone, summed over the groups of each read_sites receipt call and the largest over all calls.",
                         "source": {"kind": "toolkit", "tool": "read_sites", "call_ids": kpi["receipt_calls"],
                                    "path": f"payload.sites|sum:exposure.{hz}.zone_share", "across": "max"}})
    if kpi.get("regional_checked"):
        for meas, path, txt in (("checked_count", "kpi.regional_checked", "Districts of the plan cut off from the two large parts of the safe street network inside the city, checked for a road way through the neighbouring towns."),
                                ("reached_count", "kpi.regional_reached", "Of those districts, the ones with a road way to the main safe street network through the neighbouring towns, with every street inside the city on safe ground; outside the boundary the zones are not checked.")):
            e = entry("regional", meas, "count", txt,
                      "regional roads (export_features of the city plus about 5 km), street edges inside the city kept only on safe ground, multi-source shortest paths from the two largest safe street components",
                      meta, path)
            e["source"]["call_ids"] = sorted(set(base["call_ids"]) | set(reg_calls))
            nums.append(e)
    for k, r in enumerate(kpi.get("regional_exits") or []):
        if not r.get("reaches_safe_ground"):
            continue
        subj = "regional_" + r["district"].lower().replace("-", "_")
        src_extra = {"call_ids": sorted(set(base["call_ids"]) | set(reg_calls))}
        for meas, field, txt in (("walk_m", "walk_to_safe_ground_m", "Walk from district {d} to the main safe street network of the city, on streets that may run through the neighbouring towns; such a route leaves the city boundary, and only the part inside the boundary is judged."),
                                 ("outside_city_m", "outside_city_m", "Length of the walk from district {d} to the main safe street network that runs outside the city boundary, where the counted zones are not checked.")):
            e = entry(subj, meas, "m", txt.format(d=r["district"]),
                      "regional roads (export_features of the city plus about 5 km) with every edge inside the city on safe ground; multi-source shortest path from safe city nodes that lead to a shelter",
                      meta, f"kpi.regional_exits[{k}].{field}")
            e["source"].update(src_extra)
            nums.append(e)
    for f in shelters:
        p = f["properties"]
        key = p["id"].lower().replace("-", "")
        out = "systems/shelters.geojson"
        sel = f"features[id={p['id']}].properties"
        nums.append(entry(key, "residents", "residents", f"Residents of the plan whose nearest shelter is {p['id']}.",
                          "home cells assigned to their nearest shelter by walk on safe streets, residents summed and rounded to the declared total", out, f"{sel}.residents_served"))
        nums.append(entry(key, "walk_max_m", "m", f"Longest walk from a home cell to shelter {p['id']}.",
                          "maximum walk over the cells with residents assigned to the shelter", out, f"{sel}.walk_max_m"))
        nums.append(entry(key, "floor_area_m2", "m2", f"Floor area shelter {p['id']} needs for all residents it serves.",
                          "residents served times design_share times m2_per_person", out, f"{sel}.floor_area_needed_m2"))
    return {"area": AREA, "numbers": nums}


if __name__ == "__main__":
    raise SystemExit(main())
