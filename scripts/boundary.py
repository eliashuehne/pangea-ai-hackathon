#!/usr/bin/env python3
"""Write the city boundary as data/boundary.geojson from the call log.

The toolkit keeps the full boundary on its side and refers to it by a
boundary ref (Valencia: e39384d8b7900f24). Every check_city, read_sites,
export_grid and export_features call of this repo passes that ref, so the
toolkit computes with its own full boundary. The only geometry it returns is
the preview outline in the find_place answer; find_place has no option for
the full geometry and export_features has no boundary kind. This script
copies that preview outline into a GeoJSON file and measures how well it
matches the toolkit's own boundary:

- outline area on a sphere of the authalic Earth radius, against the
  toolkit's area_km2 from the same answer;
- with --grid: the cells of a 100 m export_grid GeoTIFF of the same boundary
  ref. The toolkit fills cells inside its boundary and leaves the others
  empty (NaN). The script counts filled cells whose centre lies inside the
  outline and the residents in them.

Usage:
  python3 -I scripts/boundary.py [--call-id 6d3ee25abd3381f0]
      [--ref e39384d8b7900f24] [--grid <grid_100m.tif>] [--out data/boundary.geojson]

Standard library only.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

LOG = ROOT / "data" / "calllog.jsonl"
DEFAULT_CALL = "6d3ee25abd3381f0"
DEFAULT_REF = "e39384d8b7900f24"
DEFAULT_GRID = "data/raw/6b9539797ece4388_export-grid-population-built-surface-flo.tif"
# Authalic (equal-area) radius of the WGS84 ellipsoid in metres.
R_AUTHALIC = 6371007.181


def find_entry(call_id: str) -> dict:
    with open(LOG, encoding="utf-8") as fh:
        for line in fh:
            entry = json.loads(line)
            if entry.get("call_id") == call_id:
                return entry
    raise SystemExit(f"call_id {call_id} not in {LOG}")


def ring_area_m2(ring: list) -> float:
    """Area of a lon/lat ring on a sphere (Chamberlain and Duquette 2007)."""
    total = 0.0
    n = len(ring)
    for i in range(n):
        lon1, lat1 = ring[i]
        lon2, lat2 = ring[(i + 1) % n]
        total += math.radians(lon2 - lon1) * (
            2 + math.sin(math.radians(lat1)) + math.sin(math.radians(lat2)))
    return abs(total) * R_AUTHALIC ** 2 / 2


def multipolygon_area_km2(geom: dict) -> float:
    polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
    area = 0.0
    for poly in polys:
        area += ring_area_m2(poly[0]) - sum(ring_area_m2(r) for r in poly[1:])
    return area / 1e6


def inside_ring(x: float, y: float, ring: list) -> bool:
    hit = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            hit = not hit
        j = i
    return hit


def inside(x: float, y: float, geom: dict) -> bool:
    polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
    for poly in polys:
        if inside_ring(x, y, poly[0]) and not any(inside_ring(x, y, r) for r in poly[1:]):
            return True
    return False


def grid_match(geom: dict, grid_path: str) -> dict:
    from grid_stats import read_grid  # noqa: E402  (same folder)

    names, bands, meta = read_grid(str(ROOT / grid_path))
    pop = bands[names.index("population")]
    w, h, d = meta["width"], meta["height"], meta["pixel_deg"]
    filled = filled_in = empty_in = 0
    pop_all = pop_in = 0.0
    for y in range(h):
        lat = meta["north"] - (y + 0.5) * d
        for x in range(w):
            lon = meta["west"] + (x + 0.5) * d
            v = pop[y * w + x]
            ins = inside(lon, lat, geom)
            if math.isnan(v):
                empty_in += ins
                continue
            filled += 1
            pop_all += v
            if ins:
                filled_in += 1
                pop_in += v
    return {
        "grid": grid_path,
        "grid_call_id": Path(grid_path).name.split("_")[0],
        "filled_cells": filled,
        "filled_cells_centre_inside_outline": filled_in,
        "filled_cells_centre_inside_outline_pct": round(100 * filled_in / filled, 1),
        "empty_cells_centre_inside_outline": empty_in,
        "residents_on_grid": round(pop_all),
        "residents_in_cells_centre_inside_outline": round(pop_in),
        "residents_in_cells_centre_inside_outline_pct": round(100 * pop_in / pop_all, 1),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--call-id", default=DEFAULT_CALL)
    ap.add_argument("--ref", default=DEFAULT_REF)
    ap.add_argument("--grid", default=DEFAULT_GRID, help="100 m export_grid GeoTIFF, '' to skip")
    ap.add_argument("--out", default="data/boundary.geojson")
    ns = ap.parse_args()

    entry = find_entry(ns.call_id)
    cands = entry["response"]["payload"]["candidates"]
    cand = next((c for c in cands if c.get("ref") == ns.ref), None)
    if cand is None:
        raise SystemExit(f"ref {ns.ref} not among the candidates of call {ns.call_id}")
    geom = cand["preview"]
    parts = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
    props = {
        "name": cand["display_name"].split(",")[0],
        "display_name": cand["display_name"],
        "country": cand.get("country"),
        "admin_level": cand.get("admin_level"),
        "boundary_ref": ns.ref,
        "tool": entry["tool"],
        "call_id": ns.call_id,
        "data_version": entry.get("data_version"),
        "boundary_source": cand.get("source"),
        "geometry": "preview outline from the find_place answer (payload.candidates[ref].preview)",
        "outline_parts": len(parts),
        "outline_vertices": sum(len(r) for p in parts for r in p),
        "area_km2_toolkit": round(cand["area_km2"], 2),
        "area_km2_outline": round(multipolygon_area_km2(geom), 2),
        "bbox_toolkit": cand.get("bbox"),
        "note": ("All toolkit calls of this repo pass boundary_ref, so the toolkit computes "
                 "with its own full boundary. This file shows the outline the toolkit returns "
                 "for that ref; it is simplified."),
    }
    if ns.grid:
        props["grid_check"] = grid_match(geom, ns.grid)
    out = {
        "type": "FeatureCollection",
        "features": [{"type": "Feature", "id": ns.ref, "properties": props, "geometry": geom}],
    }
    path = ROOT / ns.out
    path.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    shown = {k: v for k, v in props.items() if k not in ("bbox_toolkit", "note")}
    print(json.dumps(shown, indent=1, ensure_ascii=False))
    print(f"wrote {ns.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
