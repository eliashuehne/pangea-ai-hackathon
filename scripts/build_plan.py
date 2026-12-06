#!/usr/bin/env python3
"""Housing plan v0 for Valencia: every resident housed outside the counted zones.

Inputs (all in data/raw, from the call log): the 100 m grid with population,
built surface and the counted zone bands (export_grid 6b9539797ece4388), and
the 100 m land-cover grid (export_grid 28b471bd4bc88dc6). Both grids share
one cell layout.

Rules:
- A cell is safe when every counted zone band is 0 (river, coast,
  liquefaction, landslide, wildfire). Heat and quake shaking are not counted.
- Everyone in a cell that touches a zone moves, and so does everyone in a
  cell on the city edge (edge cells hold only part of their area inside the
  boundary, so a whole-cell polygon would reach outside it).
- Residents move to safe interior cells that are already built: GHSL built
  surface above 0, WorldCover built-up share at least 0.5 and green share
  (tree, shrub, grass, crop, wetland, mangrove, moss) below 0.5. Never onto
  green land.
- No cell may exceed the density cap: the 90th percentile of residents per
  hectare over today's populated interior cells, i.e. the density of the
  densest tenth of Valencia's cells today. Cells already above it keep their
  residents and take nobody new.
- Allocation: each source cell, largest first, fills the nearest receiving
  cells that still have room (greedy shortest move).
- Districts: housing cells grouped in blocks of 10 x 10 cells; geometry is a
  MultiPolygon of 100 m cell rectangles, inset by 0.1 m so no polygon edge
  touches a neighbouring zone cell. Declared residents are rounded with the
  largest-remainder method so they add up to the check_city population.
- built_m2 is today's GHSL built surface (footprint) of the district's cells:
  new homes go up, not out.

Usage: python3 -I scripts/build_plan.py [--sample N]
Outputs: plan/districts.geojson, plan/freed_land.geojson, plan/moves.json,
plan/plan_meta.json (with --sample N only the first N districts are written).
"""
from __future__ import annotations

import json
import math
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from grid_stats import COMPARED, num, read_grid  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PLAN = ROOT / "plan"
GRID_A = ROOT / "data/raw/6b9539797ece4388_export-grid-population-built-surface-flo.tif"
GRID_B = ROOT / "data/raw/28b471bd4bc88dc6_export-grid-land-cover-elevation-slope-s.tif"
SOURCES = {
    "grid_people_hazards": "6b9539797ece4388",
    "grid_land_cover": "28b471bd4bc88dc6",
    "check_city": "9924905561477caa",
    "boundary_find_place": "6d3ee25abd3381f0",
    "boundary_ref": "e39384d8b7900f24",
}
POPULATION_2025 = 860025  # check_city 9924905561477caa reports 860,025.26
CAP_PERCENTILE = 90
BLOCK = 10
INSET = 1e-6  # degrees, about 0.1 m
GREEN = ("tree cover", "shrubland", "grassland", "cropland", "wetland", "mangroves",
         "moss and lichen")
USE = {
    "flood_river:in_zone": "floodable river park",
    "flood_coast": "tidal shoreline and dune park",
    "wildfire:in_zone": "irrigated fire break with orchards",
    "liquefaction:in_zone": "park on soft ground",
    "landslide:in_zone": "slope forest",
}


def largest_remainder(values: dict, total: int) -> dict:
    floors = {k: math.floor(v) for k, v in values.items()}
    rest = total - sum(floors.values())
    order = sorted(values, key=lambda k: values[k] - floors[k], reverse=True)
    for k in order[:rest]:
        floors[k] += 1
    return floors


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

    def is_edge(i):
        y, x = divmod(i, width)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                yy, xx = y + dy, x + dx
                if not (0 <= yy < height and 0 <= xx < width) or not inside[yy * width + xx]:
                    return True
        return False

    edge = [inside[i] and is_edge(i) for i in range(n_cells)]
    dens = sorted(num(pop[i]) / area_ha(i) for i in range(n_cells)
                  if inside[i] and not edge[i] and num(pop[i]) > 0)
    cap = dens[int(round(CAP_PERCENTILE / 100 * (len(dens) - 1)))]

    stay = {i for i in range(n_cells)
            if inside[i] and not edge[i] and zone[i] == 0 and num(pop[i]) > 0}
    receive = [i for i in range(n_cells)
               if inside[i] and not edge[i] and zone[i] == 0 and num(built[i]) > 0
               and num(builtup[i]) >= 0.5 and green[i] < 0.5]
    sources = sorted((i for i in range(n_cells)
                      if inside[i] and num(pop[i]) > 0 and (zone[i] > 0 or edge[i])),
                     key=lambda i: num(pop[i]), reverse=True)
    room = {i: max(0.0, cap * area_ha(i) - num(pop[i])) for i in receive}
    rxy = {i: divmod(i, width) for i in receive}
    lat0 = math.radians(north - height * px / 2)
    kx, ky = px * 111320 * math.cos(lat0), px * 110574  # metres per cell step

    moved_in = defaultdict(float)
    flows = defaultdict(float)  # (source block, target block) -> residents
    dist_sum = moved_total = max_dist = 0.0
    for s in sources:
        need = num(pop[s])
        sy, sx = divmod(s, width)
        cand = sorted((((rxy[r][1] - sx) * kx) ** 2 + ((rxy[r][0] - sy) * ky) ** 2, r)
                      for r in receive if room[r] > 0)
        for d2, r in cand:
            if need <= 1e-9:
                break
            take = min(need, room[r])
            room[r] -= take
            need -= take
            moved_in[r] += take
            d = math.sqrt(d2)
            dist_sum += take * d
            moved_total += take
            max_dist = max(max_dist, d)
            ry, rx = rxy[r]
            flows[((sx // BLOCK, sy // BLOCK), (rx // BLOCK, ry // BLOCK))] += take
        if need > 1e-6:
            raise SystemExit(f"capacity exhausted with {need:.0f} residents left")

    housing = stay | {i for i, v in moved_in.items() if v > 0}
    cell_res = {i: (num(pop[i]) if i in stay else 0.0) + moved_in.get(i, 0.0) for i in housing}
    blocks = defaultdict(set)
    for i in housing:
        y, x = divmod(i, width)
        blocks[(x // BLOCK, y // BLOCK)].add(i)
    res_float = {b: sum(cell_res[i] for i in cs) for b, cs in blocks.items()}
    res_int = largest_remainder(res_float, POPULATION_2025)

    def rect_ring(x0, y0, x1, y1):
        lon0, lon1 = west + x0 * px + INSET, west + (x1 + 1) * px - INSET
        lat1, lat0_ = north - y0 * px - INSET, north - (y1 + 1) * px + INSET
        r = [[lon0, lat0_], [lon1, lat0_], [lon1, lat1], [lon0, lat1], [lon0, lat0_]]
        return [[[round(a, 7), round(b, 7)] for a, b in r]]

    features = []
    for b in sorted(blocks, key=lambda k: (k[1], k[0])):
        cs = blocks[b]
        rects = rectangles(cs, width)
        area = sum(area_ha(i) for i in cs) * 1e4
        today = sum(num(pop[i]) for i in cs if i in stay)
        new = sum(moved_in.get(i, 0.0) for i in cs)
        fid = f"D-{b[0]:02d}-{b[1]:02d}"
        features.append({
            "type": "Feature", "id": fid,
            "geometry": {"type": "MultiPolygon",
                         "coordinates": [rect_ring(*r) for r in rects]},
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
                "vertices": 5 * len(rects),
            },
        })

    PLAN.mkdir(exist_ok=True)
    meta_props = {"plan": "valencia_housing_v0", "sources": SOURCES,
                  "geometry": "MultiPolygon of 100 m grid cells, inset 0.1 m"}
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
    meta = {
        **meta_props,
        "density_cap_per_ha": round(cap, 1),
        "density_cap_rule": f"P{CAP_PERCENTILE} of residents per ha over {len(dens)} populated interior cells",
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
        "freed_features": len(freed_features),
        "freed_cells": len(freed_haz),
        "freed_area_m2": sum(f["properties"]["area_m2"] for f in freed_features),
        "freed_built_m2_before": sum(f["properties"]["built_m2_before"] for f in freed_features),
        "max_district_density_per_ha": max(f["properties"]["density_per_ha"] for f in features),
    }
    (PLAN / "plan_meta.json").write_text(json.dumps(meta, indent=1))
    print(json.dumps(meta, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
