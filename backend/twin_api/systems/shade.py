"""Shade for Valencia: trees and water where the heat lands.

The toolkit gives heat only in cells of about 28 km (hot_days and
cooling_degree_days, SSP5-8.5, 2041 to 2060). check_city 9924905561477caa
reports the hot_days zone as city-wide (zone_share 1, all 860,025 residents),
so the toolkit cannot say where in Valencia the heat lands. This script uses a
named stand-in built from toolkit layers at 100 m:

  heat cell = a cell where, after the housing plan, many people live
  (residents per ha), on densely built land (GHSL built_surface share) and
  with almost no tree canopy (ESA WorldCover tree cover share).

It then
  1. groups heat cells into heat spots (the plan's 10 x 10 cell blocks),
  2. plants tree rows along the streets through the heat cells (the Living
     City network once network/edges.geojson exists, else today's roads),
  3. sizes the crown area per metre of street from Valencia's own data: the
     tenth of today's dense built-up cells (without parks) with the most tree
     cover, their tree cover area divided by their street length,
  4. places retention wetlands on freed river-flood land next to heat spots,
  5. reports tree cover before and after (city and heat spots) and the
     residents after the plan who live in a shaded cell.

All thresholds and their reasons are in systems/shade_config.json.
Residents after the plan per cell: each district's declared residents
(plan/districts.geojson) are spread over its cells by the plan's own rule
(backend/twin_api/plan/build.py): today's residents stay, newcomers fill the free
room of each cell up to the density cap in plan/plan_meta.json, in
proportion to that room. Districts that do not fit the rule are spread by
GHSL built surface. The meta file says which rule each district used.

Receipts: run save_shapes on systems/shade_sites.geojson and read_sites on the
saved ref; the script then reads those read_sites responses from
data/calllog.jsonl, attaches call ids and checks to every project, and writes
the register entries with call-id sources.

Usage (from backend/):
  uv run python -m twin_api.systems.shade [--config systems/shade_config.json]
Outputs:
  systems/shade.geojson      projects (heat spots, tree rows, wetlands)
  systems/shade_meta.json    totals, method, thresholds, limits
  systems/shade_sites.geojson  shapes for save_shapes (receipts)
  data/numbers.d/shade.json  register fragment
Standard library only.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

from ..grid import COMPARED, num, read_grid
from ..paths import REPO_ROOT as ROOT
from ..register_entries import to_register

SCRIPT = "backend/twin_api/systems/shade.py"
INSET = 1e-6  # degrees, about 0.1 m
OTHER_GREEN = ("shrubland", "grassland", "cropland", "wetland", "mangroves", "moss and lichen")
ZONE_NAMES = {"flood_river:in_zone": "flood_river", "flood_coast": "flood_coast",
              "liquefaction:in_zone": "liquefaction", "landslide:in_zone": "landslide",
              "wildfire:in_zone": "wildfire"}


# ---------------------------------------------------------------- grid

class Grid:
    def __init__(self, path_a: Path, path_b: Path):
        na, ba, ma = read_grid(str(path_a))
        nb, bb, mb = read_grid(str(path_b))
        for k in ("width", "height", "pixel_deg", "west", "north"):
            assert ma[k] == mb[k], f"grids differ in {k}"
        self.w, self.h = ma["width"], ma["height"]
        self.px, self.west, self.north = ma["pixel_deg"], ma["west"], ma["north"]
        self.n = self.w * self.h
        self.bands = {name: ba[i] for i, name in enumerate(na)}
        self.bands.update({name: bb[i] for i, name in enumerate(nb)})
        pop = self.bands["population"]
        self.inside = [not math.isnan(v) for v in pop]
        self.area = [0.0] * self.n  # m2, same formula as backend/twin_api/plan/build.py
        for y in range(self.h):
            lat = self.north - (y + 0.5) * self.px
            a = (self.px * 111320 * math.cos(math.radians(lat))) * (self.px * 110574)
            for x in range(self.w):
                self.area[y * self.w + x] = a
        lat0 = self.north - self.h * self.px / 2
        self.lat0 = lat0
        self.lon0 = self.west + self.w * self.px / 2
        self.kx = 111320 * math.cos(math.radians(lat0))  # metres per degree lon
        self.ky = 110574.0                                # metres per degree lat

    def band(self, name):
        return self.bands[name]

    def center(self, i):
        y, x = divmod(i, self.w)
        return self.west + (x + 0.5) * self.px, self.north - (y + 0.5) * self.px

    def xy_m(self, lon, lat):
        return (lon - self.lon0) * self.kx, (lat - self.lat0) * self.ky

    def rect_ring(self, x0, y0, x1, y1, dec):
        # inset by about 0.1 m (as the housing plan does) so that neighbouring
        # rectangles never share an edge and every MultiPolygon stays valid
        lon0, lon1 = self.west + x0 * self.px + INSET, self.west + (x1 + 1) * self.px - INSET
        lat1, lat0 = self.north - y0 * self.px - INSET, self.north - (y1 + 1) * self.px + INSET
        ring = [[lon0, lat0], [lon1, lat0], [lon1, lat1], [lon0, lat1], [lon0, lat0]]
        return [[[round(a, dec), round(b, dec)] for a, b in ring]]


def rectangles(cells, width):
    """Row runs merged vertically into rectangles (x0, y0, x1, y1), inclusive."""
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


def _components(cells, width):
    """4-connected groups of cells."""
    left, groups = set(cells), []
    while left:
        stack = [left.pop()]
        comp = set(stack)
        while stack:
            c = stack.pop()
            y, x = divmod(c, width)
            for nb in ((c - width) if y > 0 else None, c + width,
                       (c - 1) if x > 0 else None, (c + 1) if x < width - 1 else None):
                if nb is not None and nb in left:
                    left.remove(nb)
                    comp.add(nb)
                    stack.append(nb)
        groups.append(comp)
    return groups


def _rings(cells, width):
    """Boundary rings of a cell group in grid vertex coordinates (x right, y down).
    Each cell is walked clockwise on screen; shared edges cancel. Two cells of
    one 4-connected group can touch only at a corner if the group encloses one of
    the two empty corner cells; turning left there splits the outline into an
    exterior ring and a hole that touch at that point, so no ring repeats a vertex."""
    edges = set()
    for c in cells:
        y, x = divmod(c, width)
        for a, b in (((x, y), (x + 1, y)), ((x + 1, y), (x + 1, y + 1)),
                     ((x + 1, y + 1), (x, y + 1)), ((x, y + 1), (x, y))):
            if (b, a) in edges:
                edges.remove((b, a))
            else:
                edges.add((a, b))
    out = defaultdict(list)
    for a, b in edges:
        out[a].append(b)
    rings = []
    while any(out.values()):
        start = next(v for v, nx in out.items() if nx)
        nxt = out[start].pop()
        ring, prev, cur = [start, nxt], start, nxt
        while cur != start:
            dx, dy = cur[0] - prev[0], cur[1] - prev[1]
            options = out[cur]
            for d in ((dy, -dx), (dx, dy), (-dy, dx)):  # left, straight, right
                cand = (cur[0] + d[0], cur[1] + d[1])
                if cand in options:
                    options.remove(cand)
                    break
            else:
                raise ValueError("open ring")
            prev, cur = cur, cand
            ring.append(cur)
        pts = ring[:-1]
        keep = [pts[i] for i in range(len(pts))
                if (pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]) !=
                (pts[(i + 1) % len(pts)][0] - pts[i][0], pts[(i + 1) % len(pts)][1] - pts[i][1])
                and not (pts[i][0] - pts[i - 1][0]) * (pts[(i + 1) % len(pts)][1] - pts[i][1])
                == (pts[i][1] - pts[i - 1][1]) * (pts[(i + 1) % len(pts)][0] - pts[i][0])]
        rings.append(keep + [keep[0]])
    return rings


def multipolygon(grid, cells, dec):
    """Outline of a cell set as a GeoJSON MultiPolygon: one polygon per 4-connected
    group, holes kept, exterior rings counter-clockwise. A group whose outline is
    not one exterior ring falls back to inset rectangles."""
    def ll(v):
        return [round(grid.west + v[0] * grid.px, dec), round(grid.north - v[1] * grid.px, dec)]

    def area(r):
        return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(r, r[1:])) / 2

    polys = []
    for comp in sorted(_components(cells, grid.w), key=min):
        # traced clockwise as seen on the map; reverse so exteriors run counter-clockwise
        rings = [[ll(v) for v in reversed(r)] for r in _rings(comp, grid.w)]
        outer = [r for r in rings if area(r) > 0]
        holes = [r for r in rings if area(r) < 0]
        if len(outer) == 1:
            polys.append(outer + holes)
        else:
            polys.extend(grid.rect_ring(*r, dec) for r in rectangles(comp, grid.w))
    return {"type": "MultiPolygon", "coordinates": polys}


# ------------------------------------------------------- polygon coverage

def _is_axis_rect(ring):
    xs = {round(p[0], 9) for p in ring}
    ys = {round(p[1], 9) for p in ring}
    return len(ring) in (4, 5) and len(xs) == 2 and len(ys) == 2


def _pip(x, y, rings):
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


def polygon_cells(grid, geom, samples=4):
    """{cell: covered share} for a Polygon or MultiPolygon. Axis-aligned
    rectangles are intersected exactly; other shapes are sampled 4 x 4 per cell."""
    polys = [geom["coordinates"]] if geom["type"] == "Polygon" else geom["coordinates"]
    out = defaultdict(float)
    for poly in polys:
        outer = poly[0]
        lons = [p[0] for p in outer]
        lats = [p[1] for p in outer]
        fx0, fx1 = (min(lons) - grid.west) / grid.px, (max(lons) - grid.west) / grid.px
        fy0, fy1 = (grid.north - max(lats)) / grid.px, (grid.north - min(lats)) / grid.px
        cx_range = range(max(0, math.floor(fx0)), min(grid.w, math.ceil(fx1)))
        cy_range = range(max(0, math.floor(fy0)), min(grid.h, math.ceil(fy1)))
        if len(poly) == 1 and _is_axis_rect(outer):
            for cy in cy_range:
                oy = min(fy1, cy + 1) - max(fy0, cy)
                if oy <= 0:
                    continue
                for cx in cx_range:
                    ox = min(fx1, cx + 1) - max(fx0, cx)
                    if ox > 0:
                        out[cy * grid.w + cx] += ox * oy
        else:
            step = 1.0 / samples
            for cy in cy_range:
                for cx in cx_range:
                    hit = 0
                    for sy in range(samples):
                        lat = grid.north - (cy + (sy + 0.5) * step) * grid.px
                        for sx in range(samples):
                            lon = grid.west + (cx + (sx + 0.5) * step) * grid.px
                            if _pip(lon, lat, poly):
                                hit += 1
                    if hit:
                        out[cy * grid.w + cx] += hit / samples ** 2
    return {c: min(1.0, v) for c, v in out.items() if v > 1e-4}


# ------------------------------------------------------- lines on the grid

def line_pieces(grid, coords):
    """Split a line into pieces that each lie in one cell: (cell, a, b, length_m)."""
    for (x0, y0), (x1, y1) in zip(coords, coords[1:]):
        fx0, fy0 = (x0 - grid.west) / grid.px, (grid.north - y0) / grid.px
        fx1, fy1 = (x1 - grid.west) / grid.px, (grid.north - y1) / grid.px
        dx, dy = fx1 - fx0, fy1 - fy0
        ts = {0.0, 1.0}
        if dx:
            for k in range(math.floor(min(fx0, fx1)) + 1, math.ceil(max(fx0, fx1))):
                t = (k - fx0) / dx
                if 0 < t < 1:
                    ts.add(t)
        if dy:
            for k in range(math.floor(min(fy0, fy1)) + 1, math.ceil(max(fy0, fy1))):
                t = (k - fy0) / dy
                if 0 < t < 1:
                    ts.add(t)
        ts = sorted(ts)
        for ta, tb in zip(ts, ts[1:]):
            tm = (ta + tb) / 2
            cx, cy = math.floor(fx0 + dx * tm), math.floor(fy0 + dy * tm)
            if not (0 <= cx < grid.w and 0 <= cy < grid.h):
                continue
            a = (x0 + (x1 - x0) * ta, y0 + (y1 - y0) * ta)
            b = (x0 + (x1 - x0) * tb, y0 + (y1 - y0) * tb)
            lat = (a[1] + b[1]) / 2
            lm = math.hypot((b[0] - a[0]) * 111320 * math.cos(math.radians(lat)),
                            (b[1] - a[1]) * 110574)
            if lm > 0:
                yield cy * grid.w + cx, a, b, lm


def load_lines(path, classes=None):
    """[(feature id, class, name, [coords lists])] from a LineString layer."""
    data = json.loads(Path(path).read_text())
    out = []
    for k, f in enumerate(data["features"]):
        p = f.get("properties") or {}
        cls = p.get("class")
        if classes is not None and cls not in classes:
            continue
        g = f.get("geometry") or {}
        if g.get("type") == "LineString":
            parts = [g["coordinates"]]
        elif g.get("type") == "MultiLineString":
            parts = g["coordinates"]
        else:
            continue
        out.append((str(f.get("id") or p.get("id") or k), cls, p.get("name"), parts))
    return out


def chain(pieces, dec):
    """Join consecutive pieces of one line into polylines."""
    lines, cur = [], None
    for a, b in pieces:
        a = (round(a[0], dec), round(a[1], dec))
        b = (round(b[0], dec), round(b[1], dec))
        if cur and cur[-1] == a:
            cur.append(b)
        else:
            if cur and len(cur) > 1:
                lines.append(cur)
            cur = [a, b]
    if cur and len(cur) > 1:
        lines.append(cur)
    return [[list(p) for p in ln] for ln in lines]


# ---------------------------------------------------------------- helpers

def pct(values, p):
    v = sorted(values)
    return v[int(round(p / 100 * (len(v) - 1)))] if v else None


def r3(x):
    return None if x is None else round(x, 3)


def entry(nid, value, unit, text, source, dv):
    return {"id": nid, "value": value, "unit": unit, "text": text, "source": source,
            "data_version": dv}


def script_source(inputs, step):
    return {"script": SCRIPT, "inputs": inputs, "step": step}


def read_receipts(calllog_path, prefix="SH-"):
    """All read_sites results for site ids starting with prefix, with the
    geometry each was read on (inline, or from the save_shapes call that made
    the shapes ref, following append_to)."""
    out = defaultdict(list)
    p = Path(calllog_path)
    if not p.exists():
        return out
    refs = {}
    for line in p.read_text().splitlines():
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        resp = r.get("response") or {}
        if not resp.get("ok"):
            continue
        a = r.get("args") or {}
        if r.get("tool") == "save_shapes":
            ref = (resp.get("payload") or {}).get("ref")
            base = dict(refs.get(a.get("append_to") or "", {}))
            for f in a.get("features") or []:
                base[str(f.get("id"))] = f.get("geometry")
            if ref:
                refs[ref] = base
        elif r.get("tool") == "read_sites":
            if a.get("sites"):
                geoms = {str(s.get("id")): s.get("geometry") for s in a["sites"]}
            else:
                geoms = refs.get(a.get("sites_ref") or "", {})
            for k, s in enumerate((resp.get("payload") or {}).get("sites") or []):
                sid = str(s.get("id") or "")
                if sid.startswith(prefix):
                    out[sid].append({"call_id": r["call_id"], "index": k, "site": s,
                                     "geometry": geoms.get(sid), "layers": a.get("layers") or []})
    return out


def pick_receipt(receipts, sid, geometry, need_layers):
    """Latest receipt read on exactly this geometry with the needed layers."""
    key = json.dumps(geometry, sort_keys=True)
    for rec in reversed(receipts.get(sid, [])):
        if rec["geometry"] is not None and json.dumps(rec["geometry"], sort_keys=True) == key \
                and all(l in rec["layers"] for l in need_layers):
            return rec
    return None


# ------------------------------------------------------------------- main

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", default="systems/shade_config.json")
    args = ap.parse_args(argv)
    cfg = json.loads((ROOT / args.config).read_text())
    inp, cid, dv = cfg["inputs"], cfg["call_ids"], cfg["data_version"]
    hp, st, cr, sh, wl, ev = (cfg["heat_proxy"], cfg["streets"], cfg["crown"], cfg["shade"],
                              cfg["wetlands"], cfg["evidence"])
    dec = ev["coordinate_decimals"]

    grid = Grid(ROOT / inp["grid_people_hazards"], ROOT / inp["grid_land"])
    W, n, area, inside = grid.w, grid.n, grid.area, grid.inside
    pop, built = grid.band("population"), grid.band("built_surface")
    tree = [num(v) for v in grid.band("land_cover:tree cover")]
    builtup = grid.band("land_cover:built-up")
    other_green = [sum(num(grid.band("land_cover:" + g)[i]) for g in OTHER_GREEN)
                   for i in range(n)]
    theight, ndvi = grid.band("tree_height"), grid.band("greenness")
    depth, water_occ = grid.band("flood_river"), grid.band("water_occurrence")
    zone_max = [max(num(grid.band(b)[i]) for b in COMPARED) for i in range(n)]
    built_share = [num(built[i]) / area[i] for i in range(n)]

    # -- residents after the plan, per cell
    districts = json.loads((ROOT / inp["districts"]).read_text())
    plan_name = (districts.get("plan") or {}).get("plan") or districts.get("name")
    meta_path = ROOT / inp.get("plan_meta", "plan/plan_meta.json")
    plan_meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
    cap_ha = plan_meta.get("density_cap_per_ha")
    rule_used = Counter()
    res = [0.0] * n
    district_of = {}
    for f in districts["features"]:
        R = f["properties"]["residents"]
        cov = polygon_cells(grid, f["geometry"])
        # cells covered to 75 % or more count as whole cells: the plan insets its
        # polygons by 0.1 m and sets sides on the city boundary back by 10 m, but
        # houses people in whole cells
        sn = {c: (1.0 if s >= 0.75 else s) for c, s in cov.items()}
        today = {c: sn[c] * num(pop[c]) for c in cov}
        t_sum = sum(today.values())
        cell_res = None
        if cap_ha and hp["residents_rule"] == "plan_rule":
            # plan rule: today's residents stay, newcomers fill free room up to the cap
            if R <= t_sum and t_sum > 0:
                cell_res = {c: today[c] * R / t_sum for c in cov}
            else:
                new = R - t_sum
                room = {c: max(0.0, sn[c] * cap_ha * area[c] / 1e4 - today[c]) for c in cov}
                r_sum = sum(room.values())
                if r_sum > 0 and r_sum >= 0.98 * new:
                    cell_res = {c: today[c] + new * room[c] / r_sum for c in cov}
        if cell_res is not None:
            rule_used["plan_rule"] += 1
        else:
            wts = {c: s * num(built[c]) for c, s in cov.items()}
            if sum(wts.values()) <= 0:
                wts = {c: s * area[c] for c, s in cov.items()}
            tot = sum(wts.values())
            cell_res = {c: R * wv / tot for c, wv in wts.items()}
            rule_used["built_surface"] += 1
        for c, v in cell_res.items():
            res[c] += v
            if cov[c] >= 0.5:
                district_of[c] = f["properties"].get("id") or f.get("id")
    res_total = sum(res)
    declared = sum(f["properties"]["residents"] for f in districts["features"])
    assert abs(res_total - declared) < 1, (res_total, declared)
    dens = [res[i] / (area[i] / 1e4) for i in range(n)]

    # -- cells surely inside the city boundary. A boundary export gives edge
    # cells only the part inside; a bounding-box export of the same layers
    # (call id in inp["grid_bbox"], as used by the housing plan) gives the whole
    # cell, so built or population inside / whole is the inside share.
    surely_inside = list(inside)
    bbox_files = sorted((ROOT / "data/raw").glob(inp.get("grid_bbox", "f890881da240e2da_*.tif")))
    if bbox_files:
        nx, bx, mx = read_grid(str(bbox_files[0]))
        ox = round((grid.west - mx["west"]) / grid.px)
        oy = round((mx["north"] - grid.north) / grid.px)
        X = {nm: k for k, nm in enumerate(nx)}
        fb, fp = bx[X["built_surface"]], bx[X["population"]]
        share = [None] * n
        for i in range(n):
            if not inside[i]:
                continue
            y, x = divmod(i, W)
            j = (y + oy) * mx["width"] + (x + ox)
            sh_ = [num(a) / num(b2) for a, b2 in ((built[i], fb[j]), (pop[i], fp[j])) if num(b2) > 0]
            share[i] = max(sh_) if sh_ else None
        # As in the housing plan: unsure = outside or partial, spread through
        # cells without a share (no people, no buildings) that touch an unsure
        # cell. The export measures shares in hundredths, so a cell next to an
        # unsure cell can still lose a sliver of about 5 m; such cells are not
        # heat cells either.
        unsure = [not inside[i] or (share[i] is not None and share[i] < 0.9999) for i in range(n)]
        queue = [i for i in range(n) if unsure[i]]
        while queue:
            y, x = divmod(queue.pop(), W)
            for yy in (y - 1, y, y + 1):
                for xx in (x - 1, x, x + 1):
                    if 0 <= yy < grid.h and 0 <= xx < W:
                        j = yy * W + xx
                        if not unsure[j] and share[j] is None:
                            unsure[j] = True
                            queue.append(j)
        for i in range(n):
            y, x = divmod(i, W)
            near = any(unsure[yy * W + xx] for yy in (y - 1, y, y + 1) for xx in (x - 1, x, x + 1)
                       if 0 <= yy < grid.h and 0 <= xx < W)
            surely_inside[i] = inside[i] and not unsure[i] and not near

    # -- heat cells (the stand-in) and heat spots
    heat = [surely_inside[i] and zone_max[i] == 0 and res[i] > 0
            and dens[i] >= hp["min_residents_per_ha"]
            and built_share[i] >= hp["min_built_share"]
            and tree[i] <= hp["max_tree_share"] for i in range(n)]
    B = hp["group_block_cells"]
    blocks = defaultdict(list)
    for i in range(n):
        if heat[i]:
            y, x = divmod(i, W)
            blocks[(x // B, y // B)].append(i)
    spots = {b: cs for b, cs in blocks.items() if len(cs) >= hp["min_cells_per_spot"]}
    # a heat spot that read_sites reports as reaching outside the boundary is
    # dropped until the bounding-box grid can trim its partial cells
    receipts = read_receipts(ROOT / inp["calllog"])
    outside_spots = {}
    for b in list(spots):
        rec = pick_receipt(receipts, f"SH-H-{b[0]:02d}-{b[1]:02d}",
                           multipolygon(grid, spots[b], dec), ("land_cover",))
        if rec and rec["site"].get("outside_boundary"):
            outside_spots[b] = spots.pop(b)
    spot_of = {c: b for b, cs in spots.items() for c in cs}
    small = {b: cs for b, cs in blocks.items() if b not in spots and b not in outside_spots}

    # -- streets: roads (always, for the crown reference) and the network
    plant_classes = set(st["plant_classes"])
    roads = load_lines(ROOT / inp["roads"], plant_classes)
    road_len = defaultdict(float)
    road_pieces = defaultdict(list)  # cell -> [(line id, name, a, b, m)]
    for fid, cls, name, parts in roads:
        for part in parts:
            for c, a, b, m in line_pieces(grid, part):
                road_len[c] += m
                if heat[c]:
                    road_pieces[c].append((fid, name, a, b, m))
    net_path = ROOT / inp["network"]
    use_network = st["source"] == "network" or (st["source"] == "auto" and net_path.exists())
    net_pieces = defaultdict(list)
    net_road_ids = set()
    net_edges_used = 0
    if use_network:
        road_name = {fid: name for fid, cls, name, parts in roads}
        net_raw = json.loads(net_path.read_text())
        for k, f in enumerate(net_raw["features"]):
            p = f.get("properties") or {}
            rids = p.get("road_ids") or []
            net_road_ids.update(rids)
            if p.get("class") not in plant_classes:
                continue
            g = f.get("geometry") or {}
            if g.get("type") == "LineString":
                parts = [g["coordinates"]]
            elif g.get("type") == "MultiLineString":
                parts = g["coordinates"]
            else:
                continue
            name = next((road_name[r] for r in rids if road_name.get(r)), None)
            fid = str(f.get("id") or p.get("id") or k)
            net_edges_used += 1
            for part in parts:
                for c, a, b, m in line_pieces(grid, part):
                    if heat[c]:
                        net_pieces[c].append(("net:" + fid, name, a, b, m))
    plant_mode = st["plant_mode"] if use_network else "streets"

    # -- crown area per metre of street, from Valencia's own data
    cand = [i for i in range(n) if inside[i] and num(builtup[i]) >= cr["reference_min_builtup_share"]
            and other_green[i] <= cr["reference_max_other_green_share"]
            and road_len[i] >= cr["reference_min_street_m"]]
    cut = pct([tree[i] for i in cand], 100 * (1 - cr["reference_top_share"]))
    ref = [i for i in cand if tree[i] >= cut and tree[i] > 0
           and tree[i] <= cr["reference_max_tree_share"]]
    crown_per_m = sum(tree[i] * area[i] for i in ref) / sum(road_len[i] for i in ref)
    ref_trees = [tree[i] for i in ref]
    cap = pct(ref_trees, 90) if cr["cap_tree_share_after"] == "reference_p90" \
        else float(cr["cap_tree_share_after"])
    shaded_thr = min(ref_trees) if sh["shaded_tree_share"] == "reference_min" \
        else float(sh["shaded_tree_share"])
    bench = float(sh["benchmark_tree_share"])

    # -- plant tree rows in the heat cells of every heat spot
    plant_m = defaultdict(float)
    row_pieces = defaultdict(list)       # spot -> [(line id, a, b)]
    row_names = defaultdict(Counter)     # spot -> street name -> m
    on_network_m = defaultdict(float)
    for c in spot_of:
        if plant_mode == "network":
            pieces = net_pieces[c]
        elif plant_mode == "network_then_streets":
            pieces = net_pieces[c] or road_pieces[c]
        else:  # "streets" or "streets_flag_network"
            pieces = road_pieces[c]
        for fid, name, a, b, m in pieces:
            plant_m[c] += m
            row_pieces[spot_of[c]].append((fid, a, b))
            if name:
                row_names[spot_of[c]][name] += m
            if fid.startswith("net:") or fid in net_road_ids:
                on_network_m[spot_of[c]] += m
    added = {c: min(plant_m[c] * crown_per_m, max(0.0, cap - tree[c]) * area[c])
             for c in plant_m}
    tree_after = list(tree)
    for c, a in added.items():
        tree_after[c] = tree[c] + a / area[c]

    # -- wetlands on freed river-flood land next to heat cells
    freed = json.loads((ROOT / inp["freed_land"]).read_text())
    heat_xy = [grid.xy_m(*grid.center(c)) for c in spot_of]
    reach = math.ceil(wl["max_distance_m"] / (grid.px * grid.ky)) + 1  # in cells

    def near_heat(c):
        """Distance in m from cell c to the nearest heat cell in a heat spot, or None."""
        y, x = divmod(c, W)
        ax, ay = grid.xy_m(*grid.center(c))
        best = None
        for yy in range(max(0, y - reach), min(grid.h, y + reach + 1)):
            for xx in range(max(0, x - reach), min(W, x + reach + 1)):
                if (yy * W + xx) in spot_of:
                    bx, by = grid.xy_m(*grid.center(yy * W + xx))
                    d = math.hypot(ax - bx, ay - by)
                    best = d if best is None or d < best else best
        return best

    wet_ok = {}
    for f in freed["features"]:
        p = f["properties"]
        if not set(p.get("hazards") or []) & set(wl["hazards"]):
            continue
        for c, s in polygon_cells(grid, f["geometry"]).items():
            if s >= 0.5 and num(depth[c]) >= wl["min_flood_depth_m"] and res[c] == 0 \
                    and tree[c] + other_green[c] < wl["max_green_share_today"]:
                d = near_heat(c)
                if d is not None and d <= wl["max_distance_m"]:
                    wet_ok[c] = p.get("id") or f.get("id")
    seen, comps = set(), []
    for c0 in sorted(wet_ok):  # 4-connected pieces of qualifying freed cells
        if c0 in seen:
            continue
        stack, comp = [c0], []
        seen.add(c0)
        while stack:
            c = stack.pop()
            comp.append(c)
            y, x = divmod(c, W)
            for yy, xx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                if 0 <= yy < grid.h and 0 <= xx < W and (yy * W + xx) in wet_ok \
                        and (yy * W + xx) not in seen:
                    seen.add(yy * W + xx)
                    stack.append(yy * W + xx)
        comps.append(comp)
    wetlands = []
    for cells in comps:
        if len(cells) < wl["min_cells"] or not heat_xy:
            continue
        cxy = [grid.xy_m(*grid.center(c)) for c in cells]
        dist = min(math.hypot(a - hx, b - hy) for a, b in cxy for hx, hy in heat_xy)
        if dist > wl["max_distance_m"]:
            continue
        wetlands.append({"freed_ids": sorted({wet_ok[c] for c in cells}), "cells": cells,
                         "dist": dist, "cxy": cxy})
    # residents within the radius (one pass over populated cells)
    pop_cells = [(i, grid.xy_m(*grid.center(i))) for i in range(n) if res[i] > 0]
    for w_ in wetlands:
        rr = wl["nearby_radius_m"]
        xs = [a for a, _ in w_["cxy"]]
        ys = [b for _, b in w_["cxy"]]
        bx0, bx1, by0, by1 = min(xs) - rr, max(xs) + rr, min(ys) - rr, max(ys) + rr
        tot = 0.0
        heat_near = 0.0
        for i, (px_, py_) in pop_cells:
            if not (bx0 <= px_ <= bx1 and by0 <= py_ <= by1):
                continue
            if any(math.hypot(px_ - a, py_ - b) <= rr for a, b in w_["cxy"]):
                tot += res[i]
                if heat[i]:
                    heat_near += res[i]
        w_["near_res"] = tot
        w_["near_heat_res"] = heat_near
    wetlands.sort(key=lambda w: -w["near_heat_res"])
    wetlands_skipped = len(wetlands) - wl["max_count"]
    wetlands = wetlands[:wl["max_count"]]


    # -- totals
    cells_in = [i for i in range(n) if inside[i]]
    area_in = sum(area[i] for i in cells_in)
    tree_city_before = sum(tree[i] * area[i] for i in cells_in) / area_in
    tree_city_after = sum(tree_after[i] * area[i] for i in cells_in) / area_in
    hcells = [c for c in spot_of]
    harea = sum(area[c] for c in hcells)
    tree_heat_before = sum(tree[c] * area[c] for c in hcells) / harea if hcells else 0
    tree_heat_after = sum(tree_after[c] * area[c] for c in hcells) / harea if hcells else 0
    all_heat = [i for i in range(n) if heat[i]]
    res_heat_all = sum(res[i] for i in all_heat)
    res_heat_spots = sum(res[c] for c in hcells)
    shaded_before = sum(res[i] for i in range(n) if res[i] > 0 and tree[i] >= shaded_thr)
    shaded_after = sum(res[i] for i in range(n) if res[i] > 0 and tree_after[i] >= shaded_thr)
    bench_before = sum(res[i] for i in range(n) if res[i] > 0 and tree[i] >= bench)
    bench_after = sum(res[i] for i in range(n) if res[i] > 0 and tree_after[i] >= bench)

    inputs_all = [cid["grid_people_hazards"], cid["grid_land"], cid["roads"], inp["districts"]]

    # -- features and register entries
    features, sites, numbers = [], [], []

    def spot_stats(cs):
        a = sum(area[c] for c in cs)
        th = [num(theight[c]) for c in cs if not math.isnan(theight[c])]
        nd = [num(ndvi[c]) for c in cs if not math.isnan(ndvi[c])]
        return {
            "cells": len(cs),
            "area_m2": round(a),
            "residents_after": round(sum(res[c] for c in cs)),
            "residents_per_ha": round(sum(res[c] for c in cs) / (a / 1e4), 1),
            "residents_today_ghsl": round(sum(num(pop[c]) for c in cs)),
            "built_share": r3(sum(num(built[c]) for c in cs) / a),
            "tree_share_before": r3(sum(tree[c] * area[c] for c in cs) / a),
            "tree_share_after": r3(sum(tree_after[c] * area[c] for c in cs) / a),
            "tree_height_mean_m": r3(sum(th) / len(th)) if th else None,
            "ndvi_mean": r3(sum(nd) / len(nd)) if nd else None,
            "street_m": round(sum(plant_m[c] for c in cs)),
            "crown_m2_added": round(sum(added.get(c, 0.0) for c in cs)),
            "residents_shaded_after": round(sum(res[c] for c in cs if tree_after[c] >= shaded_thr)),
        }

    order = sorted(spots, key=lambda b: -sum(res[c] for c in spots[b]))
    for b in order:
        cs = spots[b]
        key = f"{b[0]:02d}-{b[1]:02d}"
        sid, tid = f"SH-H-{key}", f"SH-T-{key}"
        s = spot_stats(cs)
        names = [nm for nm, _ in row_names[b].most_common(3)]
        rec = pick_receipt(receipts, sid, multipolygon(grid, cs, dec), ("land_cover", "built_surface"))
        check = None
        values_from = "grid"
        if rec:
            site = rec["site"]
            k_ = rec["index"]
            vals = site.get("values") or {}
            ex = site.get("exposure") or {}
            zs = {h: (ex.get(h) or {}).get("zone_share") for h in ZONE_NAMES.values()}
            not_mod = [h for h in ZONE_NAMES.values() if (ex.get(h) or {}).get("modelled") is False]
            part_mod = {h: round((ex.get(h) or {}).get("unmodelled_share"), 3) for h in ZONE_NAMES.values()
                        if (ex.get(h) or {}).get("unmodelled_share")}
            shares = (vals.get("land_cover") or {}).get("shares") or {}
            area_r = site.get("area_m2") or s["area_m2"]
            built_r = (vals.get("built_surface") or {}).get("mean")
            th_r = vals.get("tree_height") or {}
            nd_r = (vals.get("greenness") or {}).get("mean")
            tb = shares.get("tree cover", 0.0)
            check = {"call_id": rec["call_id"], "site_index": k_, "area_m2": round(area_r),
                     "zone_shares": zs, "not_modelled": not_mod, "partly_unmodelled": part_mod,
                     "outside_boundary": site.get("outside_boundary"),
                     "zone_share_max": max([v for v in zs.values() if v is not None] or [None]),
                     "tree_cover_share": tb, "tree_cover_listed": "tree cover" in shares,
                     "built_m2": built_r,
                     "tree_height_mean_m": th_r.get("mean"), "tree_height_note": th_r.get("reason"),
                     "ndvi_mean": nd_r}
            s["tree_share_before"] = r3(tb)
            if built_r is not None:
                s["built_share"] = r3(built_r / area_r)
            s["tree_height_mean_m"] = r3(th_r.get("mean")) if th_r.get("mean") is not None else None
            s["ndvi_mean"] = r3(nd_r) if nd_r is not None else s["ndvi_mean"]
            s["tree_share_after"] = r3(min(1.0, tb + s["crown_m2_added"] / area_r))
            values_from = "read_sites"
        props_common = {"spot": key, "district": f"D-{key}",
                        "receipt": rec["call_id"] if rec else None,
                        "verified": bool(check and check["zone_share_max"] == 0),
                        "values_from": values_from}
        nums_h = [f"shade.{sid}.{k}" for k in ("residents_after", "built_share",
                                               "tree_share_before", "tree_height_mean_m",
                                               "zone_share_max")]
        nums_t = [f"shade.{tid}.{k}" for k in ("street_m", "crown_m2_added", "tree_share_after",
                                               "residents_shaded_after")]
        features.append({"type": "Feature", "id": sid,
                         "geometry": multipolygon(grid, cs, dec),
                         "properties": {"id": sid, "kind": "heat_spot",
                                        "title": f"Heat spot {key}" + (f" ({names[0]})" if names else ""),
                                        **props_common, **s, "check": check,
                                        "numbers": nums_h + nums_t}})
        pieces = sorted(row_pieces[b], key=lambda t: t[0])
        lines = []
        for fid in dict.fromkeys(p[0] for p in pieces):
            lines.extend(chain([(a, bb) for f_, a, bb in pieces if f_ == fid], dec))
        # A heat spot without a plantable street gets no tree-row feature: an empty
        # geometry breaks the sites contract. Its zero values stay in the register.
        if lines:
            features.append({"type": "Feature", "id": tid,
                           "geometry": {"type": "MultiLineString", "coordinates": lines},
                           "properties": {"id": tid, "kind": "tree_row",
                                          "title": f"Tree rows {key}" + (f": {', '.join(names)}" if names else ""),
                                          **props_common, "heat_spot": sid, "streets": names,
                                          "street_m": s["street_m"], "on_network_m": round(on_network_m[b]),
                                          "crown_m2_added": s["crown_m2_added"],
                                          "crown_m2_per_street_m": round(crown_per_m, 2),
                                          "tree_share_before": s["tree_share_before"],
                                          "tree_share_after": s["tree_share_after"],
                                          "residents_after": s["residents_after"],
                                          "residents_shaded_after": s["residents_shaded_after"],
                                          "numbers": nums_t + nums_h}})
        sites.append({"type": "Feature", "id": sid, "geometry": multipolygon(grid, cs, dec),
                      "properties": {"kind": "heat_spot", "note": "shade project: tree rows in a heat spot"}})
        rc = rec["call_id"] if rec else None
        k_ = rec["index"] if rec else None
        p_ = f"payload.sites[{k_}]"
        numbers += [
            entry(f"shade.{sid}.residents_after", s["residents_after"], "residents",
                  f"After the housing plan, {s['residents_after']:,} residents live in the {s['cells']} heat cells of heat spot {key}.",
                  script_source(inputs_all + [inp.get("plan_meta", "plan/plan_meta.json")], "district residents spread over district cells by the plan rule (today's residents stay, newcomers fill free room up to the density cap), summed over the heat cells"), dv),
            entry(f"shade.{sid}.built_share", s["built_share"], "share of ground",
                  f"Buildings cover {s['built_share']:.0%} of the ground in heat spot {key} (GHSL built surface).",
                  script_source([rc], f"{p_}.values.built_surface.mean (m2 in total) / {p_}.area_m2") if rec
                  else script_source([cid["grid_people_hazards"]], "sum of built_surface over the heat cells / their area"), dv),
            entry(f"shade.{sid}.tree_share_before", s["tree_share_before"], "share of ground",
                  f"Tree crowns cover {s['tree_share_before']:.1%} of heat spot {key} today (ESA WorldCover).",
                  ({"call_id": rc, "path": f'{p_}.values.land_cover.shares["tree cover"]'}
                   if check["tree_cover_listed"] else
                   script_source([rc], f'class "tree cover" is absent from {p_}.values.land_cover.shares, so the share is 0'))
                  if rec else script_source([cid["grid_land"]], "area-weighted mean of land_cover:tree cover over the heat cells"), dv),
            entry(f"shade.{sid}.tree_height_mean_m", s["tree_height_mean_m"], "m",
                  f"Where the canopy model finds trees in heat spot {key}, they are {s['tree_height_mean_m']} m high on average (ETH canopy height 2020).",
                  {"call_id": rc, "path": f"{p_}.values.tree_height.mean"} if rec
                  else script_source([cid["grid_land"]], "mean of tree_height over the heat cells with a value"), dv),
            entry(f"shade.{sid}.zone_share_max", check["zone_share_max"] if check else None, "share",
                  f"No counted hazard zone (river, coast, liquefaction, landslide, wildfire) covers any part of heat spot {key}."
                  + (f" Not modelled here: {', '.join(check['not_modelled'])}." if check and check["not_modelled"] else ""),
                  script_source([rc], f"largest zone_share of flood_river, flood_coast, liquefaction, landslide and wildfire in {p_}.exposure; a hazard without data there counts as outside")
                  if rec else None, dv),
            entry(f"shade.{tid}.street_m", s["street_m"], "m",
                  f"Tree rows line {s['street_m']:,} m of street through heat spot {key}.",
                  script_source(inputs_all + ([inp["network"]] if use_network else []),
                                "length of planted street pieces inside the heat cells, cut exactly at cell edges"), dv),
            entry(f"shade.{tid}.crown_m2_added", s["crown_m2_added"], "m2",
                  f"The new tree rows add {s['crown_m2_added']:,} m2 of tree crown in heat spot {key}.",
                  script_source(inputs_all, f"street length x {crown_per_m:.2f} m2 crown per m, capped at tree cover {cap:.2f} per cell"), dv),
            entry(f"shade.{tid}.tree_share_after", s["tree_share_after"], "share of ground",
                  f"With the tree rows, tree crowns cover {s['tree_share_after']:.1%} of heat spot {key}.",
                  script_source(([rc] if rec else []) + inputs_all,
                                f"tree cover today ({'read_sites ' + p_ if rec else 'grid'}) + crown added / area"), dv),
            entry(f"shade.{tid}.residents_shaded_after", s["residents_shaded_after"], "residents",
                  f"{s['residents_shaded_after']:,} residents of heat spot {key} live in a shaded cell once the rows are grown.",
                  script_source(inputs_all, f"residents after the plan in heat cells with tree cover of at least {shaded_thr:.2f} after planting"), dv),
        ]

    used_ids = set()
    for k, w_ in enumerate(wetlands):
        cs = w_["cells"]
        cy_, cx_ = divmod(sorted(cs)[len(cs) // 2], W)
        wid = f"SH-W-{cx_ // B:02d}-{cy_ // B:02d}"
        while wid in used_ids:
            wid += "b"
        used_ids.add(wid)
        w_["freed_id"] = ", ".join(w_["freed_ids"][:3]) + (" ..." if len(w_["freed_ids"]) > 3 else "")
        a = sum(area[c] for c in cs)
        dmean = sum(num(depth[c]) for c in cs) / len(cs)
        wocc = [num(water_occ[c]) for c in cs if not math.isnan(water_occ[c])]
        green_today = sum((tree[c] + other_green[c]) * area[c] for c in cs) / a
        rec = pick_receipt(receipts, wid, multipolygon(grid, cs, dec), ("flood_river", "land_cover"))
        check = None
        if rec:
            site = rec["site"]
            vals = site.get("values") or {}
            ex = site.get("exposure") or {}
            shares = (vals.get("land_cover") or {}).get("shares") or {}
            check = {"call_id": rec["call_id"], "site_index": rec["index"],
                     "area_m2": round(site.get("area_m2") or a),
                     "zone_shares": {h: (ex.get(h) or {}).get("zone_share") for h in ZONE_NAMES.values()},
                     "flood_depth_mean_m": (vals.get("flood_river") or {}).get("mean"),
                     "flood_depth_max_m": (vals.get("flood_river") or {}).get("max"),
                     "green_share_today": sum(v for c_, v in shares.items()
                                              if c_ in ("tree cover",) + OTHER_GREEN)}
            if check["flood_depth_mean_m"] is not None:
                dmean = check["flood_depth_mean_m"]
            green_today = check["green_share_today"]
        props = {"id": wid, "kind": "wetland",
                 "title": f"Retention wetland on freed land {w_['freed_id']}",
                 "freed_land": w_["freed_id"], "cells": len(cs), "area_m2": round(a),
                 "flood_depth_mean_m": r3(dmean),
                 "green_share_today": r3(green_today),
                 "water_occurrence_mean_pct": r3(sum(wocc) / len(wocc)) if wocc else None,
                 "distance_to_heat_m": round(w_["dist"]),
                 "residents_within_m": wl["nearby_radius_m"],
                 "residents_within": round(w_["near_res"]),
                 "heat_residents_within": round(w_["near_heat_res"]),
                 "residents": 0, "receipt": rec["call_id"] if rec else None,
                 "verified": bool(check and (check["zone_shares"].get("flood_river") or 0) > 0),
                 "values_from": "read_sites" if rec else "grid", "check": check,
                 "numbers": [f"shade.{wid}.{x}" for x in ("area_m2", "flood_depth_mean_m",
                                                         "distance_to_heat_m", "residents_within")]}
        features.append({"type": "Feature", "id": wid, "geometry": multipolygon(grid, cs, dec),
                         "properties": props})
        sites.append({"type": "Feature", "id": wid, "geometry": multipolygon(grid, cs, dec),
                      "properties": {"kind": "wetland", "note": "retention wetland on freed flood land"}})
        winputs = [cid["grid_people_hazards"], inp["freed_land"], inp["districts"]]
        p_ = f"payload.sites[{rec['index']}]" if rec else None
        numbers += [
            entry(f"shade.{wid}.area_m2", round(a), "m2",
                  f"Wetland {wid} covers {round(a):,} m2 of freed river-flood land.",
                  script_source(winputs, f"freed cells of {w_['freed_id']} with 1-in-500 river flood depth >= {wl['min_flood_depth_m']} m, within {wl['max_distance_m']} m of a heat cell, less than {wl['max_green_share_today']:.0%} green today"), dv),
            entry(f"shade.{wid}.flood_depth_mean_m", r3(dmean), "m",
                  f"The 1-in-500 river flood stands {dmean:.2f} m deep on average where wetland {wid} goes.",
                  {"call_id": rec["call_id"], "path": f"{p_}.values.flood_river.mean"} if rec
                  and check["flood_depth_mean_m"] is not None else
                  script_source([cid["grid_people_hazards"]], "mean of flood_river depth over the wetland cells"), dv),
            entry(f"shade.{wid}.distance_to_heat_m", round(w_["dist"]), "m",
                  f"Wetland {wid} lies {round(w_['dist']):,} m from the nearest heat cell.",
                  script_source(winputs, "smallest distance between wetland and heat cell centres"), dv),
            entry(f"shade.{wid}.residents_within", round(w_["near_res"]), "residents",
                  f"{round(w_['near_res']):,} residents live within {wl['nearby_radius_m']} m of wetland {wid} after the plan.",
                  script_source(winputs, f"residents after the plan in cells whose centre is within {wl['nearby_radius_m']} m of a wetland cell centre"), dv),
        ]

    wet_area = sum(f["properties"]["area_m2"] for f in features if f["properties"]["kind"] == "wetland")
    totals = {
        "plan": plan_name,
        "residents_declared": declared,
        "residents_rule_districts": dict(rule_used),
        "density_cap_per_ha": cap_ha,
        "heat_cells": len(all_heat),
        "heat_cells_in_spots": len(hcells),
        "heat_spots": len(spots),
        "heat_blocks_too_small": len(small),
        "heat_spots_dropped_outside_boundary": [f"SH-H-{b[0]:02d}-{b[1]:02d}" for b in sorted(outside_spots)],
        "boundary_check": "bounding-box grid" if bbox_files else "read_sites outside_boundary",
        "residents_in_heat_cells": round(res_heat_all),
        "residents_in_heat_cells_share": r3(res_heat_all / declared),
        "residents_in_heat_spots": round(res_heat_spots),
        "street_m_planted": round(sum(plant_m.values())),
        "street_m_on_network": round(sum(on_network_m.values())),
        "crown_m2_added": round(sum(added.values())),
        "crown_m2_per_street_m": round(crown_per_m, 2),
        "crown_reference_cells": len(ref),
        "crown_reference_candidates": len(cand),
        "crown_reference_tree_share_min": r3(min(ref_trees)),
        "crown_reference_tree_share_p90": r3(cap),
        "shaded_tree_share": r3(shaded_thr),
        "tree_share_city_before": round(tree_city_before, 4),
        "tree_share_city_after": round(tree_city_after, 4),
        "tree_share_heat_before": round(tree_heat_before, 4),
        "tree_share_heat_after": round(tree_heat_after, 4),
        "residents_shaded_before": round(shaded_before),
        "residents_shaded_after": round(shaded_after),
        "residents_shaded_share_before": r3(shaded_before / declared),
        "residents_shaded_share_after": r3(shaded_after / declared),
        "benchmark_tree_share": bench,
        "residents_benchmark_before": round(bench_before),
        "residents_benchmark_after": round(bench_after),
        "wetlands": sum(1 for f in features if f["properties"]["kind"] == "wetland"),
        "wetlands_not_kept": max(0, wetlands_skipped),
        "wetland_area_m2": wet_area,
        "streets_source": "network" if use_network else "roads",
        "plant_mode": plant_mode,
        "network_edges_plantable": net_edges_used,
        "receipts_found": sum(1 for f in features if f["properties"].get("receipt")),
        "projects": sum(1 for f in features if f["properties"]["kind"] in ("tree_row", "wetland")),
    }
    tsrc = script_source(inputs_all, "")

    def T(nid, val, unit, text, step, inputs=None):
        numbers.append(entry(f"shade.{nid}", val, unit, text,
                             script_source(inputs or inputs_all, step), dv))

    T("heat_cells", totals["heat_cells"], "cells of 1 ha",
      f"{totals['heat_cells']:,} cells of 100 m are heat cells: at least {hp['min_residents_per_ha']} residents per ha after the plan, buildings on at least {hp['min_built_share']:.0%} of the ground and tree crowns on at most {hp['max_tree_share']:.0%}.",
      "count of cells meeting the three thresholds in systems/shade_config.json")
    T("residents_in_heat_cells", totals["residents_in_heat_cells"], "residents",
      f"After the housing plan, {totals['residents_in_heat_cells']:,} residents ({totals['residents_in_heat_cells_share']:.0%}) live in heat cells.",
      "sum of residents after the plan over the heat cells")
    T("heat_spots", totals["heat_spots"], "heat spots",
      f"The heat cells form {totals['heat_spots']} heat spots of at least {hp['min_cells_per_spot']} cells in the plan's 1 km blocks.",
      "heat cells grouped by 10 x 10 cell block")
    T("crown_m2_per_street_m", totals["crown_m2_per_street_m"], "m2 per m of street",
      f"In Valencia's best-shaded dense blocks today, tree crowns cover {crown_per_m:.1f} m2 per metre of street ({len(ref)} cells).",
      f"dense built-up cells (WorldCover built-up >= {cr['reference_min_builtup_share']}, other green <= {cr['reference_max_other_green_share']}, street >= {cr['reference_min_street_m']} m); top {cr['reference_top_share']:.0%} by tree cover, tree cover <= {cr['reference_max_tree_share']}; sum of tree cover area / sum of street length",
      [cid["grid_land"], cid["roads"]])
    T("street_m_planted", totals["street_m_planted"], "m",
      f"Tree rows line {totals['street_m_planted']:,} m of street through the heat spots.",
      "sum of planted street length in heat cells")
    T("crown_m2_added", totals["crown_m2_added"], "m2",
      f"The tree rows add {totals['crown_m2_added']:,} m2 of tree crown.",
      f"street length x {crown_per_m:.2f} m2 per m, capped at tree cover {cap:.2f} per cell")
    T("tree_share_city_before", totals["tree_share_city_before"], "share of city area",
      f"Tree crowns cover {tree_city_before:.2%} of Valencia today (ESA WorldCover, inside the boundary).",
      "area-weighted mean of land_cover:tree cover over all cells inside the boundary", [cid["grid_land"]])
    T("tree_share_city_after", totals["tree_share_city_after"], "share of city area",
      f"With the tree rows, tree crowns cover {tree_city_after:.2%} of Valencia; greening of freed land is counted separately.",
      "(tree cover area today + crown added) / city area")
    T("tree_share_heat_before", totals["tree_share_heat_before"], "share of heat-spot area",
      f"Tree crowns cover {tree_heat_before:.1%} of the heat spots today.",
      "area-weighted tree cover over the heat cells in heat spots")
    T("tree_share_heat_after", totals["tree_share_heat_after"], "share of heat-spot area",
      f"With the tree rows, tree crowns cover {tree_heat_after:.1%} of the heat spots.",
      "(tree cover area + crown added) / area of the heat cells in heat spots")
    T("shaded_tree_share", totals["shaded_tree_share"], "share of cell area",
      f"A cell counts as shaded from {shaded_thr:.0%} tree cover, the lowest tree cover among Valencia's best-shaded dense blocks today.",
      "minimum tree cover of the crown reference cells", [cid["grid_land"], cid["roads"]])
    T("residents_shaded_before", totals["residents_shaded_before"], "residents",
      f"With today's trees, {totals['residents_shaded_before']:,} residents ({totals['residents_shaded_share_before']:.0%}) would live in a shaded cell after the plan.",
      "residents after the plan in cells with tree cover >= the shade threshold, today's trees")
    T("residents_shaded_after", totals["residents_shaded_after"], "residents",
      f"With the tree rows, {totals['residents_shaded_after']:,} residents ({totals['residents_shaded_share_after']:.0%}) live in a shaded cell.",
      "residents after the plan in cells with tree cover >= the shade threshold, after planting")
    T("residents_benchmark_before", totals["residents_benchmark_before"], "residents",
      f"{totals['residents_benchmark_before']:,} residents would live in a cell with at least 30% tree cover with today's trees (3-30-300 rule, https://doi.org/10.1007/s11676-022-01523-z).",
      "residents after the plan in cells with tree cover >= 0.30, today's trees")
    T("residents_benchmark_after", totals["residents_benchmark_after"], "residents",
      f"With the tree rows, {totals['residents_benchmark_after']:,} residents live in a cell with at least 30% tree cover.",
      "residents after the plan in cells with tree cover >= 0.30, after planting")
    T("wetland_area_m2", totals["wetland_area_m2"], "m2",
      f"{totals['wetlands']} retention wetlands take {totals['wetland_area_m2']:,} m2 of freed river-flood land within {wl['max_distance_m']:,} m of heat spots.",
      "sum of wetland cell areas", [cid["grid_people_hazards"], inp["freed_land"], inp["districts"]])

    # -- write
    out_sys = ROOT / "systems"
    out_sys.mkdir(exist_ok=True)
    meta = {
        "system": "shade",
        "stand_in": "heat cell = residents per ha after the plan >= min, GHSL built share >= min, WorldCover tree cover <= max (systems/shade_config.json)",
        "limits": [
            "Heat in the toolkit (hot_days, cooling_degree_days) is in cells of about 28 km; check_city 9924905561477caa reports the hot_days zone as city-wide. The heat spots are a stand-in from built surface and tree cover, not measured heat.",
            "street_heat is announced in list_layers but not live in data version 2026-12-02b.",
            "ESA WorldCover (10 m, 2021) misses small street trees that it reads as built-up, so tree cover in dense streets is a lower bound.",
            "Residents after the plan per cell are an estimate: district residents spread by GHSL built surface.",
            "Crown area per metre is a city average from today's best-shaded dense blocks; it does not model species, street width or growth time.",
            "Freed-land greening is counted in the green balance of the plan, not here.",
            "Trees cool less in southern Europe: urban tree areas are 0 to 4 K cooler at the surface than continuous urban fabric there, against 8 to 12 K in central Europe (Schwaab et al. 2021, https://doi.org/10.1038/s41467-021-26768-w). The system counts canopy and shaded residents, not degrees.",
            "tree_height (ETH 2020) has no value where no canopy pixel is found; read_sites reports 'no data at this place in the source' for such heat spots.",
            "Pedestrian and living streets get no tree rows because the roads export has no street width; narrow old-town lanes are not shaded by this system.",
        ],
        "config": args.config,
        "inputs": {**inp, "call_ids": cid, "network_used": use_network},
        "totals": totals,
        "small_blocks": {f"{b[0]:02d}-{b[1]:02d}": len(cs) for b, cs in sorted(small.items())},
    }
    fc = {"type": "FeatureCollection", "name": "valencia_shade", "data_version": dv,
          "plan": plan_name, "features": features}
    (out_sys / "shade.geojson").write_text(json.dumps(fc, indent=1, ensure_ascii=False))
    (out_sys / "shade_meta.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False))
    (out_sys / "shade_sites.geojson").write_text(json.dumps(
        {"type": "FeatureCollection", "name": "valencia_shade_sites", "features": sites},
        indent=1, ensure_ascii=False))
    # An entry without a value (no canopy pixel in a heat spot, say) is not
    # registered, so the features must not point to it either.
    no_value = {e["id"] for e in numbers if e["value"] is None}
    numbers = [e for e in numbers if e["value"] is not None]
    numbers, ids, extra = to_register(
        numbers, city="valencia", area="shade", script=SCRIPT,
        command="uv run python -m twin_api.systems.shade (from backend/)",
        outputs=["systems/shade.geojson", "systems/shade_meta.json"],
        fallback=("systems/shade_meta.json", "register_values"))
    for f in features:
        f["properties"]["numbers"] = [ids.get(n, n) for n in f["properties"].get("numbers", [])
                                      if n not in no_value]
    (out_sys / "shade.geojson").write_text(json.dumps(fc, indent=1, ensure_ascii=False))
    if extra:
        meta["register_values"] = extra
        (out_sys / "shade_meta.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False))
    nd = ROOT / "data/numbers.d"
    nd.mkdir(parents=True, exist_ok=True)
    (nd / "shade.json").write_text(json.dumps({"area": "shade", "numbers": numbers}, indent=1, ensure_ascii=False))
    pts = sum(sum(len(r[0]) for r in f["geometry"]["coordinates"]) for f in sites)
    print(json.dumps({"totals": totals, "sites": len(sites), "site_points": pts,
                      "register_entries": len(numbers)}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
