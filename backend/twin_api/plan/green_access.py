"""Residents within 300 m of a green space of at least 1 ha, today and in the housing plan.

The "300" of the 3-30-300 rule (Konijnendijk 2023, Journal of Forestry Research 34,
821-830, https://doi.org/10.1007/s11676-022-01523-z): no more than 300 m from every
residence to the nearest public green space. The paper takes the size from WHO
Regional Office for Europe (2017), "Urban green spaces: a brief for action": a public
green space of at least one hectare. 0.5 ha is reported as a sensitivity.

Inputs (the call_id is the file prefix):
- 20 m land cover tiles f918acca8b8e9845 (north) and 3196f065595ece15 (south):
  WorldCover 2021 class shares per 20 m cell. Together they cover the city's
  bounding box, so every 100 m cell of the city has its 25 cells of 20 m.
- plan/cells.csv: residents per 100 m cell today (population band of grid
  6b9539797ece4388) and in the plan, the district of each cell, freed cells.
- plan/freed_land.geojson and plan/freed_land_uses.json: hazard key and new use
  of each freed cell.
- plan/districts.geojson: the plan's districts; the gaps are districts.

Method:
1. A 20 m cell is green when its shares of tree cover, shrubland, grassland,
   wetland, mangroves and moss and lichen add up to at least 0.5. Cropland is
   left out: in Valencia it is the farmed huerta and the Albufera rice paddies,
   which are not public green spaces. A sensitivity counts cropland as green.
2. Plan: on freed cells, the classes in the use's converts_to_green take the
   use's target cover. That share counts as green unless the target cover is
   cropland (huerta fields, rice paddies). District cells keep today's cover,
   because the plan builds no new land.
3. Only green land at least 3 cells of 20 m wide counts (morphological opening
   with a 3 x 3 square): tree-lined streets, medians and narrow verges drop out.
   Street trees belong to the "30" (canopy) part of the rule, not to the
   "300", which asks for a park. Green cells that touch at an edge or a corner
   form one green space; it counts when its area is at least 1 ha. Green
   spaces inside the tiles but outside the city count too. Sensitivities:
   without the opening, 0.5 ha minimum, cropland counted as green.
4. Distance: straight line from each 20 m cell centre to the nearest centre of a
   cell of a counted green space, from an exact Euclidean distance transform on
   the 20 m raster with cell sides in metres at each latitude.
5. The residents of a 100 m cell are spread over its 25 cells of 20 m by
   built-up share, or evenly where the cell has no built-up land. Residents
   within 300 m = residents x the weighted share of those cells within 300 m.

Straight-line distance underestimates the walk: blocks, the river bed, rail
lines and motorways make the walking route longer, so fewer residents reach a
green space within a 300 m walk than within 300 m in a straight line.
WorldCover cannot tell public from private green (gardens, golf courses,
private estates count) and says nothing about quality.

Usage: uv run python -m twin_api.plan.green_access (from backend/)
Outputs: plan/green_access.json, plan/green_access_gaps.geojson,
data/numbers.d/green_access.json
"""
from __future__ import annotations

import csv
import json
import math
from array import array

from ..grid import read_grid, read_tags
from ..paths import REPO_ROOT as ROOT

PLAN = ROOT / "plan"
SCRIPT = "backend/twin_api/plan/green_access.py"
COMMAND = "uv run python -m twin_api.plan.green_access (from backend/)"
TILES = [
    ("f918acca8b8e9845", "data/raw/f918acca8b8e9845_export-grid-land-cover-wildfire.tif"),
    ("3196f065595ece15", "data/raw/3196f065595ece15_export-grid-land-cover-wildfire.tif"),
]
GRID_100 = "data/raw/6b9539797ece4388_export-grid-population-built-surface-flo.tif"
C_POP = "6b9539797ece4388"
C_TILES = [cid for cid, _ in TILES]
PLAN_IDS = ["6b9539797ece4388", "28b471bd4bc88dc6", "9924905561477caa"]  # receipts of plan.districts

PUBLIC_GREEN = ("tree cover", "shrubland", "grassland", "wetland", "mangroves", "moss and lichen")
FARMLAND = "cropland"
GREEN_MIN_SHARE = 0.5
MAX_DIST_M = 300.0
MIN_HA = 1.0
MIN_HA_SENSITIVITY = 0.5
N_GAPS = 10
M_PER_DEG_LAT = 110574.0
M_PER_DEG_LON = 111320.0
INF = float("inf")

SOURCE_RULE = {
    "rule": "3-30-300, the 300: no more than 300 m to the nearest public green space from every residence",
    "min_green_space_ha": MIN_HA,
    "min_green_space_source": ("WHO Regional Office for Europe (2017), Urban green spaces: a brief for action, "
                               "as cited in Konijnendijk 2023: a public green space of at least one hectare "
                               "within 300 m of every home"),
    "paper": "Konijnendijk C.C. (2023) Journal of Forestry Research 34, 821-830",
    "url": "https://doi.org/10.1007/s11676-022-01523-z",
    "distance": ("straight line; the paper gives 300 m as about a 5-minute walk and cites studies that use "
                 "300 m buffers"),
}


# ---------------------------------------------------------------- raster

def load_raster():
    """Both 20 m tiles as one raster.

    Returns meta (west, north, pixel_deg, width, height), four arrays per cell
    (public green share, cropland share, built-up share, bare share; NaN reads 0)
    and the mask of cells without land cover data."""
    parts = []
    for cid, rel in TILES:
        names, bands, meta = read_grid(str(ROOT / rel))
        idx = {n.split(":", 1)[1]: k for k, n in enumerate(names) if n and n.startswith("land_cover:")}
        n = meta["width"] * meta["height"]

        def total(classes, bands=bands, idx=idx, n=n):
            out = array("f", bytes(4 * n))
            for c in classes:
                for i, v in enumerate(bands[idx[c]]):
                    if v == v and v > 0:
                        out[i] += v
            return out

        nodata = bytearray(1 if v != v else 0 for v in bands[idx["built-up"]])
        parts.append((meta, total(PUBLIC_GREEN), total([FARMLAND]), total(["built-up"]), total(["bare"]), nodata))
        del bands
    (m0, *a0, nd0), (m1, *a1, nd1) = parts
    a0, a1 = a0 + [nd0], a1 + [nd1]
    p = m0["pixel_deg"]
    assert m0["width"] == m1["width"] and abs(m0["west"] - m1["west"]) < p * 1e-3 and m0["pixel_deg"] == m1["pixel_deg"]
    off = (m0["north"] - m1["north"]) / p
    row_off = round(off)
    assert abs(off - row_off) < 0.05 and 0 < row_off <= m0["height"], "tiles do not stack"
    w = m0["width"]
    height = row_off + m1["height"]
    arrays = []
    for top, bottom in zip(a0, a1):
        arrays.append(top[: row_off * w] + bottom)  # the south tile wins where they overlap
    nodata = arrays.pop()
    meta = {"west": m0["west"], "north": m0["north"], "pixel_deg": p, "width": w, "height": height,
            "row_offset_south_tile": row_off, "cells_without_land_cover": sum(nodata)}
    return meta, arrays, nodata


def cell_sides(meta):
    """Metres per 20 m cell: dy for all rows, dx per row (cosine of the row's latitude)."""
    p = meta["pixel_deg"]
    dy = p * M_PER_DEG_LAT
    dx = [p * M_PER_DEG_LON * math.cos(math.radians(meta["north"] - (r + 0.5) * p)) for r in range(meta["height"])]
    return dx, dy


# ---------------------------------------------------------------- green spaces

def label_green(green, width, height, area_row):
    """8-connected green spaces. Returns the label per cell (-1 = not green) and the area in m2 per label."""
    labels = array("i", [-1]) * (width * height)
    areas = []
    for start in range(width * height):
        if not green[start] or labels[start] >= 0:
            continue
        lab = len(areas)
        labels[start] = lab
        stack = [start]
        a = 0.0
        while stack:
            i = stack.pop()
            r, c = divmod(i, width)
            a += area_row[r]
            for rr in (r - 1, r, r + 1):
                if rr < 0 or rr >= height:
                    continue
                base = rr * width
                for cc in (c - 1, c, c + 1):
                    if cc < 0 or cc >= width:
                        continue
                    j = base + cc
                    if green[j] and labels[j] < 0:
                        labels[j] = lab
                        stack.append(j)
        areas.append(a)
    return labels, areas


def open3x3(m, width, height):
    """Morphological opening with a 3 x 3 square: keeps green cells that belong to a fully green 3 x 3 block."""
    er = bytearray(width * height)
    for r in range(1, height - 1):
        for c in range(1, width - 1):
            i = r * width + c
            if (m[i] and m[i - 1] and m[i + 1] and m[i - width] and m[i + width] and m[i - width - 1]
                    and m[i - width + 1] and m[i + width - 1] and m[i + width + 1]):
                er[i] = 1
    out = bytearray(width * height)
    for r in range(1, height - 1):
        for c in range(1, width - 1):
            i = r * width + c
            if er[i]:
                for j in (i - width - 1, i - width, i - width + 1, i - 1, i, i + 1,
                          i + width - 1, i + width, i + width + 1):
                    out[j] = 1
    return out


def dt1d(f, step):
    """Squared distance transform of one line (Felzenszwalb and Huttenlocher 2012): out[q] = min_p f[p] + (step (q - p))^2."""
    n = len(f)
    v, z = [], []
    for q in range(n):
        fq = f[q]
        if fq == INF:
            continue
        a = fq + (q * step) ** 2
        s = -INF
        while v:
            p = v[-1]
            s = (a - (f[p] + (p * step) ** 2)) / (2 * step * (q - p))
            if s <= z[-1]:
                v.pop()
                z.pop()
            else:
                break
        if not v:
            s = -INF
        v.append(q)
        z.append(s)
    if not v:
        return [INF] * n
    out = [0.0] * n
    k, m = 0, len(v)
    for q in range(n):
        x = q * step
        while k + 1 < m and z[k + 1] <= x:
            k += 1
        d = x - v[k] * step
        out[q] = d * d + f[v[k]]
    return out


def distance_sq(target, width, height, dx, dy):
    """Squared straight-line distance in m2 from every cell centre to the nearest target cell centre."""
    cols = [None] * width
    for c in range(width):
        cols[c] = dt1d([0.0 if target[r * width + c] else INF for r in range(height)], dy)
    out = array("d", bytes(8 * width * height))
    for r in range(height):
        row = dt1d([cols[c][r] for c in range(width)], dx[r])
        out[r * width:(r + 1) * width] = array("d", row)
    return out


# ---------------------------------------------------------------- plan inputs

def ring_contains(ring, x, y):
    inside = False
    n = len(ring)
    for k in range(n - 1 if ring[0] == ring[-1] else n):
        x1, y1 = ring[k]
        x2, y2 = ring[(k + 1) % n]
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside


def contains(geom, x, y):
    polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
    for poly in polys:
        if ring_contains(poly[0], x, y) and not any(ring_contains(h, x, y) for h in poly[1:]):
            return True
    return False


def bbox(geom):
    polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
    xs = [pt[0] for poly in polys for pt in poly[0]]
    ys = [pt[1] for poly in polys for pt in poly[0]]
    return min(xs), min(ys), max(xs), max(ys)


def hazard_key(hazards):
    return "+".join(sorted({h.split(":")[0] for h in hazards}))


def use_for(key, uses, fallback):
    if key in uses:
        return uses[key]
    for h in fallback:
        if h in key.split("+"):
            return uses[h]
    return None


def read_cells():
    rows = list(csv.DictReader(open(PLAN / "cells.csv", encoding="utf-8")))
    for r in rows:
        r["x"], r["y"] = int(r["x"]), int(r["y"])
        r["lon"], r["lat"] = float(r["lon"]), float(r["lat"])
        r["today"] = float(r["population_today"] or 0)
        r["plan"] = float(r["residents_plan"] or 0)
    return rows


def freed_use_per_cell(cells):
    """Use of each freed cell: the freed_land feature that contains the cell centre."""
    freed = json.loads((PLAN / "freed_land.geojson").read_text(encoding="utf-8"))
    uses_doc = json.loads((PLAN / "freed_land_uses.json").read_text(encoding="utf-8"))
    uses, fallback = uses_doc["uses"], uses_doc["fallback_priority"]
    feats = [(bbox(f["geometry"]), f) for f in freed["features"]]
    out = {}
    for c in cells:
        x, y = c["lon"], c["lat"]
        for (x0, y0, x1, y1), f in feats:
            if x0 <= x <= x1 and y0 <= y <= y1 and contains(f["geometry"], x, y):
                key = hazard_key(f["properties"].get("hazards", []))
                out[(c["x"], c["y"])] = (f["properties"]["id"], key, use_for(key, uses, fallback))
                break
    return out, freed


# ---------------------------------------------------------------- the count

def grid100_meta():
    _, t = read_tags(open(ROOT / GRID_100, "rb").read())
    return {"west": t[33922][3], "north": t[33922][4], "pixel_deg": t[33550][0]}


def cell_blocks(meta, m100):
    """20 m cell index ranges of each 100 m cell: (row0, col0, ratio)."""
    p = meta["pixel_deg"]
    ratio = round(m100["pixel_deg"] / p)
    assert abs(m100["pixel_deg"] / p - ratio) < 1e-6
    row0 = (meta["north"] - m100["north"]) / p
    col0 = (m100["west"] - meta["west"]) / p
    assert abs(row0 - round(row0)) < 0.05 and abs(col0 - round(col0)) < 0.05, "grids are not aligned"
    return round(row0), round(col0), ratio


def weights_per_cell(cells, meta, builtup, blocks):
    """Per 100 m cell: the 20 m cell indices and their weights (built-up share, or even)."""
    row0, col0, ratio = blocks
    w = meta["width"]
    out = {}
    outside = 0
    for c in cells:
        idx = []
        for j in range(ratio):
            r = row0 + c["y"] * ratio + j
            for i in range(ratio):
                k = col0 + c["x"] * ratio + i
                if 0 <= r < meta["height"] and 0 <= k < w:
                    idx.append(r * w + k)
                else:
                    outside += 1
        wt = [builtup[i] for i in idx]
        s = sum(wt)
        out[(c["x"], c["y"])] = (idx, [v / s for v in wt] if s > 0 else [1 / len(idx)] * len(idx))
    return out, outside


def count(cells, cw, dist2, field):
    """Residents within 300 m, residents in total, and per cell (within share, weighted distance)."""
    lim = MAX_DIST_M ** 2
    within = total = 0.0
    per = {}
    for c in cells:
        res = c[field]
        idx, wt = cw[(c["x"], c["y"])]
        share = sum(w for i, w in zip(idx, wt) if dist2[i] <= lim)
        dist = sum(w * math.sqrt(dist2[i]) for i, w in zip(idx, wt)) if res > 0 else None
        per[(c["x"], c["y"])] = (share, dist)
        within += res * share
        total += res
    return within, total, per


def green_masks(public, crop, builtup, bare, cells, freed_use, blocks, meta):
    """Green 20 m cells today and in the plan, without and with cropland."""
    n = meta["width"] * meta["height"]
    pub_plan = array("f", public)
    crop_plan = array("f", crop)
    row0, col0, ratio = blocks
    w = meta["width"]
    converted_ha = {"public": 0.0, "farmland": 0.0}
    dx, dy = cell_sides(meta)
    for c in cells:
        hit = freed_use.get((c["x"], c["y"]))
        if not hit or hit[2] is None:
            continue
        use = hit[2]
        conv = use["converts_to_green"]
        farm = FARMLAND in use["target_cover"]
        for j in range(ratio):
            r = row0 + c["y"] * ratio + j
            for i in range(ratio):
                k = r * w + col0 + c["x"] * ratio + i
                share = (builtup[k] if "built-up" in conv else 0.0) + (bare[k] if "bare" in conv else 0.0)
                if share <= 0:
                    continue
                if farm:
                    crop_plan[k] += share
                else:
                    pub_plan[k] += share
                converted_ha["farmland" if farm else "public"] += share * dx[r] * dy / 1e4
    masks = {
        ("today", "public"): bytearray(1 if public[i] >= GREEN_MIN_SHARE else 0 for i in range(n)),
        ("plan", "public"): bytearray(1 if pub_plan[i] >= GREEN_MIN_SHARE else 0 for i in range(n)),
        ("today", "with_cropland"): bytearray(1 if public[i] + crop[i] >= GREEN_MIN_SHARE else 0 for i in range(n)),
        ("plan", "with_cropland"): bytearray(1 if pub_plan[i] + crop_plan[i] >= GREEN_MIN_SHARE else 0 for i in range(n)),
    }
    return masks, converted_ha


def r0(v):
    return int(round(v))


def r1(v):
    return round(v, 1)


def main() -> int:
    plan_meta = json.loads((PLAN / "plan_meta.json").read_text(encoding="utf-8"))
    plan_version = f"{plan_meta['plan']} {plan_meta.get('version', '')}".strip()
    print(f"plan version read: {plan_version} (plan/plan_meta.json)")
    meta, (public, crop, builtup, bare), nodata = load_raster()
    width, height = meta["width"], meta["height"]
    dx, dy = cell_sides(meta)
    area_row = [d * dy for d in dx]
    cells = read_cells()
    blocks = cell_blocks(meta, grid100_meta())
    cw, outside = weights_per_cell(cells, meta, builtup, blocks)
    assert outside == 0, f"{outside} 20 m cells of city cells lie outside the tiles"
    city_nodata = sum(nodata[i] for idx, _ in cw.values() for i in idx)
    city_nodata_res = sum(c["today"] * sum(w for i, w in zip(*cw[(c["x"], c["y"])]) if nodata[i]) for c in cells)
    freed_use, _ = freed_use_per_cell(cells)
    freed_cells = sum(1 for c in cells if c["freed"] == "1")
    masks, converted_ha = green_masks(public, crop, builtup, bare, cells, freed_use, blocks, meta)

    variants = {  # name: (green classes, minimum size in ha, 3 x 3 opening)
        "main": ("public", MIN_HA, True),
        "half_ha": ("public", MIN_HA_SENSITIVITY, True),
        "with_cropland": ("with_cropland", MIN_HA, True),
        "without_opening": ("public", MIN_HA, False),
    }
    results, per_cell = {}, {}
    labelled = {}
    d2_today_main = None
    for when in ("today", "plan"):
        field = when
        for name, (classes, min_ha, opened) in variants.items():
            key = (when, classes, opened)
            if key not in labelled:
                m = masks[(when, classes)]
                labelled[key] = label_green(open3x3(m, width, height) if opened else m, width, height, area_row)
            labels, areas = labelled[key]
            ok = [a >= min_ha * 1e4 for a in areas]
            target = bytearray(1 if (lab >= 0 and ok[lab]) else 0 for lab in labels)
            d2 = distance_sq(target, width, height, dx, dy)
            within, total, per = count(cells, cw, d2, field)
            if (when, name) == ("today", "main"):
                d2_today_main = d2
            results[(when, name)] = {
                "residents_total": r0(total),
                "residents_within_300m": r0(within),
                "residents_beyond_300m": r0(total) - r0(within),
                "share_within_300m_pct": r1(100 * within / total),
                "green_spaces_counted": sum(ok),
                "green_space_area_ha": r1(sum(a for a, k in zip(areas, ok) if k) / 1e4),
            }
            if name == "main":
                per_cell[when] = per
            print(when, name, results[(when, name)])

    # ---- what changes the count: residents moving, or new green
    moved_within, _, _ = count(cells, cw, d2_today_main, "plan")
    decomposition = {
        "plan_residents_today_green_within_300m": r0(moved_within),
        "from_residents_moving": r0(moved_within) - results[("today", "main")]["residents_within_300m"],
        "from_new_green": results[("plan", "main")]["residents_within_300m"] - r0(moved_within),
        "how": ("plan residents counted against today's green spaces give the effect of the moves; the rest of "
                "the change comes from the freed land turned green"),
    }

    # ---- districts and gaps (main variant)
    districts = json.loads((PLAN / "districts.geojson").read_text(encoding="utf-8"))
    by_d = {}
    for c in cells:
        d = c["district"]
        if not d:
            continue
        s = by_d.setdefault(d, {"today": 0.0, "today_within": 0.0, "plan": 0.0, "plan_within": 0.0,
                                "dist_num": 0.0, "dist_den": 0.0, "cells": 0})
        key = (c["x"], c["y"])
        s["cells"] += 1
        for when in ("today", "plan"):
            share, dist = per_cell[when][key]
            s[when] += c[when]
            s[when + "_within"] += c[when] * share
        share, dist = per_cell["plan"][key]
        if c["plan"] > 0 and dist is not None:
            s["dist_num"] += c["plan"] * dist
            s["dist_den"] += c["plan"]
    rows = []
    for d, s in by_d.items():
        rows.append({
            "district": d,
            "cells": s["cells"],
            "residents_today": r0(s["today"]),
            "residents_beyond_300m_today": r0(s["today"]) - r0(s["today_within"]),
            "residents_plan": r0(s["plan"]),
            "residents_beyond_300m_plan": r0(s["plan"]) - r0(s["plan_within"]),
            "share_beyond_300m_plan_pct": r1(100 * (1 - s["plan_within"] / s["plan"])) if s["plan"] else None,
            "mean_distance_to_green_space_plan_m": r0(s["dist_num"] / s["dist_den"]) if s["dist_den"] else None,
        })
    rows.sort(key=lambda r: (-r["residents_beyond_300m_plan"], r["district"]))
    geom = {f["properties"]["id"]: f["geometry"] for f in districts["features"]}
    gaps = []
    call_ids = sorted(set(C_TILES + PLAN_IDS))
    for rank, row in enumerate(rows[:N_GAPS], 1):
        gid = f"G-{rank:02d}"
        props = {"id": gid, "rank": rank, **row, "plan": plan_version, "min_green_space_ha": MIN_HA,
                 "max_distance_m": MAX_DIST_M, "distance": "straight line", "call_ids": call_ids}
        gaps.append({"type": "Feature", "id": gid, "properties": props, "geometry": geom[row["district"]]})
    gap_doc = {
        "type": "FeatureCollection",
        "name": "valencia_green_access_gaps",
        "what": (f"The {N_GAPS} districts of housing plan {plan_version} with the most residents farther than "
                 f"{MAX_DIST_M:.0f} m in a straight line from a green space of at least {MIN_HA:g} ha"),
        "rule": SOURCE_RULE,
        "caveat": "Straight-line distance underestimates the walk, so the true gaps are larger.",
        "call_ids": call_ids,
        "features": gaps,
    }
    (PLAN / "green_access_gaps.geojson").write_text(json.dumps(gap_doc, ensure_ascii=False) + "\n")

    def block(when, name):
        return results[(when, name)]

    out = {
        "name": "Residents within 300 m of a green space, today and in the housing plan",
        "plan_version": plan_version,
        "rule": SOURCE_RULE,
        "method": {
            "green_cell": (f"20 m cell with WorldCover shares of {', '.join(PUBLIC_GREEN)} adding up to at least "
                           f"{GREEN_MIN_SHARE}; cropland left out (farmed huerta and rice paddies are not public "
                           "green spaces)"),
            "green_space": ("green cells that belong to a fully green 3 x 3 block of 20 m cells (opening), touching "
                            "at an edge or a corner; counted when at least the minimum size"),
            "plan_change": ("on freed cells the classes in converts_to_green (plan/freed_land_uses.json) take the "
                            "use's target cover; green unless the target cover is cropland; district cells unchanged"),
            "distance": ("straight line between 20 m cell centres, exact Euclidean distance transform; cell sides "
                         f"{r1(dy)} m north-south and {r1(min(dx))} to {r1(max(dx))} m east-west"),
            "residents": ("plan/cells.csv: population_today (population band of grid 6b9539797ece4388) and "
                          "residents_plan; spread over the 25 cells of 20 m by built-up share, evenly where a "
                          "cell has no built-up land"),
            "green_outside_city": "green spaces in the tiles' box outside the city count",
        },
        "caveats": [
            ("Straight-line distance underestimates the walking distance: blocks, the Turia bed, rail lines and "
             "motorways make the route longer, so fewer residents reach a green space within a 300 m walk."),
            ("WorldCover cannot tell public from private green: gardens, golf courses and private estates count "
             "as green spaces, and quality is not known."),
            "Beaches are bare land in WorldCover and do not count as green spaces.",
            "Distances run between cell centres, so a green space can be up to about 10 m closer than measured.",
        ],
        "today": block("today", "main"),
        "plan": block("plan", "main"),
        "change": {
            "residents_within_300m": block("plan", "main")["residents_within_300m"] - block("today", "main")["residents_within_300m"],
            "share_within_300m_pp": r1(block("plan", "main")["share_within_300m_pct"] - block("today", "main")["share_within_300m_pct"]),
            "residents_beyond_300m": block("plan", "main")["residents_beyond_300m"] - block("today", "main")["residents_beyond_300m"],
            "green_spaces_counted": block("plan", "main")["green_spaces_counted"] - block("today", "main")["green_spaces_counted"],
            "decomposition": decomposition,
        },
        "sensitivity": {
            "half_ha": {"what": f"minimum green space {MIN_HA_SENSITIVITY} ha", "today": block("today", "half_ha"),
                        "plan": block("plan", "half_ha")},
            "with_cropland": {"what": "cropland counts as green", "today": block("today", "with_cropland"),
                              "plan": block("plan", "with_cropland")},
            "without_opening": {"what": "no 3 x 3 opening: tree-lined streets and narrow strips count as green space",
                                "today": block("today", "without_opening"), "plan": block("plan", "without_opening")},
        },
        "plan_green_added_ha": {"public": r1(converted_ha["public"]), "farmland": r1(converted_ha["farmland"])},
        "districts": rows,
        "data_notes": {
            "raster_20m": {k: meta[k] for k in ("west", "north", "pixel_deg", "width", "height", "row_offset_south_tile")},
            "cells_20m_without_land_cover_in_tiles": meta["cells_without_land_cover"],
            "cells_20m_without_land_cover_in_city_cells": city_nodata,
            "residents_today_on_cells_without_land_cover": r1(city_nodata_res),
            "city_cells_100m": len(cells),
            "city_cells_100m_outside_tiles": 0,
            "freed_cells_100m": freed_cells,
            "freed_cells_with_use": sum(1 for v in freed_use.values() if v[2] is not None),
        },
        "inputs": [rel for _, rel in TILES] + ["plan/cells.csv", "plan/freed_land.geojson",
                                               "plan/freed_land_uses.json", "plan/districts.geojson",
                                               "plan/plan_meta.json"],
        "call_ids": {"tiles_20m": C_TILES, "population": C_POP, "plan": PLAN_IDS},
    }
    (PLAN / "green_access.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    numbers = {"area": "green_access", "numbers": register(out, gaps)}
    (ROOT / "data/numbers.d/green_access.json").write_text(json.dumps(numbers, indent=1, ensure_ascii=False) + "\n")
    print(json.dumps({"today": out["today"], "plan": out["plan"], "change": out["change"]}, indent=1))
    print(f"wrote plan/green_access.json, plan/green_access_gaps.geojson, data/numbers.d/green_access.json "
          f"({len(numbers['numbers'])} numbers)")
    return 0


def register(o, gaps):
    """Entries of data/numbers.d/green_access.json (schema: data/numbers.d/README.md)."""
    pv = o["plan_version"]
    today_ids = sorted(set(C_TILES + [C_POP]))
    plan_ids = sorted(set(C_TILES + PLAN_IDS))
    both_ids = sorted(set(today_ids + plan_ids))
    base_inputs = [rel for _, rel in TILES] + ["plan/cells.csv"]
    plan_inputs = base_inputs + ["plan/freed_land.geojson", "plan/freed_land_uses.json", "plan/plan_meta.json"]
    rule = (f"straight line from home to the nearest green space of at least {MIN_HA:g} ha "
            "(3-30-300 rule, Konijnendijk 2023; size from WHO Europe 2017)")
    step_within = ("residents of each 100 m cell spread over its 20 m cells by built-up share; summed over the "
                   "20 m cells within 300 m (exact distance transform) of a green space; green = WorldCover tree, "
                   "shrub, grass, wetland, mangrove or moss share at least 0.5, cropland left out; only green "
                   "land at least 3 cells wide (3 x 3 opening); green space = 8-connected, at least the minimum size")
    caveat = "Straight-line distance underestimates the walk, so the share within a 300 m walk is lower."

    def entry(sid, unit, text, ids, inputs, step, path, rnd, note=caveat):
        return {"id": f"valencia.green_access.{sid}", "value": _get(o, path, gaps), "unit": unit, "text": text,
                "source": {"kind": "script", "script": SCRIPT, "command": COMMAND, "inputs": inputs,
                           "call_ids": ids, "step": step,
                           "output": "plan/green_access_gaps.geojson" if path.startswith("features") else "plan/green_access.json",
                           "path": path, "round": rnd},
                "note": note}

    e = [
        entry("today.residents_within_300m", "residents",
              f"Residents of Valencia who live within 300 m in a straight line of a green space of at least {MIN_HA:g} ha today.",
              today_ids, base_inputs, step_within, "today.residents_within_300m", 0),
        entry("today.share_within_300m_pct", "%",
              f"Share of Valencia's residents who live within 300 m in a straight line of a green space of at least {MIN_HA:g} ha today.",
              today_ids, base_inputs, "100 x residents within 300 m / all residents", "today.share_within_300m_pct", 1),
        entry("today.residents_beyond_300m", "residents",
              f"Residents of Valencia who live farther than 300 m in a straight line from any green space of at least {MIN_HA:g} ha today.",
              today_ids, base_inputs, "all residents - residents within 300 m", "today.residents_beyond_300m", 0),
        entry("plan.residents_within_300m", "residents",
              f"Residents of Valencia who live within 300 m in a straight line of a green space of at least {MIN_HA:g} ha in housing plan {pv}.",
              plan_ids, plan_inputs, step_within + "; plan residents from plan/cells.csv; freed land greened by its use",
              "plan.residents_within_300m", 0),
        entry("plan.share_within_300m_pct", "%",
              f"Share of Valencia's residents who live within 300 m in a straight line of a green space of at least {MIN_HA:g} ha in housing plan {pv}.",
              plan_ids, plan_inputs, "100 x residents within 300 m / all residents", "plan.share_within_300m_pct", 1),
        entry("plan.residents_beyond_300m", "residents",
              f"Residents of Valencia who live farther than 300 m in a straight line from any green space of at least {MIN_HA:g} ha in housing plan {pv}.",
              plan_ids, plan_inputs, "all residents - residents within 300 m", "plan.residents_beyond_300m", 0),
        entry("change.residents_within_300m", "residents",
              f"Change in the number of residents within 300 m of a green space of at least {MIN_HA:g} ha from today to housing plan {pv}.",
              both_ids, plan_inputs, "plan - today", "change.residents_within_300m", 0),
        entry("change.share_within_300m_pp", "percentage points",
              f"Change in the share of residents within 300 m of a green space of at least {MIN_HA:g} ha from today to housing plan {pv}.",
              both_ids, plan_inputs, "plan share - today share", "change.share_within_300m_pp", 1),
        entry("change.from_residents_moving", "residents",
              f"Part of the change in residents within 300 m of a green space that comes from residents moving in housing plan {pv}, with today's green spaces.",
              both_ids, plan_inputs, "plan residents against today's green spaces - today's residents against today's green spaces",
              "change.decomposition.from_residents_moving", 0),
        entry("change.from_new_green", "residents",
              f"Part of the change in residents within 300 m of a green space that comes from the freed land turned green in housing plan {pv}.",
              both_ids, plan_inputs, "plan count - plan residents against today's green spaces",
              "change.decomposition.from_new_green", 0),
        entry("today.green_spaces_count", "count",
              f"Green spaces of at least {MIN_HA:g} ha in the 20 m land cover tiles that cover Valencia's bounding box today.",
              C_TILES, base_inputs[:2], "8-connected green 20 m cells; spaces of at least the minimum size", "today.green_spaces_counted", 0,
              note="Includes green spaces inside the tiles but outside the city boundary."),
        entry("plan.green_spaces_count", "count",
              f"Green spaces of at least {MIN_HA:g} ha in the same tiles in housing plan {pv}.",
              plan_ids, plan_inputs, "as today, with freed land greened by its use", "plan.green_spaces_counted", 0,
              note="Neighbouring green cells merge, so new green can lower the count while it adds area."),
        entry("sensitivity_half_ha.today_share_pct", "%",
              "Share of Valencia's residents within 300 m in a straight line of a green space of at least 0.5 ha today.",
              today_ids, base_inputs, "as the main count with a 0.5 ha minimum", "sensitivity.half_ha.today.share_within_300m_pct", 1),
        entry("sensitivity_half_ha.plan_share_pct", "%",
              f"Share of Valencia's residents within 300 m in a straight line of a green space of at least 0.5 ha in housing plan {pv}.",
              plan_ids, plan_inputs, "as the main count with a 0.5 ha minimum", "sensitivity.half_ha.plan.share_within_300m_pct", 1),
        entry("sensitivity_cropland.today_share_pct", "%",
              f"Share of Valencia's residents within 300 m in a straight line of a green space of at least {MIN_HA:g} ha today, with cropland counted as green.",
              today_ids, base_inputs, "as the main count with cropland counted as green", "sensitivity.with_cropland.today.share_within_300m_pct", 1),
        entry("sensitivity_no_opening.today_share_pct", "%",
              f"Share of Valencia's residents within 300 m in a straight line of a green space of at least {MIN_HA:g} ha today, with tree-lined streets and narrow strips counted as green space.",
              today_ids, base_inputs, "as the main count without the 3 x 3 opening", "sensitivity.without_opening.today.share_within_300m_pct", 1),
        entry("sensitivity_no_opening.plan_share_pct", "%",
              f"Share of Valencia's residents within 300 m in a straight line of a green space of at least {MIN_HA:g} ha in housing plan {pv}, with tree-lined streets and narrow strips counted as green space.",
              plan_ids, plan_inputs, "as the main count without the 3 x 3 opening", "sensitivity.without_opening.plan.share_within_300m_pct", 1),
        entry("sensitivity_cropland.plan_share_pct", "%",
              f"Share of Valencia's residents within 300 m in a straight line of a green space of at least {MIN_HA:g} ha in housing plan {pv}, with cropland counted as green.",
              plan_ids, plan_inputs, "as the main count with cropland counted as green", "sensitivity.with_cropland.plan.share_within_300m_pct", 1),
    ]
    for g in gaps:
        gid = g["properties"]["id"]
        sub = gid.lower().replace("-", "_")
        e.append(entry(f"{sub}.residents_beyond_300m", "residents",
                       f"Residents of plan district {g['properties']['district']} who live farther than 300 m in a straight line from a green space of at least {MIN_HA:g} ha in housing plan {pv}.",
                       plan_ids, plan_inputs + ["plan/districts.geojson"],
                       "district cells: plan residents x share of their 20 m cells beyond 300 m",
                       f"features[id={gid}].properties.residents_beyond_300m_plan", 0))
    return e


def _get(o, path, gaps):
    if path.startswith("features[id="):
        gid = path[len("features[id="):path.index("]")]
        g = next(f for f in gaps if f["properties"]["id"] == gid)
        return g["properties"][path.split(".")[-1]]
    v = o
    for part in path.split("."):
        v = v[part]
    return v


if __name__ == "__main__":
    raise SystemExit(main())
