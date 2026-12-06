"""Housing plan v0 for Valencia: every resident housed outside the counted zones.

Inputs (all in data/raw, from the call log): the 100 m grid with population,
built surface and the counted zone bands (export_grid 6b9539797ece4388), and
the 100 m land-cover grid (export_grid 28b471bd4bc88dc6). Both grids share
one cell layout.

Rules:
- A cell is safe when every counted zone band is 0 (river, coast,
  liquefaction, landslide, wildfire). Heat and quake shaking are not counted.
- Everyone in a cell that touches a zone moves, and so does everyone in a
  cell that lies partly outside the city boundary (a whole-cell polygon would
  reach outside it). The inside share comes from comparing the boundary
  export with a bounding-box export of the same layers (f890881da240e2da);
  below 0.995 a cell counts as partly outside.
- Residents move to safe interior cells that are already built: GHSL built
  surface above 0, WorldCover built-up share at least 0.5 and green share
  (tree, shrub, grass, crop, wetland, mangrove, moss) below 0.5. Never onto
  green land.
- v0f: no receiving cell south of today's Turia channel (OSM "Riu Túria",
  export_features 9800863458d2fb85) and none on port land (polygon traced on
  the PNOA aerial photo, backend/twin_api/datacheck/geo.py). South of the
  channel the Rambla del Poyo (422.3 km2, below the 500 km2 that the river
  model computes) flooded La Torre on 29 October 2024; the port holds
  container terminals, a car terminal and a tank farm.
- No cell may exceed the density cap. The cap starts at the 90th percentile
  of residents per hectare over today's populated interior cells (the
  density of the densest tenth of Valencia's cells, v0e). If the receiving
  cells cannot take everyone who moves at that cap, the cap is the lowest
  value, rounded up to 0.1, at which they can. Cells already above it keep
  their residents and take nobody new.
- Allocation: source cells are served in order of the distance to their
  nearest receiving cell, farthest first, so the remote villages in the
  south get the nearest safe built land before anyone else; ties go to the
  larger source. Each source fills the nearest receiving cells that still
  have room. (Largest-first, used in v0b, sent El Perellonet 20.3 km
  although eligible land starts at 16.5 km.)
- Districts: housing cells grouped in blocks of 10 x 10 cells; geometry is a
  MultiPolygon of 100 m cell rectangles, inset by 0.1 m so no polygon edge
  touches a neighbouring zone cell. Cell sides that face a cell not surely
  inside the boundary (partial, outside or without data) are set back 10 m,
  because the export finds partial cells on a 10 x 10 sub-grid and can miss
  a sliver near the edge. Declared residents are rounded with the
  largest-remainder method so they add up to the check_city population.
- built_m2 is today's GHSL built surface (footprint) of the district's cells:
  new homes go up, not out.

Usage: uv run python -m twin_api.plan.build (from backend/) [--sample N]
Outputs: plan/districts.geojson, plan/freed_land.geojson, plan/moves.json,
plan/plan_meta.json, plan/cells.csv (with --sample N only the first N districts are written).
"""
from __future__ import annotations

import csv
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

from ..datacheck.geo import (PORT_POLYGON, PORT_SOURCE, WATERWAYS_CALL, in_port,
                             south_of_channel, turia_line)
from ..grid import COMPARED, num, read_grid

from ..paths import REPO_ROOT as ROOT
PLAN = ROOT / "plan"
GRID_A = ROOT / "data/raw/6b9539797ece4388_export-grid-population-built-surface-flo.tif"
GRID_B = ROOT / "data/raw/28b471bd4bc88dc6_export-grid-land-cover-elevation-slope-s.tif"
GRID_BBOX = ROOT / "data/raw/f890881da240e2da_export-grid-population-built-surface.tif"
PARTIAL_BELOW = 0.995  # inside share under which a cell counts as partly outside
SOURCES = {
    "grid_people_hazards": "6b9539797ece4388",
    "grid_land_cover": "28b471bd4bc88dc6",
    "grid_bbox_for_inside_share": "f890881da240e2da",
    "check_city": "9924905561477caa",
    "boundary_find_place": "6d3ee25abd3381f0",
    "boundary_ref": "e39384d8b7900f24",
    "waterways_turia_channel": WATERWAYS_CALL,
}
VERSION = "v0f"
# v0f rules on receiving cells; twin_api.datacheck.findings switches them off to
# rebuild v0e in a temporary folder for the before-and-after counts.
EXCLUDE_V0F = True
POPULATION_2025 = 860025  # check_city 9924905561477caa reports 860,025.26
CAP_PERCENTILE = 90
BLOCK = 10
INSET = 1e-6  # degrees, about 0.1 m
SETBACK_M = 10.0  # metres, on cell sides that face a cell not surely inside the boundary
GREEN = ("tree cover", "shrubland", "grassland", "cropland", "wetland", "mangroves",
         "moss and lichen")
USE = {
    "flood_river:in_zone": "floodable river park",
    "flood_coast": "tidal shoreline and dune park",
    "wildfire:in_zone": "irrigated fire break with orchards",
    "liquefaction:in_zone": "park on soft ground",
    "landslide:in_zone": "slope forest",
}


def largest_remainder(values: dict, total: int, limit: dict | None = None) -> dict:
    """Round to integers that add up to total. Keys whose next integer would
    pass their limit are rounded up only when no other key is left."""
    floors = {k: math.floor(v) for k, v in values.items()}
    rest = total - sum(floors.values())
    order = sorted(values, key=lambda k: values[k] - floors[k], reverse=True)
    if limit:
        order = ([k for k in order if floors[k] + 1 <= limit[k] + 1e-9]
                 + [k for k in order if floors[k] + 1 > limit[k] + 1e-9])
    for k in order[:rest]:
        floors[k] += 1
    return floors


def serve_order(sources, need: dict, receive, width: int, kx: float, ky: float,
                nearest_fn=None) -> tuple:
    """The plan's serving order: sources by the distance to their nearest receiving
    cell, farthest first; ties go to the larger source (larger need). ``nearest_fn(s)``,
    when given, must return the same (squared distance, cell) as the minimum over
    ``receive``. Returns the order and the nearest receiving cell per source."""
    def d2(a, b):
        (ay, ax), (by, bx_) = divmod(a, width), divmod(b, width)
        return ((ax - bx_) * kx) ** 2 + ((ay - by) * ky) ** 2

    if nearest_fn is None:
        nearest = {s: min((d2(s, r), r) for r in receive) for s in sources}
    else:
        nearest = {s: nearest_fn(s) for s in sources}
    return sorted(sources, key=lambda s: (nearest[s][0], need[s]), reverse=True), nearest


def fill_nearest(order, need: dict, receive, room: dict, width: int, kx: float, ky: float,
                 candidates=None) -> list:
    """The plan's allocation rule: each source, in the given order, fills the nearest
    receiving cells that still have room (ties by cell index). ``room`` is changed in
    place. ``candidates(s)``, when given, must yield (squared distance, cell) pairs of the
    receiving cells with room in the same order as the full sort; it lets a caller with
    few sources skip sorting every receiving cell. Returns legs (source, cell, residents,
    metres) and the residents left over per source when the room runs out."""
    rxy = {r: divmod(r, width) for r in receive}
    legs, left = [], {}
    for s in order:
        need_s = need[s]
        sy, sx = divmod(s, width)
        if candidates is None:
            cand = sorted((((rxy[r][1] - sx) * kx) ** 2 + ((rxy[r][0] - sy) * ky) ** 2, r)
                          for r in receive if room[r] > 0)
        else:
            cand = candidates(s)
        for dd, r in cand:
            if need_s <= 1e-9:
                break
            if room[r] <= 0:
                continue
            take = min(need_s, room[r])
            room[r] -= take
            need_s -= take
            legs.append((s, r, take, math.sqrt(dd)))
        if need_s > 1e-6:
            left[s] = need_s
    return legs, left


def rectangles(cells: set, width: int):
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
    return [(x0, y0, x1, y1) for (x0, y0, x1, y1) in done]


def main(argv) -> int:
    sample = int(argv[argv.index("--sample") + 1]) if "--sample" in argv else None
    na, ba, ma = read_grid(str(GRID_A))
    nb, bb, mb = read_grid(str(GRID_B))
    assert all(ma[k] == mb[k] for k in ("width", "height", "pixel_deg", "west", "north"))
    width, height = ma["width"], ma["height"]
    px, west, north = ma["pixel_deg"], ma["west"], ma["north"]
    A = {n: i for i, n in enumerate(na)}
    B = {n: i for i, n in enumerate(nb)}
    n_cells = width * height
    pop, built = ba[A["population"]], ba[A["built_surface"]]
    counted = [h for h in COMPARED if h in A]
    inside = [not math.isnan(v) for v in pop]
    zone = [max(num(ba[A[h]][i]) for h in counted) for i in range(n_cells)]
    builtup = bb[B["land_cover:built-up"]]
    green = [sum(num(bb[B["land_cover:" + g]][i]) for g in GREEN) for i in range(n_cells)]

    def area_ha(i):
        lat = north - (i // width + 0.5) * px
        return (px * 111320 * math.cos(math.radians(lat))) * (px * 110574) / 1e4

    # Cells partly outside the boundary: the boundary export counts only the
    # part inside, the bounding-box export the whole cell; their ratio is the
    # share inside. Cells without people or buildings in either export do not
    # matter here, because they are neither homes nor receiving cells.
    nx, bx, mx = read_grid(str(GRID_BBOX))
    assert mx["pixel_deg"] == px
    ox, oy = round((west - mx["west"]) / px), round((mx["north"] - north) / px)
    X = {n: i for i, n in enumerate(nx)}
    full_pop, full_built = bx[X["population"]], bx[X["built_surface"]]

    def inside_share(i):
        y, x = divmod(i, width)
        j = (y + oy) * mx["width"] + (x + ox)
        shares = [num(a) / num(b) for a, b in ((built[i], full_built[j]), (pop[i], full_pop[j]))
                  if num(b) > 0]
        return max(shares) if shares else None

    shares = [inside_share(i) if inside[i] else None for i in range(n_cells)]
    edge = [inside[i] and shares[i] is not None and shares[i] < PARTIAL_BELOW
            for i in range(n_cells)]
    # The export measures coverage on a 10 x 10 sub-grid (shares are whole
    # hundredths), so a cell reported as fully inside can still lose a sliver
    # within about 5 m of its edge to the exact boundary that read_sites uses.
    # Not surely inside: cells outside, partial cells, and cells without
    # people or buildings (no share to read) that connect through other such
    # cells to an outside or partial cell. Empty cells enclosed by fully
    # inside cells (parks, the old riverbed) count as inside.
    unsure = [not inside[i] or (shares[i] is not None and shares[i] < 0.9999)
              for i in range(n_cells)]
    queue = [i for i in range(n_cells) if unsure[i]]
    while queue:
        y, x = divmod(queue.pop(), width)
        for yy in (y - 1, y, y + 1):
            for xx in (x - 1, x, x + 1):
                if 0 <= yy < height and 0 <= xx < width:
                    j = yy * width + xx
                    if not unsure[j] and shares[j] is None:
                        unsure[j] = True
                        queue.append(j)
    sure_in = [not u for u in unsure]
    dens = sorted(num(pop[i]) / area_ha(i) for i in range(n_cells)
                  if inside[i] and not edge[i] and num(pop[i]) > 0)
    cap_p90 = dens[int(round(CAP_PERCENTILE / 100 * (len(dens) - 1)))]

    stay = {i for i in range(n_cells)
            if inside[i] and not edge[i] and zone[i] == 0 and num(pop[i]) > 0}
    turia = turia_line()

    def centre(i):
        y, x = divmod(i, width)
        return west + (x + 0.5) * px, north - (y + 0.5) * px

    eligible_v0e = [i for i in range(n_cells)
                    if inside[i] and not edge[i] and zone[i] == 0 and num(built[i]) > 0
                    and num(builtup[i]) >= 0.5 and green[i] < 0.5]
    excluded = {}
    for i in (eligible_v0e if EXCLUDE_V0F else []):
        lon, lat = centre(i)
        if south_of_channel(lon, lat, turia):
            excluded[i] = "south_of_turia_channel"
        elif in_port(lon, lat):
            excluded[i] = "port_land"
    receive = [i for i in eligible_v0e if i not in excluded]
    sources = [i for i in range(n_cells)
               if inside[i] and num(pop[i]) > 0 and (zone[i] > 0 or edge[i])]

    # Lowest cap at which the receiving cells take everyone who moves: room is
    # max(0, cap x area - residents today) per cell, which grows with the cap.
    need_total = sum(num(pop[s]) for s in sources)

    def room_at(c):
        return sum(max(0.0, c * area_ha(i) - num(pop[i])) for i in receive)
    lo_c, hi_c = 0.0, max(num(pop[i]) / area_ha(i) for i in receive) + need_total
    for _ in range(100):
        mid = (lo_c + hi_c) / 2
        lo_c, hi_c = (mid, hi_c) if room_at(mid) < need_total else (lo_c, mid)
    cap_min = hi_c
    cap = max(cap_p90, math.ceil(cap_min * 10) / 10)
    cap_rank = sum(1 for d in dens if d <= cap) / len(dens) * 100
    room = {i: max(0.0, cap * area_ha(i) - num(pop[i])) for i in receive}
    rxy = {i: divmod(i, width) for i in receive}
    lat0 = math.radians(north - height * px / 2)
    kx, ky = px * 111320 * math.cos(lat0), px * 110574  # metres per cell step

    def d2(a, b):
        (ay, ax), (by, bx_) = divmod(a, width), divmod(b, width)
        return ((ax - bx_) * kx) ** 2 + ((ay - by) * ky) ** 2

    need = {s: num(pop[s]) for s in sources}
    order, nearest = serve_order(sources, need, receive, width, kx, ky)

    moved_in = defaultdict(float)
    flows = defaultdict(float)  # (source block, target block) -> residents
    leg = defaultdict(float)  # source -> longest move in metres
    dist_sum = moved_total = max_dist = 0.0
    legs, left = fill_nearest(order, need, receive, room, width, kx, ky)
    if left:
        raise SystemExit(f"capacity exhausted with {sum(left.values()):.0f} residents left")
    for s, r, take, d in legs:
        sy, sx = divmod(s, width)
        moved_in[r] += take
        dist_sum += take * d
        moved_total += take
        max_dist = max(max_dist, d)
        leg[s] = max(leg[s], d)
        ry, rx = rxy[r]
        flows[((sx // BLOCK, sy // BLOCK), (rx // BLOCK, ry // BLOCK))] += take

    # Density check: the cap limits move-ins only. No receiving cell may end
    # above it, and cells above it today keep their residents but take nobody.
    hot = {i for i in stay if num(pop[i]) / area_ha(i) > cap}
    after = {r: (num(pop[r]) if r in stay else 0.0) + v for r, v in moved_in.items() if v > 0}
    pushed = [r for r, v in after.items() if v / area_ha(r) > cap + 1e-6]
    if pushed or any(moved_in.get(i, 0) > 0 for i in hot):
        raise SystemExit(f"density cap broken in {len(pushed)} receiving cells")

    def lonlat(i):
        y, x = divmod(i, width)
        return [round(west + (x + 0.5) * px, 5), round(north - (y + 0.5) * px, 5)]

    housing = stay | {i for i, v in moved_in.items() if v > 0}
    cell_res = {i: (num(pop[i]) if i in stay else 0.0) + moved_in.get(i, 0.0) for i in housing}
    blocks = defaultdict(set)
    for i in housing:
        y, x = divmod(i, width)
        blocks[(x // BLOCK, y // BLOCK)].add(i)
    res_float = {b: sum(cell_res[i] for i in cs) for b, cs in blocks.items()}
    # A district may hold cap x area, plus what its cells above the cap hold
    # today beyond that; rounding to whole residents must not pass it.
    allowed = {b: sum(max(cap * area_ha(i), cell_res[i]) for i in cs) for b, cs in blocks.items()}
    res_int = largest_remainder(res_float, POPULATION_2025, allowed)

    def rect_ring(x0, y0, x1, y1):
        lon0, lon1 = west + x0 * px + INSET, west + (x1 + 1) * px - INSET
        lat1, lat0_ = north - y0 * px - INSET, north - (y1 + 1) * px + INSET
        r = [[lon0, lat0_], [lon1, lat0_], [lon1, lat1], [lon0, lat1], [lon0, lat0_]]
        return [[[round(a, 7), round(b, 7)] for a, b in r]]

    def setback_sides(i):
        """Sides (north, south, west, east) that face a cell not surely inside."""
        y, x = divmod(i, width)

        def ok(yy, xx):
            return 0 <= yy < height and 0 <= xx < width and sure_in[yy * width + xx]
        return (not (ok(y - 1, x - 1) and ok(y - 1, x) and ok(y - 1, x + 1)),
                not (ok(y + 1, x - 1) and ok(y + 1, x) and ok(y + 1, x + 1)),
                not (ok(y - 1, x - 1) and ok(y, x - 1) and ok(y + 1, x - 1)),
                not (ok(y - 1, x + 1) and ok(y, x + 1) and ok(y + 1, x + 1)))

    def setback_ring(x0, y0, x1, y1, n, s, w, e):
        """Rectangle of cells x0..x1, y0..y1; a side moves in by SETBACK_M when
        any cell on that side faces a cell not surely inside. A flag on a
        side inside the rectangle can only come from a diagonal neighbour
        outside it, and the rectangle's own side next to that corner is then
        set back as well."""
        lat = north - ((y0 + y1) / 2 + 0.5) * px
        dlon = SETBACK_M / (111320 * math.cos(math.radians(lat)))
        dlat = SETBACK_M / 110574
        lon0 = west + x0 * px + (dlon if w else INSET)
        lon1 = west + (x1 + 1) * px - (dlon if e else INSET)
        lat1 = north - y0 * px - (dlat if n else INSET)
        lat0_ = north - (y1 + 1) * px + (dlat if s else INSET)
        r = [[lon0, lat0_], [lon1, lat0_], [lon1, lat1], [lon0, lat1], [lon0, lat0_]]
        return [[[round(a, 7), round(b, 7)] for a, b in r]]

    features = []
    setback_cells = 0
    for b in sorted(blocks, key=lambda k: (k[1], k[0])):
        cs = blocks[b]
        sides = {i: setback_sides(i) for i in cs}
        rings = []
        for x0, y0, x1, y1 in rectangles(cs, width):
            cols, rows = range(x0, x1 + 1), range(y0, y1 + 1)
            rings.append(setback_ring(
                x0, y0, x1, y1,
                any(sides[y0 * width + x][0] for x in cols),
                any(sides[y1 * width + x][1] for x in cols),
                any(sides[y * width + x0][2] for y in rows),
                any(sides[y * width + x1][3] for y in rows)))
        plain = {i for i in cs if not any(sides[i])}
        setback_cells += len(cs - plain)
        area = sum(area_ha(i) for i in cs) * 1e4
        today = sum(num(pop[i]) for i in cs if i in stay)
        new = sum(moved_in.get(i, 0.0) for i in cs)
        fid = f"D-{b[0]:02d}-{b[1]:02d}"
        features.append({
            "type": "Feature", "id": fid,
            "geometry": {"type": "MultiPolygon", "coordinates": rings},
            "properties": {
                "id": fid,
                "residents": res_int[b],
                "built_m2": round(sum(num(built[i]) for i in cs)),
                "receipt": None,
                "verified": False,
                "residents_today": round(today),
                "residents_moved_in": round(new),
                "cells": len(cs),
                "area_m2": round(area),
                "density_per_ha": round(res_int[b] / (area / 1e4), 1),
                "cells_above_cap_today": sum(1 for i in cs if i in hot),
                "cells_set_back_from_boundary": len(cs - plain),
                "vertices": 5 * len(rings),
            },
        })

    PLAN.mkdir(exist_ok=True)
    meta_props = {"plan": "valencia_housing_v0", "version": VERSION, "sources": SOURCES,
                  "geometry": "MultiPolygon of 100 m grid cells, inset 0.1 m; "
                              "sides facing the city boundary set back 10 m"}
    if sample:
        out = {"type": "FeatureCollection", "name": "valencia_housing_v0_districts_sample",
               "plan": meta_props, "features": features[:sample]}
        (PLAN / "districts.geojson").write_text(json.dumps(out, indent=1))
        print(f"sample with {sample} districts -> plan/districts.geojson")
        return 0

    # freed land: every cell touching a zone that held residents or buildings
    freed = defaultdict(set)
    freed_haz = {}
    for i in range(n_cells):
        if inside[i] and zone[i] > 0 and (num(pop[i]) > 0 or num(built[i]) > 0):
            haz = tuple(h for h in counted if num(ba[A[h]][i]) > 0)
            y, x = divmod(i, width)
            freed[((x // BLOCK, y // BLOCK), haz)].add(i)
            freed_haz[i] = haz
    freed_features = []
    for (b, haz), cs in sorted(freed.items(), key=lambda kv: (kv[0][0][1], kv[0][0][0], kv[0][1])):
        fid = f"F-{b[0]:02d}-{b[1]:02d}-" + "+".join(h.split(":")[0] for h in haz)
        freed_features.append({
            "type": "Feature", "id": fid,
            "geometry": {"type": "MultiPolygon",
                         "coordinates": [rect_ring(*r) for r in rectangles(cs, width)]},
            "properties": {
                "id": fid, "residents": 0, "built_m2": 0,
                "hazards": [h.split(":")[0] for h in haz],
                "new_use": " / ".join(USE.get(h, "green space") for h in haz),
                "residents_before": round(sum(num(pop[i]) for i in cs)),
                "built_m2_before": round(sum(num(built[i]) for i in cs)),
                "cells": len(cs),
                "area_m2": round(sum(area_ha(i) for i in cs) * 1e4),
            },
        })

    (PLAN / "districts.geojson").write_text(json.dumps(
        {"type": "FeatureCollection", "name": "valencia_housing_v0_districts",
         "plan": meta_props, "features": features}, indent=1))
    (PLAN / "freed_land.geojson").write_text(json.dumps(
        {"type": "FeatureCollection", "name": "valencia_housing_v0_freed_land",
         "plan": meta_props, "features": freed_features}, indent=1))
    (PLAN / "moves.json").write_text(json.dumps(
        [{"from_block": f"{a[0]:02d}-{a[1]:02d}", "to_block": f"{c[0]:02d}-{c[1]:02d}",
          "residents": round(v)} for (a, c), v in sorted(flows.items()) if round(v) > 0],
        indent=1))
    block_ha = {b: sum(area_ha(i) for i in cs) for b, cs in blocks.items()}
    over_cap = [b for b in blocks if res_int[b] > cap * block_ha[b] + 1e-9]
    pga_max = max(v for i, v in enumerate(ba[A["quake_pga"]])
                  if inside[i] and not math.isnan(v))
    bands = [(0, 1000), (1000, 2000), (2000, 5000), (5000, 10000), (10000, 15000), (15000, None)]
    far = max(sources, key=lambda s: (leg[s], num(pop[s])))
    safe_built = [i for i in range(n_cells)
                  if inside[i] and not edge[i] and zone[i] == 0 and num(built[i]) > 0]
    nearer = sorted((d2(far, i), i) for i in safe_built
                    if d2(far, i) < nearest[far][0])
    long_moves = sorted((s for s in sources if num(pop[s]) >= 1),
                        key=lambda s: leg[s], reverse=True)[:5]
    meta = {
        **meta_props,
        "rules": [
            "A cell is safe when it lies outside all five counted zones: river flood, "
            "coastal flood, liquefaction, landslide and wildfire (list_layers e4ed8844b6adfe00).",
            "Everyone in a cell that touches a counted zone or lies partly outside the city "
            "boundary moves. Everyone in a safe interior cell stays.",
            "People move only onto safe interior cells that are already built "
            "(GHSL built surface above 0, WorldCover built-up share at least 0.5) "
            "and not green (green share below 0.5). No new land is built on.",
            "v0f: nobody moves onto a cell south of today's Turia channel (OSM Riu Túria, "
            f"export_features {WATERWAYS_CALL}) or onto port land. South of the channel the "
            "Rambla del Poyo, a catchment of 422.3 km2 that the toolkit's river model leaves out "
            "(it computes catchments of 500 km2 and more), flooded La Torre on 29 October 2024. "
            "The port holds container terminals, a car terminal and a tank farm (PNOA aerial photo).",
            (f"The density cap of {cap:.1f} residents per hectare is the density of the densest "
             f"tenth of Valencia's populated cells today (90th percentile over {len(dens)} cells), "
             "as in v0e. Without the cells south of the channel and on port land the receiving "
             f"cells still have room for {room_at(cap_p90):.0f} residents at this cap, more than "
             f"the {need_total:.0f} who move; the lowest cap at which everyone fits would be "
             f"{cap_min:.1f}. "
             if cap == cap_p90 else
             f"The density cap of {cap:.1f} residents per hectare is the lowest cap, rounded up to "
             "0.1, at which the remaining receiving cells take everyone who moves. The cap of v0e, "
             f"{cap_p90:.1f}, is the density of the densest tenth of Valencia's populated cells "
             f"today (90th percentile over {len(dens)} cells); without the cells south of the "
             f"channel and on port land it leaves {need_total - room_at(cap_p90):.0f} residents "
             f"without room. {cap:.1f} is the {cap_rank:.1f}th percentile of today's densities. ")
            + "The cap limits move-ins only: a receiving cell is filled up to the cap and no further.",
            f"{len(hot)} safe cells are already denser than the cap today (up to "
            f"{max(num(pop[i]) / area_ha(i) for i in hot):.1f} per hectare). Their residents stay "
            "and they take nobody new. A district above the cap is above it only because it "
            "contains such cells.",
            "Source cells are served by how far their nearest receiving cell is, farthest first, "
            "and each fills the nearest receiving cells that still have room.",
            "Where read_sites reports liquefaction as not modelled (the layer has no data under "
            "the polygon), the district counts as outside the liquefaction zone if quake_pga is "
            "modelled there with zone share 0: the zone needs quake_pga of at least 0.1 g, and "
            f"the highest quake_pga inside Valencia is {pga_max:.4f} g.",
            "Housing polygons are the district's 100 m grid cells. A cell side that faces a cell "
            "not surely inside the city boundary is set back 10 m, so that no polygon reaches "
            "outside the boundary that read_sites tests against.",
        ],
        "liquefaction_gap_rule": {
            "rule": "A district where read_sites reports liquefaction as not modelled counts as "
                    "outside the liquefaction zone if quake_pga is modelled there with zone share 0.",
            "in_zone_rule": "liquefaction is high or very high (codes 4, 5) and quake_pga >= 0.1",
            "in_zone_rule_source": "list_layers e4ed8844b6adfe00",
            "max_quake_pga_g_in_city": round(pga_max, 4),
            "max_quake_pga_source": "export_grid 6b9539797ece4388, band quake_pga, cells inside the boundary",
            "check_city": "9924905561477caa: quake_pga zone share 0; liquefaction not modelled "
                          "for 2.61% of residents",
            "read_sites": "plan/verification.json, quake_pga_check",
            "decision": "Orchestration, 5 December 2026, provisional (Peter and Johannes can overturn it)",
        },
        "density_check": {
            "cap_per_ha": round(cap, 1),
            "receiving_cells_above_cap_after_moves": len(pushed),
            "max_receiving_cell_density_after_moves_per_ha":
                round(max(v / area_ha(r) for r, v in after.items()), 1),
            "cells_above_cap_today_kept_without_move_ins": len(hot),
            "max_cell_density_today_per_ha": round(max(num(pop[i]) / area_ha(i) for i in hot), 1),
            "districts_above_cap": len(over_cap),
            "districts_above_cap_without_cells_above_cap_today":
                sum(1 for b in over_cap if not blocks[b] & hot),
            "districts_above_allowed_after_rounding":
                sum(1 for b in blocks if res_int[b] > allowed[b] + 1e-9),
        },
        "long_moves": {
            "residents_by_distance_to_nearest_receiving_cell_m": {
                f"{a}-{b}" if b else f"{a}+": round(sum(
                    num(pop[s]) for s in sources
                    if a <= math.sqrt(nearest[s][0]) < (b or float("inf"))))
                for a, b in bands},
            "longest_moves": [{
                "source_lonlat": lonlat(s), "residents": round(num(pop[s])),
                "zones": [h.split(":")[0] for h in counted if num(ba[A[h]][s]) > 0] or ["edge"],
                "move_m": round(leg[s]),
                "nearest_receiving_cell_m": round(math.sqrt(nearest[s][0])),
                "nearest_receiving_cell_lonlat": lonlat(nearest[s][1]),
            } for s in long_moves],
            "safe_built_cells_nearer_than_nearest_receiving_cell": [{
                "lonlat": lonlat(i), "distance_m": round(math.sqrt(dd)),
                "built_m2": round(num(built[i])), "builtup_share": round(num(builtup[i]), 2),
                "green_share": round(green[i], 2), "residents": round(num(pop[i])),
            } for dd, i in nearer],
            "safe_built_cells_nearer_for": lonlat(far),
        },
        "density_cap_per_ha": round(cap, 1),
        "density_cap_rule": (f"lowest cap, rounded up to 0.1, at which the receiving cells take "
                             f"everyone who moves; at least P{CAP_PERCENTILE} of residents per ha "
                             f"over {len(dens)} populated interior cells"),
        "density_cap_derivation": {
            "p90_per_ha": round(cap_p90, 1),
            "residents_moving": round(need_total),
            "room_at_p90": round(room_at(cap_p90)),
            "residents_without_room_at_p90": round(max(0.0, need_total - room_at(cap_p90))),
            "lowest_cap_that_fits_per_ha": round(cap_min, 3),
            "cap_per_ha": round(cap, 1),
            "room_at_cap": round(room_at(cap)),
            "cap_percentile_of_today": round(cap_rank, 1),
            "populated_interior_cells": len(dens),
            "method": "bisection on the room max(0, cap x area - residents today) summed over "
                      "the receiving cells, against the residents of all source cells",
        },
        "receiving_cell_exclusions": {
            "eligible_cells_by_v0e_rule": len(eligible_v0e),
            "south_of_turia_channel_cells": sum(1 for v in excluded.values()
                                                if v == "south_of_turia_channel"),
            "port_land_cells": sum(1 for v in excluded.values() if v == "port_land"),
            "eligible_cells_v0f": len(receive),
            "south_of_turia_channel_rule": (
                "cell centre south of the OSM way Riu Túria at its longitude; east of the mouth, "
                f"south of the mouth's latitude (export_features {WATERWAYS_CALL})"),
            "south_of_turia_channel_reason": (
                "Rambla del Poyo, 422.3 km2 (CEDEX, via es.wikipedia Rambla del Poyo), below the "
                "500 km2 the toolkit's river model computes (list_layers e4ed8844b6adfe00); it "
                "flooded La Torre on 29 October 2024 (Ultima Hora 30 October 2024; Maldita "
                "8 November 2024)"),
            "port_land_rule": "cell centre inside port_polygon_lonlat",
            "port_polygon_lonlat": [list(p) for p in PORT_POLYGON],
            "port_polygon_source": PORT_SOURCE,
        },
        "population_declared": sum(f["properties"]["residents"] for f in features),
        "population_grid": round(sum(num(pop[i]) for i in range(n_cells) if inside[i]), 2),
        "residents_moved": round(moved_total),
        "residents_moved_from_zone_cells": round(sum(num(pop[i]) for i in sources if zone[i] > 0)),
        "residents_moved_from_safe_edge_cells": round(sum(num(pop[i]) for i in sources if zone[i] == 0)),
        "move_distance_mean_m": round(dist_sum / moved_total) if moved_total else 0,
        "move_distance_max_m": round(max_dist),
        "receiving_cells_used": sum(1 for v in moved_in.values() if v > 0),
        "receiving_cells_eligible": len(receive),
        "districts": len(features),
        "district_vertices_total": sum(f["properties"]["vertices"] for f in features),
        "cells_set_back_from_boundary": setback_cells,
        "freed_features": len(freed_features),
        "freed_cells": len(freed_haz),
        "freed_area_m2": sum(f["properties"]["area_m2"] for f in freed_features),
        "freed_built_m2_before": sum(f["properties"]["built_m2_before"] for f in freed_features),
        "max_district_density_per_ha": max(f["properties"]["density_per_ha"] for f in features),
    }
    (PLAN / "plan_meta.json").write_text(json.dumps(meta, indent=1))

    # One row per grid cell inside the boundary, for any later use (twin,
    # film, network, systems): today, zones, land cover and the plan.
    district_of = {i: f"D-{b[0]:02d}-{b[1]:02d}" for b, cs in blocks.items() for i in cs}
    receive_set = set(receive)
    with open(PLAN / "cells.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["x", "y", "lon", "lat", "area_ha", "inside_share", "population_today",
                    "built_m2_today"] + [h.split(":")[0] for h in counted]
                   + ["builtup_share", "green_share", "role", "moved_in", "residents_plan",
                      "district", "freed"])
        for i in range(n_cells):
            if not inside[i]:
                continue
            y, x = divmod(i, width)
            if zone[i] > 0:
                role = "move_zone" if num(pop[i]) > 0 else "zone"
            elif edge[i]:
                role = "move_edge" if num(pop[i]) > 0 else "edge"
            elif i in stay:
                role = "stay_receive" if moved_in.get(i, 0) > 0 else "stay"
            elif moved_in.get(i, 0) > 0:
                role = "receive"
            elif i in receive_set:
                role = "eligible_unused"
            else:
                role = "other"
            w.writerow([x, y, round(west + (x + 0.5) * px, 6), round(north - (y + 0.5) * px, 6),
                        round(area_ha(i), 4),
                        "" if shares[i] is None else round(shares[i], 2),
                        round(num(pop[i]), 3), round(num(built[i]), 1)]
                       + [1 if num(ba[A[h]][i]) > 0 else 0 for h in counted]
                       + [round(num(builtup[i]), 2), round(green[i], 2), role,
                          round(moved_in.get(i, 0.0), 3), round(cell_res.get(i, 0.0), 3),
                          district_of.get(i, ""),
                          1 if zone[i] > 0 and (num(pop[i]) > 0 or num(built[i]) > 0) else 0])
    print(json.dumps(meta, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
