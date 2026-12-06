#!/usr/bin/env python3
"""Shade system for Valencia: tree rows along wide streets through the
hottest lived-in cells, plus candidate water points at existing canals.

Heat is only available city-wide (hot_days, cells of about 27.8 km), so it
cannot place anything inside the city. This script uses a stand-in, and the
stand-in is an assumption, not a measurement:

    heat_proxy = built volume density x (1 - tree share) x (1 - NDVI)

- built volume density (m3 per m2 of ground) = built_surface share of the
  cell (GHSL, m2 per ha / 10,000) x mean building height (GHSL, m)
- tree share = WorldCover "tree cover" share of the cell (0..1)
- NDVI = MODIS greenness, clipped to 0..1 (a missing value counts as 0)

Each lived-in cell is weighted with its residents after the move
(plan/districts.geojson, spread evenly over each district's area):
score = heat_proxy x residents. The top tenth of lived-in cells by score is
selected ("hot cells"). Ranking only uses the product, so no constant
scales the result.

Tree rows: every road of class primary, secondary or tertiary (the city's
avenues; the data hold no road width, so the class stands in for "wide
enough") is clipped exactly to the hot cells; each continuous piece is one
row on one side of that way. trunk and motorway (ring roads, motorways) and
all smaller classes are left out. Trees per row = floor(length / spacing).
Spacing and crown come from the City of Oakland, Standard Specifications for
Street Tree Planting, p. 1, "Spacing": medium trees, 30-40 ft canopy
diameter, 20-25 ft spacing. Used: spacing 25 ft = 7.62 m (fewest trees),
crown 30 ft = 9.144 m (smallest crown). As spacing < crown, a row forms a
closed canopy band: added canopy = row length x crown diameter, capped so a
cell's tree share never exceeds 1. Canopy at maturity.

Water: the data hold no fountains. No waterway from export_features runs
through a hot cell, so water cannot be placed in the hottest cells. A
candidate water point is placed where a waterway (canal or river, not
intermittent) runs through a lived-in cell whose heat proxy is at or above
the median of all lived-in cells, one point per waterway and cell. Whether
the canal is open or piped there is not in the data.

Inputs (data/raw, see data/calllog.jsonl): 6b9539797ece4388 (population,
built surface, zones), 28b471bd4bc88dc6 (land cover, greenness, tree
height), e54371a0c1e50938 (building height), b0896891eb575025 (roads),
9800863458d2fb85 (waterways), plan/districts.geojson (residents after the
move; the plan version read is printed and written to the outputs).

Usage: python3 -I scripts/systems/shade.py
Outputs: systems/compare/shade.geojson (with a "summary" member that the
register paths read) and the "shade" block of systems/shade_shelters.md.
This is a comparison version for the shade system in main (PR #7), so its
numbers are not written to data/numbers.d/.
"""
from __future__ import annotations

import hashlib
import json
import math
import sys
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from grid_stats import COMPARED, num, read_grid  # noqa: E402

RAW = ROOT / "data/raw"
GRID_A = RAW / "6b9539797ece4388_export-grid-population-built-surface-flo.tif"
GRID_B = RAW / "28b471bd4bc88dc6_export-grid-land-cover-elevation-slope-s.tif"
GRID_H = RAW / "e54371a0c1e50938_export-grid-building-height-100m.tif"
ROADS = RAW / "b0896891eb575025_export-features-roads.geojson"
WATERWAYS = RAW / "9800863458d2fb85_export-features-waterways.geojson"
PLAN_FILE = ROOT / "plan/districts.geojson"
OUT_GEOJSON = ROOT / "systems/compare/shade.geojson"
SCRIPT = "scripts/systems/shade.py"
DATA_VERSION = "2026-12-02b"
URL_TREES = ("https://www.oaklandca.gov/files/assets/city/v/1/transportation/documents/"
             "engineering-public-infrastructure-amp-permits/standard-specifications-and-plan-for-street-trees.pdf")

CALL = {"grid_a": "6b9539797ece4388", "grid_b": "28b471bd4bc88dc6",
        "height": "e54371a0c1e50938", "roads": "b0896891eb575025",
        "waterways": "9800863458d2fb85"}
SELECT_SHARE = 0.10            # top tenth of lived-in cells by score: a choice
ROW_CLASSES = ("primary", "secondary", "tertiary")
FT = 0.3048                    # metres per international foot
SPACING_M = 25 * FT            # Oakland p. 1: medium trees 20-25 ft spacing
CROWN_M = 30 * FT              # Oakland p. 1: medium trees 30-40 ft canopy
SOURCE_TREES = ("City of Oakland, Standard Specifications for Street Tree Planting, "
                "p. 1, section 'Spacing': medium trees 30-40 ft canopy diameter, "
                "20-25 ft spacing")
M_PER_DEG_LAT = 110574
M_PER_DEG_LON = 111320


# ---------------------------------------------------------------- plan cells
def plan_version(path: Path = PLAN_FILE) -> dict:
    raw = path.read_bytes()
    d = json.loads(raw)
    feats = d.get("features", [])
    plan = d.get("plan") or {}
    return {"file": str(path.relative_to(ROOT)),
            "name": d.get("name"),
            "plan": plan.get("plan") if isinstance(plan, dict) else plan,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "districts": len(feats),
            "residents": sum(int((f.get("properties") or {}).get("residents") or 0)
                             for f in feats)}


def _in_ring(x, y, ring):
    inside = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside


def plan_cells(meta: dict, path: Path = PLAN_FILE) -> dict:
    """Residents after the move per 100 m cell index.

    Each district's residents are spread over its area, evenly per m2.
    Axis-aligned rectangles (the plan's cell blocks, any cell size) are
    intersected exactly with the grid; any other polygon is sampled with
    10 x 10 points per cell.
    """
    width, height = meta["width"], meta["height"]
    px, west, north = meta["pixel_deg"], meta["west"], meta["north"]
    out = defaultdict(float)
    for f in json.loads(path.read_text())["features"]:
        res = float((f.get("properties") or {}).get("residents") or 0)
        if res <= 0:
            continue
        g = f["geometry"]
        polys = [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]
        w = defaultdict(float)
        for poly in polys:
            outer = [(p[0], p[1]) for p in poly[0]]
            lons = {p[0] for p in outer}
            lats = {p[1] for p in outer}
            x0 = max(0, int((min(lons) - west) / px))
            x1 = min(width - 1, int((max(lons) - west) / px))
            y0 = max(0, int((north - max(lats)) / px))
            y1 = min(height - 1, int((north - min(lats)) / px))
            rect = len(poly) == 1 and len(lons) == 2 and len(lats) == 2
            for y in range(y0, y1 + 1):
                ctop, cbot = north - y * px, north - (y + 1) * px
                coslat = math.cos(math.radians((ctop + cbot) / 2))
                for x in range(x0, x1 + 1):
                    cl, cr = west + x * px, west + (x + 1) * px
                    if rect:
                        ox = min(cr, max(lons)) - max(cl, min(lons))
                        oy = min(ctop, max(lats)) - max(cbot, min(lats))
                        if ox > 0 and oy > 0:
                            w[y * width + x] += ox * oy * coslat
                    else:
                        hits = 0
                        for a in range(10):
                            for b in range(10):
                                lon = cl + (a + 0.5) * px / 10
                                lat = ctop - (b + 0.5) * px / 10
                                if _in_ring(lon, lat, poly[0]) and not any(
                                        _in_ring(lon, lat, h) for h in poly[1:]):
                                    hits += 1
                        if hits:
                            w[y * width + x] += hits / 100 * px * px * coslat
        tot = sum(w.values())
        if tot <= 0:
            raise SystemExit(f"district {f.get('id')} lies outside the grid")
        for i, v in w.items():
            out[i] += res * v / tot
    return dict(out)


# ---------------------------------------------------------------- report
MD_FILE = ROOT / "systems/shade_shelters.md"


def round_half_up(x, nd: int):
    """Same rounding as scripts/register.py, so its check finds the same value."""
    d = Decimal(repr(x)).quantize(Decimal(1).scaleb(-nd), rounding=ROUND_HALF_UP)
    return int(d) if nd <= 0 else float(d)


class Register:
    """Number entries in the format of scripts/register.py (data/numbers.d/).

    The comparison version only lists them in systems/shade_shelters.md;
    write() is kept for the case that this version replaces main.

    A script entry keeps its raw value in `summary` (written into the output
    GeoJSON); its source path points there, so `register.py build` re-reads
    the value. call_id and verified are left to register.py.
    """

    def __init__(self, area: str, script: str, output: str, inputs: list, note: str):
        self.area, self.script, self.output, self.inputs, self.note = area, script, output, inputs, note
        self.summary, self.entries = {}, []

    def _id(self, key: str) -> str:
        return f"valencia.{self.area}.{key}"

    def add(self, key, raw, unit, text, call_ids, step, note="", scale=1, nd=0):
        subject, measure = key.split(".")
        self.summary.setdefault(subject, {})[measure] = raw
        src = {"kind": "script", "script": self.script, "command": f"python3 -I {self.script}",
               "inputs": self.inputs, "call_ids": call_ids, "step": step, "output": self.output,
               "path": f"summary.{key}", "round": nd}
        if scale != 1:
            src["scale"] = scale
        self.entries.append({
            "id": self._id(key), "value": round_half_up(raw * scale, nd), "unit": unit, "text": text,
            "source": src, "data_version": DATA_VERSION, "call_ids": call_ids, "formula": step,
            "note": (note + "; " if note else "") + self.note})

    def external(self, key, value, unit, text, url, title, step, note=""):
        self.entries.append({
            "id": self._id(key), "value": value, "unit": unit, "text": text,
            "source": {"kind": "external", "url": url, "title": title, "step": step},
            "data_version": DATA_VERSION, "call_ids": [], "formula": step, "note": note})

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"area": self.area, "numbers": self.entries},
                                   indent=1, ensure_ascii=False) + "\n")


def write_md_block(tag: str, reg: "Register", pv: dict) -> None:
    """Replace the block between <!-- {tag}:start --> and <!-- {tag}:end -->
    in systems/shade_shelters.md with a table of the register entries."""
    lines = [f"<!-- {tag}:start -->",
             f"Written by `{reg.script}`; comparison version, not registered in "
             f"`data/numbers.d/`. "
             f"Plan read: `{pv['file']}` ({pv['name']}, {pv['districts']} districts, "
             f"{pv['residents']} residents, sha256 `{pv['sha256'][:12]}`).", "",
             "| id | value | unit | what |", "|---|---|---|---|"]
    for n in reg.entries:
        v = n["value"]
        v = "n/a" if v is None else f"{v:,}"
        lines.append(f"| `{n['id']}` | {v} | {n['unit']} | {n['text']} |")
    lines.append(f"<!-- {tag}:end -->")
    block = "\n".join(lines)
    text = MD_FILE.read_text() if MD_FILE.exists() else ""
    a, b = f"<!-- {tag}:start -->", f"<!-- {tag}:end -->"
    if a in text and b in text:
        text = text[:text.index(a)] + block + text[text.index(b) + len(b):]
    else:
        text = text.rstrip() + "\n\n" + block + "\n"
    MD_FILE.write_text(text)


# ---------------------------------------------------------------- geometry
def seg_len_m(lon1, lat1, lon2, lat2):
    k = math.cos(math.radians((lat1 + lat2) / 2))
    return math.hypot((lon2 - lon1) * M_PER_DEG_LON * k, (lat2 - lat1) * M_PER_DEG_LAT)


def clip_line_to_cells(coords, meta, keep):
    """Split a line exactly at grid lines; return the continuous runs whose
    cells are all in `keep`, as (coords, {cell: metres})."""
    width, height = meta["width"], meta["height"]
    px, west, north = meta["pixel_deg"], meta["west"], meta["north"]
    runs, cur, cur_len = [], [], defaultdict(float)

    def close():
        nonlocal cur, cur_len
        if len(cur) >= 2:
            runs.append((cur, dict(cur_len)))
        cur, cur_len = [], defaultdict(float)

    for (lon1, lat1, *_), (lon2, lat2, *_) in zip(coords, coords[1:]):
        gx1, gy1 = (lon1 - west) / px, (north - lat1) / px
        gx2, gy2 = (lon2 - west) / px, (north - lat2) / px
        ts = {0.0, 1.0}
        for a, b in ((gx1, gx2), (gy1, gy2)):
            if a != b:
                for k in range(math.floor(min(a, b)) + 1, math.ceil(max(a, b))):
                    ts.add((k - a) / (b - a))
        ts = sorted(t for t in ts if 0.0 <= t <= 1.0)
        for ta, tb in zip(ts, ts[1:]):
            if tb - ta < 1e-12:
                continue
            tm = (ta + tb) / 2
            cx, cy = int(gx1 + (gx2 - gx1) * tm), int(gy1 + (gy2 - gy1) * tm)
            cell = cy * width + cx if 0 <= cx < width and 0 <= cy < height else None
            pa = (lon1 + (lon2 - lon1) * ta, lat1 + (lat2 - lat1) * ta)
            pb = (lon1 + (lon2 - lon1) * tb, lat1 + (lat2 - lat1) * tb)
            if cell is not None and cell in keep:
                if not cur:
                    cur = [pa]
                cur.append(pb)
                cur_len[cell] += seg_len_m(*pa, *pb)
            else:
                close()
    close()
    return runs


def cell_ring(i, meta):
    y, x = divmod(i, meta["width"])
    px, west, north = meta["pixel_deg"], meta["west"], meta["north"]
    l, r, t, b = west + x * px, west + (x + 1) * px, north - y * px, north - (y + 1) * px
    return [[[round(l, 7), round(b, 7)], [round(r, 7), round(b, 7)], [round(r, 7), round(t, 7)],
             [round(l, 7), round(t, 7)], [round(l, 7), round(b, 7)]]]


def cell_area_m2(i, meta):
    px, north, width = meta["pixel_deg"], meta["north"], meta["width"]
    lat = north - (i // width + 0.5) * px
    return (px * M_PER_DEG_LON * math.cos(math.radians(lat))) * (px * M_PER_DEG_LAT)


# ---------------------------------------------------------------- main
def main() -> int:
    na, ba, meta = read_grid(str(GRID_A))
    nb, bb, mb = read_grid(str(GRID_B))
    nh, bh, mh = read_grid(str(GRID_H))
    for m in (mb, mh):
        assert all(meta[k] == m[k] for k in ("width", "height", "pixel_deg", "west", "north"))
    A = {n: i for i, n in enumerate(na)}
    B = {n: i for i, n in enumerate(nb)}
    n_cells = meta["width"] * meta["height"]
    pop, built = ba[A["population"]], ba[A["built_surface"]]
    inside = [not math.isnan(v) for v in pop]
    counted = [h for h in COMPARED if h in A]
    zone = [max(num(ba[A[h]][i]) for h in counted) for i in range(n_cells)]
    tree = bb[B["land_cover:tree cover"]]
    ndvi = bb[B["greenness"]]
    tree_h = bb[B["tree_height"]]
    bheight = bh[nh.index("building_height_100m")]

    pv = plan_version()
    res = plan_cells(meta)
    print(f"plan read: {pv['file']} name={pv['name']} plan={pv['plan']} "
          f"districts={pv['districts']} residents={pv['residents']} sha256={pv['sha256'][:12]}")
    outside = [i for i in res if not inside[i]]
    in_zone = [i for i in res if zone[i] > 0]
    if outside or in_zone:
        print(f"warning: plan residents on {len(outside)} cells outside the boundary "
              f"and {len(in_zone)} cells touching a counted zone")

    lived = [i for i, r in res.items() if r > 0]
    proxy, score = {}, {}
    for i in lived:
        vol = num(built[i]) / 10000 * num(bheight[i])
        g = min(1.0, max(0.0, num(ndvi[i])))
        proxy[i] = vol * (1 - min(1.0, num(tree[i]))) * (1 - g)
        score[i] = proxy[i] * res[i]
    ranked = sorted(lived, key=lambda i: score[i], reverse=True)
    n_sel = int(round(SELECT_SHARE * len(lived)))
    hot = set(ranked[:n_sel])
    score_cut = score[ranked[n_sel - 1]]
    pmax = max(proxy.values())

    # tree rows
    roads = json.loads(ROADS.read_text())["features"]
    rows, row_len_cell = [], defaultdict(float)
    for f in roads:
        p = f.get("properties") or {}
        if p.get("class") not in ROW_CLASSES or f["geometry"]["type"] != "LineString":
            continue
        for coords, lens in clip_line_to_cells(f["geometry"]["coordinates"], meta, hot):
            length = sum(lens.values())
            trees = math.floor(length / SPACING_M)
            if trees < 1:
                continue
            rows.append({"road_id": str(p.get("id") or f.get("id")), "road_class": p.get("class"),
                         "road_name": p.get("name"), "coords": coords, "length": length,
                         "trees": trees, "cells": lens})
            for c, m in lens.items():
                row_len_cell[c] += m

    canopy_cell = {}
    for c in hot:
        area = cell_area_m2(c, meta)
        room = max(0.0, (1 - min(1.0, num(tree[c])))) * area
        canopy_cell[c] = min(row_len_cell.get(c, 0.0) * CROWN_M, room)

    # tree shares (area-weighted)
    def share(cells, add=None):
        a = t = 0.0
        for c in cells:
            ca = cell_area_m2(c, meta)
            a += ca
            t += min(1.0, num(tree[c])) * ca + (add.get(c, 0.0) if add else 0.0)
        return t / a, a, t

    city = [i for i in range(n_cells) if inside[i]]
    city_before, city_area, city_tree_m2 = share(city)

    # water points: non-intermittent waterways through warm lived-in cells
    by_proxy = sorted(proxy[i] for i in lived)
    proxy_median = by_proxy[len(by_proxy) // 2]
    warm = {i for i in lived if proxy[i] >= proxy_median}
    water, water_in_hot = [], 0
    for f in json.loads(WATERWAYS.read_text())["features"]:
        p = f.get("properties") or {}
        if p.get("is_intermittent") or f["geometry"]["type"] != "LineString":
            continue
        water_in_hot += len(clip_line_to_cells(f["geometry"]["coordinates"], meta, hot))
        seen = set()
        for coords, lens in clip_line_to_cells(f["geometry"]["coordinates"], meta, warm):
            for c, m in lens.items():
                if c in seen or m < 1:
                    continue
                seen.add(c)
                # midpoint of the waterway inside this cell
                sub = clip_line_to_cells(coords, meta, {c})
                pts = sub[0][0] if sub else coords
                mid = pts[len(pts) // 2]
                water.append({"waterway_id": str(f.get("id")), "name": p.get("name"),
                              "class": p.get("class"), "cell": c, "lon": mid[0], "lat": mid[1],
                              "length_in_cell_m": m})

    # ------------------------------------------------------------ outputs
    cid_cells = [CALL["grid_a"], CALL["grid_b"], CALL["height"]]
    feats = []
    for c in sorted(hot, key=lambda i: score[i], reverse=True):
        y, x = divmod(c, meta["width"])
        area = cell_area_m2(c, meta)
        tb = min(1.0, num(tree[c]))
        feats.append({"type": "Feature", "id": f"SH-C-{y:03d}-{x:03d}",
                      "geometry": {"type": "Polygon", "coordinates": cell_ring(c, meta)},
                      "properties": {
                          "id": f"SH-C-{y:03d}-{x:03d}", "kind": "hot_cell",
                          "rank": ranked.index(c) + 1,
                          "residents": round(res[c], 1),
                          "built_m2_per_ha": round(num(built[c]), 1),
                          "building_height_m": round(num(bheight[c]), 2),
                          "built_volume_m3_per_m2": round(num(built[c]) / 10000 * num(bheight[c]), 3),
                          "tree_share_before": round(tb, 4),
                          "tree_share_after": round(tb + canopy_cell[c] / area, 4),
                          "tree_m2_before": round(tb * area, 1),
                          "tree_height_m": None if math.isnan(tree_h[c]) else round(tree_h[c], 2),
                          "ndvi": None if math.isnan(ndvi[c]) else round(ndvi[c], 3),
                          "heat_proxy_m3_per_m2": round(proxy[c], 4),
                          "heat_proxy_index": round(proxy[c] / pmax, 4),
                          "score": round(score[c], 1),
                          "tree_row_m": round(row_len_cell.get(c, 0.0), 1),
                          "canopy_added_m2": round(canopy_cell[c], 1),
                          "area_m2": round(area, 1),
                          "call_ids": cid_cells, "verified": False}})
    for k, r in enumerate(sorted(rows, key=lambda r: -r["length"]), 1):
        rid = f"SH-R-{k:04d}"
        feats.append({"type": "Feature", "id": rid,
                      "geometry": {"type": "LineString",
                                   "coordinates": [[round(a, 7), round(b, 7)] for a, b in r["coords"]]},
                      "properties": {
                          "id": rid, "kind": "tree_row", "road_id": r["road_id"],
                          "road_class": r["road_class"], "road_name": r["road_name"],
                          "length_m": round(r["length"], 1), "trees": r["trees"],
                          "spacing_m": round(SPACING_M, 3), "crown_diameter_m": round(CROWN_M, 3),
                          "canopy_added_m2": round(r["length"] * CROWN_M, 1),
                          "hot_cells": sorted(f"SH-C-{c // meta['width']:03d}-{c % meta['width']:03d}"
                                              for c in r["cells"]),
                          "call_ids": [CALL["roads"]] + cid_cells, "verified": False}})
    for k, w in enumerate(water, 1):
        wid = f"SH-W-{k:02d}"
        y, x = divmod(w["cell"], meta["width"])
        c = w["cell"]
        feats.append({"type": "Feature", "id": wid,
                      "geometry": {"type": "Point", "coordinates": [round(w["lon"], 7), round(w["lat"], 7)]},
                      "properties": {
                          "id": wid, "kind": "water_point", "waterway_id": w["waterway_id"],
                          "waterway_name": w["name"], "waterway_class": w["class"],
                          "cell": f"{y:03d}-{x:03d}", "in_hot_cell": c in hot,
                          "residents_in_cell": round(res[c], 1),
                          "heat_proxy_index": round(proxy[c] / pmax, 4),
                          "heat_proxy_rank": ranked.index(c) + 1,
                          "waterway_in_cell_m": round(w["length_in_cell_m"], 1),
                          "open_or_piped": "unknown",
                          "call_ids": [CALL["waterways"]] + cid_cells, "verified": False}})

    for f in feats:
        f["properties"] = {"id": f["properties"]["id"], "system": "shade", **f["properties"], "receipt": None}

    pop_after = sum(res.values())
    # totals over the hot cells are taken from the rounded feature values, so
    # they can be recomputed exactly from systems/compare/shade.geojson
    hp = [f["properties"] for f in feats if f["properties"]["kind"] == "hot_cell"]
    hot_res = sum(p["residents"] for p in hp)
    hot_area = sum(p["area_m2"] for p in hp)
    hot_tree_m2 = sum(p["tree_m2_before"] for p in hp)
    canopy_total = sum(p["canopy_added_m2"] for p in hp)
    hot_before = hot_tree_m2 / hot_area
    hot_after = (hot_tree_m2 + canopy_total) / hot_area
    city_after = (city_tree_m2 + canopy_total) / city_area
    rp = [f["properties"] for f in feats if f["properties"]["kind"] == "tree_row"]
    total_len = sum(p["length_m"] for p in rp)
    total_trees = sum(p["trees"] for p in rp)
    cells_with_rows = sum(1 for p in hp if p["tree_row_m"] > 0)

    inputs = [str(x.relative_to(ROOT)) for x in (GRID_A, GRID_B, GRID_H, ROADS, WATERWAYS, PLAN_FILE)]
    R = Register("shade", SCRIPT, str(OUT_GEOJSON.relative_to(ROOT)), inputs,
                 f"plan read: {pv['file']} ({pv['name']}, sha256 {pv['sha256'][:12]})")
    base = [CALL["grid_a"], CALL["grid_b"], CALL["height"]]
    rows_ids = [CALL["roads"]] + base
    R.add("lived_cells.count", len(lived), "count",
          "Number of 100 m cells in which residents live after the move, from the housing plan.",
          base, "count of 100 m cells with plan residents above 0; each district is spread evenly over its area")
    R.add("hot_cells.count", len(hot), "count",
          "Number of hot cells: the tenth of lived-in 100 m cells with the highest heat proxy times residents.",
          base, f"top {SELECT_SHARE:.0%} of lived-in cells by score = heat_proxy x residents, "
          "heat_proxy = built_surface / 10000 x building_height_100m x (1 - tree cover share) x (1 - NDVI clipped to 0..1)",
          "the heat proxy is an assumption, because hot_days exists only in cells of about 27.8 km; the share of one tenth is a choice")
    R.add("hot_cells.residents", hot_res, "residents",
          "Residents after the move who live in the hot cells.", base,
          "sum of residents over the hot_cell features of systems/compare/shade.geojson")
    R.add("hot_cells.residents_share", hot_res / pop_after, "%",
          "Share of all residents after the move who live in the hot cells.", base,
          f"hot-cell residents / all plan residents = {hot_res:.1f} / {pop_after:.1f}", scale=100, nd=2)
    R.add("tree_rows.count", len(rows), "count",
          "Number of new tree rows along primary, secondary and tertiary roads through the hot cells.", rows_ids,
          f"road ways of class {', '.join(ROW_CLASSES)} from the roads export, clipped exactly to the hot cells; "
          "each continuous piece of at least one tree spacing is one row on one side of that way",
          "the roads export holds no width, so the road class stands in for a street wide enough for trees")
    R.add("tree_rows.length_km", total_len / 1000, "km",
          "Total length of the new tree rows through the hot cells.", rows_ids,
          "sum of length_m over the tree_row features, metres from lon/lat with cos(latitude)", nd=2)
    R.add("trees.count", total_trees, "count",
          "Number of trees planted in the new rows at a spacing of 7.62 m.", rows_ids,
          f"sum over rows of floor(length / {SPACING_M:.4f} m)",
          "existing street trees are not in the data, so this is an upper bound for new planting")
    R.external("trees.spacing_m", round(SPACING_M, 2), "m",
               "Planting distance between street trees of medium size, 25 ft, from the City of Oakland standard.",
               URL_TREES, "City of Oakland, Standard Specifications for Street Tree Planting",
               "p. 1, section Spacing: medium trees, 20 to 25 ft spacing; 25 ft x 0.3048 m per ft = 7.62 m")
    R.external("trees.crown_diameter_m", round(CROWN_M, 2), "m",
               "Crown diameter of a mature medium street tree, 30 ft, from the City of Oakland standard.",
               URL_TREES, "City of Oakland, Standard Specifications for Street Tree Planting",
               "p. 1, section Spacing: medium trees, 30 to 40 ft canopy diameter; 30 ft x 0.3048 m per ft = 9.144 m",
               "the script uses 9.144 m")
    R.add("hot_cells.with_tree_rows", cells_with_rows, "count",
          "Number of hot cells that at least one new tree row crosses.", rows_ids,
          "count of hot_cell features with tree_row_m above 0")
    R.add("canopy.added_m2", canopy_total, "m2",
          "Tree canopy that the new rows add at maturity, as seen from above.", rows_ids,
          f"per hot cell min(row metres x {CROWN_M:.3f} m, (1 - tree cover share) x cell area), summed over hot cells",
          "a row forms a closed canopy band because the spacing is smaller than the crown")
    R.add("hot_cells.tree_share_before", hot_before, "%",
          "Tree cover share of the hot cells today, from WorldCover 2021.", base,
          f"sum of tree_m2_before / sum of area_m2 over the hot cells = {hot_tree_m2:.1f} / {hot_area:.1f}",
          scale=100, nd=2)
    R.add("hot_cells.tree_share_after", hot_after, "%",
          "Tree cover share of the hot cells with the new rows at maturity.", rows_ids,
          f"({hot_tree_m2:.1f} m2 + {canopy_total:.1f} m2) / {hot_area:.1f} m2", scale=100, nd=2)
    R.add("city.tree_share_before", city_before, "%",
          "Tree cover share of all 100 m cells inside the city boundary today, from WorldCover 2021.", base,
          f"area-weighted mean of the tree cover share over all cells inside the boundary = {city_tree_m2:.1f} / {city_area:.1f}",
          scale=100, nd=2)
    R.add("city.tree_share_after", city_after, "%",
          "Tree cover share of all cells inside the city boundary with the new rows at maturity.", rows_ids,
          f"({city_tree_m2:.1f} m2 + {canopy_total:.1f} m2) / {city_area:.1f} m2", scale=100, nd=2)
    R.add("water.waterway_pieces_in_hot_cells", water_in_hot, "count",
          "Number of pieces of canal or river from the waterways export that run through a hot cell.",
          [CALL["waterways"]] + base, "non-intermittent waterways clipped to the hot cells")
    R.add("water.points", len(water), "count",
          "Number of candidate water points where a canal or river runs through a lived-in cell with a heat proxy at or above the median.",
          [CALL["waterways"]] + base, "non-intermittent waterways clipped to those cells, one point per waterway and cell",
          "the data do not say whether a canal is open or piped")
    R.add("water.residents", sum(res[c] for c in {w["cell"] for w in water}), "residents",
          "Residents after the move in the cells that hold a candidate water point.",
          [CALL["waterways"]] + base, "sum of plan residents over the water-point cells, each cell once")
    R.add("hot_cells.score_cut", score_cut, "m3/m2 x residents",
          "Lowest score (heat proxy times residents) among the hot cells.", base,
          "score of the last selected cell", nd=2)

    OUT_GEOJSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_GEOJSON.write_text(json.dumps({
        "type": "FeatureCollection", "name": "valencia_shade",
        "plan_read": pv, "script": SCRIPT, "summary": R.summary,
        "rules": {"heat_proxy": "built_surface/10000 x building_height_100m x (1 - tree share) x (1 - NDVI clipped 0..1); an assumption",
                  "selection": f"top {SELECT_SHARE:.0%} of lived-in cells by heat_proxy x residents after the move",
                  "tree_rows": f"roads of class {', '.join(ROW_CLASSES)} clipped to hot cells, one row per way",
                  "spacing_m": round(SPACING_M, 3), "crown_diameter_m": round(CROWN_M, 3),
                  "source_trees": SOURCE_TREES},
        "features": feats}, ensure_ascii=False))
    write_md_block("shade", R, pv)

    summary = {n["id"]: n["value"] for n in R.entries}
    summary["plan_read"] = {k: pv[k] for k in ("file", "name", "plan", "districts", "residents")}
    summary["plan_read"]["sha256"] = pv["sha256"][:12]
    print(json.dumps(summary, indent=1, ensure_ascii=False))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
