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

from .grid import COMPARED, Grid, num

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


def metres(lon1, lat1, lon2, lat2):
    """Distance in metres on a local flat projection at lat1."""
    dx = (lon2 - lon1) * M_LON * math.cos(math.radians(lat1))
    dy = (lat2 - lat1) * M_LAT
    return math.hypot(dx, dy)


def zone_max(grid: Grid, present) -> list:
    """Largest counted zone share of every cell (0 where no band has data)."""
    return [max(num(grid.bands[h][i]) for h in present) for i in range(grid.n)]


def sample_road(coords, cell_of, zone, bands=None) -> dict:
    """Sample one road line every STEP_M metres.

    Returns the cells it touches (cells), the metres in a cell with any zone
    share (len_any) and with at least CUT_SHARE (len_half), the largest share
    along the line (zmax) and at its two ends (end_zone), the rounded vertex
    keys of the graph, and for each named band in bands the metres where that
    band reaches CUT_SHARE (band_m)."""
    cells, len_any, len_half = set(), 0.0, 0.0
    band_m = Counter()
    for (lon1, lat1, *_), (lon2, lat2, *_) in zip(coords, coords[1:]):
        dist = metres(lon1, lat1, lon2, lat2)
        n = max(1, math.ceil(dist / STEP_M))
        for k in range(n + 1):
            c = cell_of(lon1 + (lon2 - lon1) * k / n, lat1 + (lat2 - lat1) * k / n)
            if c is not None:
                cells.add(c)
                if k < n:
                    len_any += dist / n if zone[c] > 0 else 0.0
                    len_half += dist / n if zone[c] >= CUT_SHARE else 0.0
                    for h, b in (bands or {}).items():
                        if num(b[c]) >= CUT_SHARE:
                            band_m[h] += dist / n
    ends = [cell_of(*coords[0][:2]), cell_of(*coords[-1][:2])]
    return {
        "keys": [(round(lon, 7), round(lat, 7)) for lon, lat, *_ in coords],
        "cells": cells,
        "zmax": max((zone[c] for c in cells), default=0.0),
        "end_zone": max((zone[c] for c in ends if c is not None), default=0.0),
        "len_any": len_any,
        "len_half": len_half,
        "band_m": band_m,
    }


def is_cut(seg: dict, thr: float, rule: str) -> bool:
    """Whether a sampled road is closed: it reaches the threshold share
    (thr 0 means any share), and with rule "bridge" also an end lies in the
    zone or more than BRIDGE_MAX_M run inside it."""
    hit = (seg["zmax"] > 0) if thr == 0 else (seg["zmax"] >= thr)
    if hit and rule == "bridge":
        end_hit = (seg["end_zone"] > 0) if thr == 0 else (seg["end_zone"] >= thr)
        inside_m = seg["len_any"] if thr == 0 else seg["len_half"]
        hit = end_hit or inside_m > BRIDGE_MAX_M
    return hit


def connect(kept) -> tuple:
    """Road parts of the kept roads: a UnionFind over vertex keys, and for each
    touched cell the first vertex key of the first road that touches it."""
    uf, cell_node = UnionFind(), {}
    for seg in kept:
        keys = seg["keys"]
        for k in keys[1:]:
            uf.union(keys[0], k)
        for c in seg["cells"]:
            cell_node.setdefault(c, keys[0])
    return uf, cell_node


def node_near(cell_node: dict, i: int, width: int, height: int):
    """Vertex key of a road in cell i, else in the first neighbouring cell with one."""
    node = cell_node.get(i)
    if node is None:
        y, x = divmod(i, width)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                j = (y + dy) * width + (x + dx)
                if node is None and 0 <= y + dy < height and 0 <= x + dx < width:
                    node = cell_node.get(j)
    return node


def main() -> int:
    grid_path, roads_path = sys.argv[1], sys.argv[2]
    out = sys.argv[sys.argv.index("--json") + 1] if "--json" in sys.argv else None
    g = Grid(grid_path)
    width, height = g.w, g.h
    px, west, north = g.px, g.west, g.north
    present = [h for h in COMPARED if h in g.bands]
    pop, built = g.band("population"), g.band("built_surface")
    water = g.bands.get("wildfire:water")
    zone = zone_max(g, present)
    inside = [not math.isnan(v) for v in pop]  # cells inside the boundary

    def cell_ha(idx):
        lat = north - (idx // width + 0.5) * px
        return (px * M_LON * math.cos(math.radians(lat))) * (px * M_LAT) / 1e4

    roads = json.load(open(roads_path, encoding="utf-8"))["features"]
    classes = Counter((f.get("properties") or {}).get("class") for f in roads)

    # sample every segment once: cells touched, metres inside a zone, zone at both ends
    segs = []
    for f in roads:
        seg = sample_road(f["geometry"]["coordinates"], g.cell_trunc, zone)
        seg["cls"] = (f.get("properties") or {}).get("class")
        segs.append(seg)

    safe_cells = [i for i in range(width * height)
                  if inside[i] and zone[i] == 0 and (water is None or num(water[i]) < 0.5)]
    safe_pop = {i: num(pop[i]) for i in safe_cells if num(pop[i]) > 0}

    result = {"grid": grid_path, "roads": roads_path, "segments": len(roads),
              "road_classes": dict(classes.most_common()), "networks": {}}
    variants = [(walk, thr, rule) for walk in (True, False) for thr in THRESHOLDS
                for rule in ("cut", "bridge")]
    for walk, thr, rule in variants:
            kept = [seg for seg in segs
                    if (walk or seg["cls"] not in WALK_CLASSES) and not is_cut(seg, thr, rule)]
            uf, cell_node = connect(kept)
            comp_pop, unassigned = defaultdict(float), 0.0
            comp_lon, comp_lat = defaultdict(float), defaultdict(float)
            for i, p in safe_pop.items():
                node = node_near(cell_node, i, width, height)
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
                "segments_kept": len(kept),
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
