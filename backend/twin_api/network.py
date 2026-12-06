"""Does a city's street network hold together once every segment that runs
through a counted hazard zone is cut, and is there room on safe land?

Inputs: a 100 m export_grid GeoTIFF with population, built_surface and the
counted zone bands, and a roads GeoJSON from export_features. Segments are
sampled every 25 m; a segment is cut when any sample falls in a cell whose
largest counted zone share reaches the threshold (0 = any share at all,
0.5 = mostly in a zone). Residents on cells outside every counted zone are
assigned to the road component that touches their cell (or a neighbouring
cell). Standard library only.

Usage: uv run python -m twin_api.network (from backend/) <grid.tif> <roads.geojson> [--json out.json]
"""
from __future__ import annotations

import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

from .grid import COMPARED, num, read_grid

THRESHOLDS = (0.0, 0.5)
WALK_CLASSES = {"footway", "path", "steps", "cycleway", "pedestrian", "bridleway", "track"}
STEP_M = 25.0
# "bridge" rule: a segment may cross a zone when both ends lie outside it and
# at most this many metres run inside, like a bridge over a narrow riverbed
BRIDGE_MAX_M = 250.0
CUT_SHARE = 0.5     # a zone share from which a sample counts as "mostly in a zone"
M_LON = 111320.0    # metres per degree of longitude at the equator
M_LAT = 110574.0    # metres per degree of latitude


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


def main() -> int:
    grid_path, roads_path = sys.argv[1], sys.argv[2]
    out = sys.argv[sys.argv.index("--json") + 1] if "--json" in sys.argv else None
    names, bands, meta = read_grid(grid_path)
    col = {n: i for i, n in enumerate(names)}
    width, height = meta["width"], meta["height"]
    px, west, north = meta["pixel_deg"], meta["west"], meta["north"]
    present = [h for h in COMPARED if h in col]
    pop, built = bands[col["population"]], bands[col["built_surface"]]
    water = bands[col["wildfire:water"]] if "wildfire:water" in col else None
    zone = [max(num(bands[col[h]][i]) for h in present) for i in range(width * height)]
    inside = [not math.isnan(v) for v in pop]  # cells inside the boundary

    def cell_of(lon, lat):
        x, y = int((lon - west) / px), int((north - lat) / px)
        return y * width + x if 0 <= x < width and 0 <= y < height else None

    def cell_ha(idx):
        lat = north - (idx // width + 0.5) * px
        return (px * M_LON * math.cos(math.radians(lat))) * (px * M_LAT) / 1e4

    roads = json.load(open(roads_path, encoding="utf-8"))["features"]
    classes = Counter((f.get("properties") or {}).get("class") for f in roads)

    # sample every segment once: cells touched, metres inside a zone, zone at both ends
    segs = []
    for f in roads:
        coords = f["geometry"]["coordinates"]
        cls = (f.get("properties") or {}).get("class")
        cells, len_any, len_half = set(), 0.0, 0.0
        for (lon1, lat1, *_), (lon2, lat2, *_) in zip(coords, coords[1:]):
            dx = (lon2 - lon1) * M_LON * math.cos(math.radians(lat1))
            dy = (lat2 - lat1) * M_LAT
            dist = math.hypot(dx, dy)
            n = max(1, math.ceil(dist / STEP_M))
            for k in range(n + 1):
                c = cell_of(lon1 + (lon2 - lon1) * k / n, lat1 + (lat2 - lat1) * k / n)
                if c is not None:
                    cells.add(c)
                    if k < n:
                        len_any += dist / n if zone[c] > 0 else 0.0
                        len_half += dist / n if zone[c] >= CUT_SHARE else 0.0
        ends = [cell_of(*coords[0][:2]), cell_of(*coords[-1][:2])]
        end_zone = max((zone[c] for c in ends if c is not None), default=0.0)
        keys = [(round(lon, 7), round(lat, 7)) for lon, lat, *_ in coords]
        segs.append((cls, keys, cells, max((zone[c] for c in cells), default=0.0),
                     end_zone, len_any, len_half))

    safe_cells = [i for i in range(width * height)
                  if inside[i] and zone[i] == 0 and (water is None or num(water[i]) < 0.5)]
    safe_pop = {i: num(pop[i]) for i in safe_cells if num(pop[i]) > 0}

    result = {"grid": grid_path, "roads": roads_path, "segments": len(roads),
              "road_classes": dict(classes.most_common()), "networks": {}}
    variants = [(walk, thr, rule) for walk in (True, False) for thr in THRESHOLDS
                for rule in ("cut", "bridge")]
    for walk, thr, rule in variants:
            uf, cell_node, kept = UnionFind(), {}, 0
            for cls, keys, cells, zmax, end_zone, len_any, len_half in segs:
                if not walk and cls in WALK_CLASSES:
                    continue
                hit = (zmax > 0) if thr == 0 else (zmax >= thr)
                if hit and rule == "bridge":
                    end_hit = (end_zone > 0) if thr == 0 else (end_zone >= thr)
                    inside_m = len_any if thr == 0 else len_half
                    hit = end_hit or inside_m > BRIDGE_MAX_M
                if hit:
                    continue
                kept += 1
                for k in keys[1:]:
                    uf.union(keys[0], k)
                for c in cells:
                    cell_node.setdefault(c, keys[0])
            comp_pop, unassigned = defaultdict(float), 0.0
            comp_lon, comp_lat = defaultdict(float), defaultdict(float)
            for i, p in safe_pop.items():
                node = cell_node.get(i)
                if node is None:
                    y, x = divmod(i, width)
                    for dy in (-1, 0, 1):
                        for dx in (-1, 0, 1):
                            j = (y + dy) * width + (x + dx)
                            if node is None and 0 <= y + dy < height and 0 <= x + dx < width:
                                node = cell_node.get(j)
                if node is None:
                    unassigned += p
                else:
                    root = uf.find(node)
                    comp_pop[root] += p
                    yy, xx = divmod(i, width)
                    comp_lon[root] += p * (west + (xx + 0.5) * px)
                    comp_lat[root] += p * (north - (yy + 0.5) * px)
            total = sum(safe_pop.values())
            sizes = sorted(comp_pop.values(), reverse=True)
            top = sorted(comp_pop, key=comp_pop.get, reverse=True)[:4]
            centres = [{"residents": round(comp_pop[r]),
                        "lon": round(comp_lon[r] / comp_pop[r], 4),
                        "lat": round(comp_lat[r] / comp_pop[r], 4)} for r in top]
            name = f"{'all_ways' if walk else 'without_paths'}_{rule}_at_{thr:g}"
            result["networks"][name] = {
                "segments_kept": kept,
                "safe_residents": round(total),
                "largest_part_residents": round(sizes[0]) if sizes else 0,
                "largest_part_share": round(sizes[0] / total, 3) if sizes and total else None,
                "second_part_residents": round(sizes[1]) if len(sizes) > 1 else 0,
                "parts_with_1000_plus_residents": sum(1 for s in sizes if s >= 1000),
                "residents_without_road": round(unassigned),
                "largest_parts_centres": centres,
            }

    # capacity: everyone housed on built cells outside every counted zone
    total_pop = sum(num(v) for v in pop)
    safe_built = [i for i in safe_cells if num(built[i]) > 0]
    ha = sum(cell_ha(i) for i in safe_built)
    now = sum(num(pop[i]) for i in safe_built)
    result["capacity"] = {
        "residents_total": round(total_pop),
        "safe_land_cells": len(safe_cells),
        "safe_land_ha": round(sum(cell_ha(i) for i in safe_cells)),
        "safe_built_cells": len(safe_built),
        "safe_built_ha": round(ha),
        "residents_on_safe_built_cells_now": round(now),
        "density_now_per_ha": round(now / ha, 1) if ha else None,
        "density_needed_per_ha": round(total_pop / ha, 1) if ha else None,
        "growth_factor": round(total_pop / now, 2) if now else None,
        "built_footprint_safe_m2": round(sum(num(built[i]) for i in safe_built)),
    }
    print(json.dumps(result, indent=1))
    if out:
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(result, fh, indent=1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
