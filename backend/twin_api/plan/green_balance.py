"""Green balance of the housing plan: green area, biomass and greenness today vs plan.

Inputs (all files in the repo; the call_id is the file prefix):
- 100 m grid 6b9539797ece4388: population, built surface, counted zone bands.
- 100 m grid 28b471bd4bc88dc6: WorldCover class shares, greenness (NDVI),
  biomass. Units are read from the GeoTIFF band metadata.
- protected areas 856950611c608c50: outline of the Parc Natural de l'Albufera.
- find_place 6d3ee25abd3381f0 (in data/calllog.jsonl): official city area.
- read_sites on the city boundary e39384d8b7900f24 with land_cover and
  biomass (in data/calllog.jsonl, latest call; e53002a64899f76c): today.
- plan/freed_land.geojson, plan/districts.geojson, plan/plan_meta.json:
  whatever plan version is in the repo; the version read is printed.
- plan/freed_land_uses.json: new use per hazard key.

Rules:
- Green = WorldCover tree cover, shrubland, grassland, cropland, wetland,
  mangroves, moss and lichen (the list in backend/twin_api/plan/build.py).
  Green area of a cell = green share x cell area. Cell area as in build_plan.py.
- Today: the read_sites receipt on the city boundary (green class shares x
  area_m2; biomass total). Without a receipt in the call log, the grid sum.
  The change to the plan always comes from the grid.
- Plan, freed land: each freed polygon covers a fraction of a cell. On that
  part, the classes in the use's converts_to_green become green; green stays
  green; water stays water (and bare stays bare where the use says so).
- Plan, districts: build_plan.py keeps today's built footprint ("new homes go
  up, not out"), so green there is unchanged. Worst case: every district cell
  that has or could have received residents (no residents today, or meets the
  v0 receiving rule) loses all of its green and biomass.
- Biomass (Mg C per cell, band metadata) of a freed part in the plan =
  max(today's biomass of that part, green area of that part in the plan x
  median biomass per green hectare of today's cells with the same use).
  Same-use cells (ANALOGS) are measured today, never assumed. Cells without
  a biomass value count 0 today; there only the newly green area is credited
  (new green area x median), so missing data cannot inflate the gain.
- Greenness cross-check: NDVI of a freed part in the plan = max(today's NDVI,
  median NDVI of the same-use cells); area-weighted city mean today vs plan.
- Edge cells (as in build_plan.py): share layers describe only the part
  inside the city, so area terms weight edge cells by (official area -
  interior cell area) / edge cell area. Biomass is a sum layer that already
  holds only the inside part and is not weighted. A sensitivity
  (balance_full_cells) counts every cell with its full area.

Usage: uv run python -m twin_api.plan.green_balance (from backend/)
Outputs: plan/green_balance.json, data/numbers.d/green.json
"""
from __future__ import annotations

import bisect
import json
import math
import statistics
import sys
from collections import defaultdict
from pathlib import Path

from ..grid import COMPARED, num, read_grid

from ..paths import REPO_ROOT as ROOT
PLAN = ROOT / "plan"
SCRIPT = "backend/twin_api/plan/green_balance.py"
GRID_A = ROOT / "data/raw/6b9539797ece4388_export-grid-population-built-surface-flo.tif"
GRID_B = ROOT / "data/raw/28b471bd4bc88dc6_export-grid-land-cover-elevation-slope-s.tif"
PROTECTED = ROOT / "data/raw/856950611c608c50_export-features-protected-areas.geojson"
CALLLOG = ROOT / "data/calllog.jsonl"
C_A, C_B, C_PA, C_PLACE = "6b9539797ece4388", "28b471bd4bc88dc6", "856950611c608c50", "6d3ee25abd3381f0"
ALBUFERA = "Parc Natural de l'Albufera"
DATA_VERSION = "2026-12-02b"
CITY_REF = "e39384d8b7900f24"
GREEN = ("tree cover", "shrubland", "grassland", "cropland", "wetland", "mangroves",
         "moss and lichen")
RECEIVE_BUILTUP_MIN, RECEIVE_GREEN_MAX = 0.5, 0.5  # build_plan.py v0 receiving rule
SNAP_STEPS = 20      # polygon edges snap to a 1/20-cell (5 m) lattice ...
SNAP_TOL_DEG = 2e-6  # ... when within 0.2 m (removes build_plan's 0.1 m inset)
SAMPLES = 10         # sub-samples per cell side for non-rectangular polygons


def ring_crossings(rings, lat):
    """Longitudes where the rings cross a parallel (even-odd rule)."""
    xs = []
    for ring in rings:
        for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
            if (y1 > lat) != (y2 > lat):
                xs.append(x1 + (lat - y1) * (x2 - x1) / (y2 - y1))
    return sorted(xs)


def polygons(geom):
    if geom["type"] == "Polygon":
        return [geom["coordinates"]]
    if geom["type"] == "MultiPolygon":
        return geom["coordinates"]
    raise SystemExit(f"unsupported geometry {geom['type']}")


def is_rect(poly):
    ring = poly[0]
    if len(poly) > 1 or len(ring) != 5:
        return False
    xs = {round(p[0], 9) for p in ring}
    ys = {round(p[1], 9) for p in ring}
    return len(xs) == 2 and len(ys) == 2


def cell_cover(geom, g):
    """{cell index: covered fraction} for one feature geometry on the grid g."""
    px, west, north, width, height = g["px"], g["west"], g["north"], g["width"], g["height"]

    def snap(t):
        """Grid position in cell units, snapped to the 1/SNAP_STEPS lattice when close."""
        r = round(t * SNAP_STEPS) / SNAP_STEPS
        return r if abs(t - r) * px < SNAP_TOL_DEG else t

    out = defaultdict(float)
    for poly in polygons(geom):
        if is_rect(poly):
            cx = [snap((p[0] - west) / px) for p in poly[0]]
            cy = [snap((north - p[1]) / px) for p in poly[0]]
            cx0, cx1, cy0, cy1 = min(cx), max(cx), min(cy), max(cy)
            for y in range(max(0, math.floor(cy0)), min(height, math.ceil(cy1))):
                oy = min(cy1, y + 1) - max(cy0, y)
                for x in range(max(0, math.floor(cx0)), min(width, math.ceil(cx1))):
                    ox = min(cx1, x + 1) - max(cx0, x)
                    if ox * oy > 1e-9:
                        out[y * width + x] += ox * oy
            continue
        lons = [p[0] for p in poly[0]]
        lats = [p[1] for p in poly[0]]
        x0, x1 = math.floor((min(lons) - west) / px), math.ceil((max(lons) - west) / px)
        y0, y1 = math.floor((north - max(lats)) / px), math.ceil((north - min(lats)) / px)
        for y in range(max(0, y0), min(height, y1)):
            for a in range(SAMPLES):
                lat = north - (y + (a + 0.5) / SAMPLES) * px
                xs = ring_crossings(poly, lat)
                for x in range(max(0, x0), min(width, x1)):
                    hits = sum(bisect.bisect_left(xs, west + (x + (b + 0.5) / SAMPLES) * px) % 2
                               for b in range(SAMPLES))
                    if hits:
                        out[y * width + x] += hits / SAMPLES ** 2
    return out


def r1(v):
    return round(v, 1)


def main() -> int:
    meta_plan = json.loads((PLAN / "plan_meta.json").read_text())
    plan_version = meta_plan.get("plan")
    freed_fc = json.loads((PLAN / "freed_land.geojson").read_text())
    dist_fc = json.loads((PLAN / "districts.geojson").read_text())
    uses_doc = json.loads((PLAN / "freed_land_uses.json").read_text())
    uses = uses_doc["uses"]
    file_versions = {freed_fc.get("plan", {}).get("plan"), dist_fc.get("plan", {}).get("plan")}
    print(f"plan version read: {plan_version} (plan_meta.json); geojson says {sorted(map(str, file_versions))}")

    check_data_version()
    na, ba, ma = read_grid(str(GRID_A))
    nb, bb, mb = read_grid(str(GRID_B))
    assert all(ma[k] == mb[k] for k in ("width", "height", "pixel_deg", "west", "north"))
    width, height, px = ma["width"], ma["height"], ma["pixel_deg"]
    west, north = ma["west"], ma["north"]
    grid = {"px": px, "west": west, "north": north, "width": width, "height": height}
    n_cells = width * height
    A = {k: i for i, k in enumerate(na)}
    B = {k: i for i, k in enumerate(nb)}
    units_b = dict(zip(nb, read_units(GRID_B)))
    pop, built = ba[A["population"]], ba[A["built_surface"]]
    counted = [h for h in COMPARED if h in A]
    inside = [not math.isnan(v) for v in pop]
    cls = {k.split(":", 1)[1]: bb[B[k]] for k in nb if k.startswith("land_cover:")}
    bio, ndvi = bb[B["biomass"]], bb[B["greenness"]]

    def share(c, i):
        return num(cls[c][i])

    green = [sum(share(c, i) for c in GREEN) for i in range(n_cells)]
    zone = {h.split(":")[0]: [num(ba[A[h]][i]) > 0 for i in range(n_cells)] for h in counted}
    any_zone = [any(z[i] for z in zone.values()) for i in range(n_cells)]

    def area_ha(i):  # same formula as build_plan.py
        lat = north - (i // width + 0.5) * px
        return (px * 111320 * math.cos(math.radians(lat))) * (px * 110574) / 1e4

    def is_edge(i):  # same rule as build_plan.py
        y, x = divmod(i, width)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                yy, xx = y + dy, x + dx
                if not (0 <= yy < height and 0 <= xx < width) or not inside[yy * width + xx]:
                    return True
        return False

    cells = [i for i in range(n_cells) if inside[i]]
    edge = {i for i in cells if is_edge(i)}
    area = {i: area_ha(i) for i in cells}

    def built_ring(i, r=2):
        y, x = divmod(i, width)
        s = c = 0
        for dy in range(-r, r + 1):
            for dx in range(-r, r + 1):
                yy, xx = y + dy, x + dx
                if (dy or dx) and 0 <= yy < height and 0 <= xx < width and inside[yy * width + xx]:
                    s += share("built-up", yy * width + xx)
                    c += 1
        return s / c if c else 0.0

    # Albufera outline: cell centre inside the protected-area polygon
    pa = json.loads(PROTECTED.read_text())
    alb_geom = [f for f in pa["features"] if f["properties"].get("name") == ALBUFERA]
    assert len(alb_geom) == 1, "Albufera polygon not found"
    alb_rings = [r for p in polygons(alb_geom[0]["geometry"]) for r in p]
    in_alb = set()
    for y in range(height):
        xs = ring_crossings(alb_rings, north - (y + 0.5) * px)
        if not xs:
            continue
        for x in range(width):
            i = y * width + x
            if inside[i] and bisect.bisect_left(xs, west + (x + 0.5) * px) % 2:
                in_alb.add(i)

    def urban_park(i):
        return (green[i] >= 0.6 and share("tree cover", i) + share("grassland", i) >= 0.5
                and share("cropland", i) < 0.1 and share("wetland", i) < 0.1
                and built_ring(i) >= 0.5)

    ANALOGS = {
        "floodable_city_park": lambda i: zone["flood_river"][i] and i not in in_alb and urban_park(i),
        "albufera_dune_wetland": lambda i: (i in in_alb and zone["flood_coast"][i]
                                            and green[i] >= 0.6 and share("cropland", i) < 0.1
                                            and share("tree cover", i) < 0.3),
        "albufera_rice": lambda i: i in in_alb and share("cropland", i) >= 0.6,
        "horta_fields": lambda i: i not in in_alb and share("cropland", i) >= 0.6,
        "city_park": urban_park,
        "tree_stand": lambda i: share("tree cover", i) >= 0.6,
    }
    interior = [i for i in cells if i not in edge]
    analog = {}
    for aid, rule in ANALOGS.items():
        cs = [i for i in interior if rule(i)]
        dens = [num(bio[i]) / (green[i] * area[i]) for i in cs
                if not math.isnan(bio[i]) and green[i] > 0]
        nd = [ndvi[i] for i in cs if not math.isnan(ndvi[i])]
        analog[aid] = {
            "rule": uses_doc["biomass_analogs"].get(aid),
            "cells": len(cs),
            "cells_with_biomass": len(dens),
            "biomass_mgc_per_green_ha_median": round(statistics.median(dens), 3) if dens else None,
            "ndvi_median": round(statistics.median(nd), 3) if nd else None,
        }

    # ---- plan geometry on the grid
    freed_cover = defaultdict(lambda: defaultdict(float))  # cell -> key -> fraction
    keys_seen = defaultdict(int)
    freed_props = defaultdict(lambda: defaultdict(float))
    for f in freed_fc["features"]:
        p = f["properties"]
        key = "+".join(sorted(h.split(":")[0] for h in p["hazards"]))
        keys_seen[key] += 1
        for k in ("residents", "built_m2", "residents_before", "built_m2_before"):
            freed_props[key][k] += num(p.get(k) or 0)
        freed_props[key]["v0_new_use"] = p.get("new_use")
        for i, fr in cell_cover(f["geometry"], grid).items():
            freed_cover[i][key] += fr
    dist_cover = defaultdict(float)
    for f in dist_fc["features"]:
        for i, fr in cell_cover(f["geometry"], grid).items():
            dist_cover[i] += fr

    def use_for(key):
        if key in uses:
            return key, uses[key], False
        for h in uses_doc["fallback_priority"]:
            if h in key.split("+"):
                return h, uses[h], True
        raise SystemExit(f"no use for hazard key {key}")

    over_cover = sum(1 for i, d in freed_cover.items() if sum(d.values()) > 1.001)
    overlap_ha = sum(min(sum(freed_cover[i].values()), dist_cover[i]) * area_ha(i)
                     for i in dist_cover if i in freed_cover)
    outside_cells = sum(1 for i in set(freed_cover) | set(dist_cover) if not inside[i])

    # ---- checks on the receiving cells (districts)
    dist_cells = [i for i in dist_cover if inside[i]]
    new_cells = [i for i in dist_cells if num(pop[i]) == 0]

    def meets_rule(i):
        return num(built[i]) > 0 and share("built-up", i) >= RECEIVE_BUILTUP_MIN and green[i] < RECEIVE_GREEN_MAX

    at_risk = [i for i in dist_cells if num(pop[i]) == 0 or meets_rule(i)]
    receiving = {
        "rule_checked": f"GHSL built surface > 0, WorldCover built-up >= {RECEIVE_BUILTUP_MIN}, green < {RECEIVE_GREEN_MAX} (build_plan.py v0)",
        "district_cells": len(dist_cells),
        "district_cells_without_residents_today": len(new_cells),
        "of_these_breaking_rule": sum(1 for i in new_cells if not meets_rule(i)),
        "of_these_with_built_surface": sum(1 for i in new_cells if num(built[i]) > 0),
        "candidate_cells": len(at_risk),
        "candidate_green_share_mean": round(statistics.mean(green[i] for i in at_risk), 3) if at_risk else None,
        "candidate_green_share_max": math.floor(max(green[i] for i in at_risk) * 1000) / 1000 if at_risk else None,
        "candidate_builtup_share_mean": round(statistics.mean(share("built-up", i) for i in at_risk), 3) if at_risk else None,
        "candidate_cells_with_green": sum(1 for i in at_risk if green[i] > 0),
        "district_cells_in_a_counted_zone_100m": sum(1 for i in dist_cells if any_zone[i]),
    }

    # ---- hazard-proof support: built surface in zone cells not covered by freed land
    zone_built_uncovered = sum(num(built[i]) * max(0.0, 1 - sum(freed_cover[i].values()))
                               for i in cells if any_zone[i] and num(built[i]) > 0)
    zone_pop_uncovered = sum(num(pop[i]) * max(0.0, 1 - sum(freed_cover[i].values()) - dist_cover.get(i, 0.0))
                             for i in cells if any_zone[i] and num(pop[i]) > 0)

    # ---- the balance, for a given area weight per cell
    official_km2 = official_area_km2()
    full_ha = sum(area.values())
    edge_ha = sum(area[i] for i in edge)
    edge_factor = (official_km2 * 100 - (full_ha - edge_ha)) / edge_ha
    receipt = city_receipt()

    def balance(weight):
        """Area terms use the weight. Biomass is a sum layer whose edge cells already
        hold only their part inside the city, so it is never weighted."""
        w = {i: area[i] * weight(i) for i in cells}
        res = {"area_ha": sum(w.values())}
        res["green_today_ha"] = sum(green[i] * w[i] for i in cells)
        res["biomass_today_mgc"] = sum(num(bio[i]) for i in cells)
        nd_cells = [i for i in cells if not math.isnan(ndvi[i])]
        nd_w = sum(w[i] for i in nd_cells)
        res["ndvi_today_mean"] = sum(ndvi[i] * w[i] for i in nd_cells) / nd_w
        per = defaultdict(lambda: defaultdict(float))
        d_green = d_bio = d_ndvi = 0.0
        for i, d in freed_cover.items():
            if not inside[i]:
                continue
            for key, fr in d.items():
                fr = min(fr, 1.0)
                _, use, _ = use_for(key)
                conv = sum(share(c, i) for c in use["converts_to_green"] if c not in GREEN)
                a = fr * w[i]
                g_today, g_new = green[i] * a, conv * a
                an = analog[use["biomass_analog"]]
                dens = an["biomass_mgc_per_green_ha_median"]
                if math.isnan(bio[i]):  # no value today (counts 0): credit only the new green
                    b_today, b_plan = 0.0, g_new * dens
                else:
                    b_today = num(bio[i]) * fr
                    b_plan = max(b_today, (g_today + g_new) * dens)
                q = per[key]
                q["area_ha"] += a
                q["cells"] += fr
                q["green_today_ha"] += g_today
                q["newly_green_ha"] += g_new
                q["water_kept_ha"] += share("water", i) * a
                q["bare_kept_ha"] += (share("bare", i) * a if "bare" not in use["converts_to_green"] else 0.0)
                q["builtup_today_ha"] += share("built-up", i) * a
                q["biomass_today_mgc"] += b_today
                q["biomass_plan_mgc"] += b_plan
                q["cells_without_biomass_value"] += fr if math.isnan(bio[i]) else 0.0
                q["biomass_plan_on_cells_without_value_mgc"] += b_plan if math.isnan(bio[i]) else 0.0
                d_green += g_new
                d_bio += b_plan - b_today
                if not math.isnan(ndvi[i]):
                    n_plan = max(ndvi[i], an["ndvi_median"])
                    q["ndvi_area_ha"] += a
                    q["ndvi_today_sum"] += ndvi[i] * a
                    q["ndvi_plan_sum"] += n_plan * a
                    d_ndvi += (n_plan - ndvi[i]) * a
        res["green_plan_ha"] = res["green_today_ha"] + d_green
        res["biomass_plan_mgc"] = res["biomass_today_mgc"] + d_bio
        res["ndvi_plan_mean"] = res["ndvi_today_mean"] + d_ndvi / nd_w
        res["green_at_risk_ha"] = sum(green[i] * min(dist_cover[i], 1.0) * w[i] for i in at_risk)
        res["biomass_at_risk_mgc"] = sum(num(bio[i]) * min(dist_cover[i], 1.0) for i in at_risk)
        res["per_key"] = per
        return res

    basis = balance(lambda i: edge_factor if i in edge else 1.0)  # official city area
    full = balance(lambda i: 1.0)  # sensitivity: edge cells with their full area

    # ---- greenness vs land cover (cross-check of the green definition)
    pairs = [(green[i], ndvi[i]) for i in cells if not math.isnan(ndvi[i])]
    r_green_ndvi = pearson(pairs)
    nd_green = [v for g_, v in pairs if g_ >= 0.6]
    nd_built = [ndvi[i] for i in cells if not math.isnan(ndvi[i]) and share("built-up", i) >= 0.8]

    # ---- assemble
    per_key_out = {}
    for key in sorted(basis["per_key"]):
        q = basis["per_key"][key]
        ukey, use, fb = use_for(key)
        an = analog[use["biomass_analog"]]
        v0 = freed_props[key]["v0_new_use"]
        per_key_out[key] = {
            "features": keys_seen[key],
            "use_key": ukey, "use_from_fallback": fb,
            "new_use": use["new_use"], "v0_new_use": v0,
            "differs_from_v0": v0 != use["new_use"],
            "converts_to_green": use["converts_to_green"],
            "biomass_analog": use["biomass_analog"],
            "analog_biomass_mgc_per_green_ha": an["biomass_mgc_per_green_ha_median"],
            "analog_ndvi_median": an["ndvi_median"],
            "cells": r1(q["cells"]),
            "area_ha": r1(q["area_ha"]),
            "builtup_today_ha": r1(q["builtup_today_ha"]),
            "green_today_ha": r1(q["green_today_ha"]),
            "newly_green_ha": r1(q["newly_green_ha"]),
            "green_plan_ha": r1(q["green_today_ha"] + q["newly_green_ha"]),
            "water_kept_ha": r1(q["water_kept_ha"]),
            "bare_kept_ha": r1(q["bare_kept_ha"]),
            "biomass_today_mgc": round(q["biomass_today_mgc"]),
            "biomass_plan_mgc": round(q["biomass_plan_mgc"]),
            "cells_without_biomass_value": r1(q["cells_without_biomass_value"]),
            "ndvi_today_mean": round(q["ndvi_today_sum"] / q["ndvi_area_ha"], 3) if q["ndvi_area_ha"] else None,
            "ndvi_plan_mean": round(q["ndvi_plan_sum"] / q["ndvi_area_ha"], 3) if q["ndvi_area_ha"] else None,
            "residents_plan": round(freed_props[key]["residents"]),
            "built_m2_plan": round(freed_props[key]["built_m2"]),
            "residents_before": round(freed_props[key]["residents_before"]),
            "built_m2_before": round(freed_props[key]["built_m2_before"]),
        }

    def summary(b, rec=None):
        """Today from the read_sites receipt when the call log has it, else from the grid;
        the change always from the grid. Parts are rounded first so that plan = today + change."""
        pk = b["per_key"].values()
        if rec:
            area_ha, g_today, bio_today = rec["area_ha"], rec["green_ha"], rec["biomass_total_mgc"]
        else:
            area_ha, g_today, bio_today = b["area_ha"], b["green_today_ha"], b["biomass_today_mgc"]
        g_today, d_green = r1(g_today), r1(b["green_plan_ha"] - b["green_today_ha"])
        bio_today, d_bio = round(bio_today), round(b["biomass_plan_mgc"] - b["biomass_today_mgc"])
        risk_g, risk_b = r1(b["green_at_risk_ha"]), round(b["biomass_at_risk_mgc"])
        g_plan, bio_plan = r1(g_today + d_green), bio_today + d_bio
        return {
            "today_source": f"read_sites {rec['call_id']}" if rec else "100 m grid",
            "today_call_id": rec["call_id"] if rec else None,
            "city_area_ha": r1(area_ha),
            "green_today_ha": g_today,
            "green_plan_ha": g_plan,
            "green_delta_ha": d_green,
            "green_delta_pct": round(100 * d_green / g_today, 2),
            "green_today_share_pct": round(100 * g_today / area_ha, 2),
            "green_plan_share_pct": round(100 * g_plan / area_ha, 2),
            "green_plan_worst_case_ha": r1(g_plan - risk_g),
            "green_delta_worst_case_ha": r1(d_green - risk_g),
            "green_at_risk_in_receiving_cells_ha": risk_g,
            "biomass_today_mgc": bio_today,
            "biomass_plan_mgc": bio_plan,
            "biomass_delta_mgc": d_bio,
            "biomass_delta_pct": round(100 * d_bio / bio_today, 2),
            "biomass_plan_worst_case_mgc": bio_plan - risk_b,
            "biomass_at_risk_in_receiving_cells_mgc": risk_b,
            "biomass_delta_from_cells_without_value_today_mgc": round(sum(q["biomass_plan_on_cells_without_value_mgc"] for q in pk)),
            "ndvi_today_mean": round(b["ndvi_today_mean"], 4),
            "ndvi_plan_mean": round(b["ndvi_plan_mean"], 4),
            "grid_green_today_ha": r1(b["green_today_ha"]),
            "grid_biomass_today_mgc": round(b["biomass_today_mgc"]),
            "freed_area_ha": r1(sum(q["area_ha"] for q in pk)),
            "freed_builtup_today_ha": r1(sum(q["builtup_today_ha"] for q in pk)),
            "freed_green_today_ha": r1(sum(q["green_today_ha"] for q in pk)),
            "freed_newly_green_ha": r1(sum(q["newly_green_ha"] for q in pk)),
            "freed_water_kept_ha": r1(sum(q["water_kept_ha"] for q in pk)),
            "freed_bare_kept_ha": r1(sum(q["bare_kept_ha"] for q in pk)),
        }

    s_main, s_full = summary(basis, receipt), summary(full)
    bio_nan = [i for i in cells if math.isnan(bio[i])]
    densest = max((num(bio[i]) / area[i] for i in cells if not math.isnan(bio[i])))
    receipt_out = None
    if receipt:
        receipt_out = {
            **{k: receipt[k] for k in ("call_id", "tool", "area_ha", "green_share", "green_ha",
                                       "biomass_total_mgc", "biomass_max_mgc_per_ha", "biomass_p90_mgc_per_ha")},
            "biomass_field_read": "values.biomass.mean: for this sum layer the field holds the city total",
            "grid_green_ha_official_basis": r1(basis["green_today_ha"]),
            "grid_green_share_official_basis": round(basis["green_today_ha"] / (official_km2 * 100), 4),
            "grid_minus_receipt_green_ha": r1(basis["green_today_ha"] - receipt["green_ha"]),
            "grid_biomass_sum_mgc": round(basis["biomass_today_mgc"], 2),
            "grid_densest_cell_mgc_per_ha": round(densest, 3),
            "unit_reading": ("The grid band sums to the read_sites total, and the densest cell holds "
                             "grid value / cell area close to the read_sites maximum in Mg C per ha, "
                             "so grid values are Mg C per cell (density x cell area)."),
        }
    out = {
        "name": "valencia_green_balance",
        "plan_version": plan_version,
        "plan_version_in_geojson": sorted(map(str, file_versions)),
        "script": SCRIPT,
        "call_ids": {"grid_people_hazards": C_A, "grid_land_cover": C_B,
                     "protected_areas": C_PA, "boundary_find_place": C_PLACE,
                     "city_read_sites": receipt["call_id"] if receipt else None},
        "units": {"biomass": units_b.get("biomass"), "greenness": units_b.get("greenness"),
                  "land_cover": units_b.get("land_cover:tree cover")},
        "green_classes": list(GREEN),
        "balance": {
            "basis": ("official city area: today from read_sites on the city boundary when the call log has it; "
                      f"the change from the 100 m grid with edge cells weighted by {round(edge_factor, 4)}"),
            "edge_factor": round(edge_factor, 4),
            **s_main,
        },
        "balance_full_cells": {
            "basis": "100 m grid, every cell with its full area (edge cells reach past the boundary)",
            **s_full,
        },
        "toolkit_receipt_city": receipt_out,
        "per_hazard_key": per_key_out,
        "biomass_analogs": analog,
        "receiving_cells": receiving,
        "hazard_proof_checks": {
            "freed_residents_plan": round(sum(v["residents"] for v in freed_props.values())),
            "freed_built_m2_plan": round(sum(v["built_m2"] for v in freed_props.values())),
            "freed_residents_before": round(sum(v["residents_before"] for v in freed_props.values())),
            "freed_built_m2_before": round(sum(v["built_m2_before"] for v in freed_props.values())),
            "built_m2_in_zone_cells_not_freed_100m": round(zone_built_uncovered),
            "residents_in_zone_cells_not_freed_or_housing_100m": round(zone_pop_uncovered),
            "freed_cells_covered_twice": over_cover,
            "freed_district_overlap_ha": r1(overlap_ha),
            "plan_cells_outside_city_grid": outside_cells,
            "hazard_keys_without_explicit_use": sorted(k for k in keys_seen if k not in uses),
        },
        "greenness_cross_check": {
            "pearson_r_green_share_vs_ndvi": round(r_green_ndvi, 3),
            "cells": len(pairs),
            "ndvi_median_cells_green_ge_0_6": round(statistics.median(nd_green), 3),
            "ndvi_median_cells_builtup_ge_0_8": round(statistics.median(nd_built), 3),
        },
        "data_notes": {
            "cells_inside_city": len(cells),
            "edge_cells": len(edge),
            "cells_area_full_ha": r1(full_ha),
            "edge_cells_area_full_ha": r1(edge_ha),
            "official_area_ha": r1(official_km2 * 100),
            "green_in_edge_cells_full_area_ha": r1(sum(green[i] * area[i] for i in edge)),
            "freed_area_full_cells_ha": s_full["freed_area_ha"],
            "cells_without_biomass_value": len(bio_nan),
            "their_mean_water_share": round(statistics.mean(share("water", i) for i in bio_nan), 3),
            "cells_without_ndvi_value": sum(1 for i in cells if math.isnan(ndvi[i])),
            "biomass_layer": "Spawn and Gibbs 2020, above-ground living biomass carbon, 2010, native 300 m (data/layers.json); band unit in the GeoTIFF: Mg C per cell, aggregation sum",
            "greenness_layer": "MODIS MOD13Q1 NDVI, 2024 annual median, native 250 m (data/layers.json)",
            "land_cover_layer": "ESA WorldCover 2021, native 10 m, class share per cell",
        },
    }
    (PLAN / "green_balance.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    numbers = register(out)
    (ROOT / "data/numbers.d").mkdir(parents=True, exist_ok=True)
    (ROOT / "data/numbers.d/green.json").write_text(json.dumps(numbers, indent=1, ensure_ascii=False) + "\n")
    print(json.dumps({"plan_version": plan_version, **s_main}, indent=1))
    print(f"wrote plan/green_balance.json and data/numbers.d/green.json ({len(numbers)} numbers)")
    return 0


def read_units(path):
    """Band units from the GDAL metadata of a GeoTIFF (tag 42112)."""
    import re
    from ..grid import read_tags
    _, t = read_tags(Path(path).read_bytes())
    md = t.get(42112, "")
    units = dict(re.findall(r'<Item name="unit" sample="(\d+)">([^<]*)</Item>', md))
    return [units.get(str(k)) for k in range(t[277][0])]


def check_data_version():
    """Every input call must carry DATA_VERSION, or the cited numbers are stale."""
    seen = {}
    for line in CALLLOG.read_text().splitlines():
        d = json.loads(line)
        if d.get("call_id") in (C_A, C_B, C_PA, C_PLACE):
            seen[d["call_id"]] = d.get("data_version")
    bad = {k: v for k, v in seen.items() if v != DATA_VERSION}
    missing = {C_A, C_B, C_PA, C_PLACE} - set(seen)
    if bad or missing:
        raise SystemExit(f"data version check failed: other versions {bad}, not in call log {sorted(missing)}")


def official_area_km2():
    for line in CALLLOG.read_text().splitlines():
        d = json.loads(line)
        if d.get("call_id") == C_PLACE:
            for c in d["response"]["payload"]["candidates"]:
                if c["ref"] == CITY_REF:
                    return c["area_km2"]
    raise SystemExit("find_place 6d3ee25abd3381f0 not in the call log")


def city_receipt():
    """Latest read_sites call on the whole city boundary with land_cover and biomass, if logged."""
    best = None
    for line in CALLLOG.read_text().splitlines():
        d = json.loads(line)
        a = d.get("args") or {}
        if d.get("tool") != "read_sites" or d.get("data_version") != DATA_VERSION:
            continue
        if a.get("sites_ref") != CITY_REF or not {"land_cover", "biomass"} <= set(a.get("layers") or []):
            continue
        r = d.get("response") or {}
        sites = (r.get("payload") or {}).get("sites") or []
        if not r.get("ok") or len(sites) != 1:
            continue
        if best is None or d.get("ts_utc", "") > best[0]:
            best = (d.get("ts_utc", ""), d, sites[0])
    if not best:
        return None
    _, d, site = best
    vals = site["values"]
    shares = vals["land_cover"]["shares"]
    area_ha = site["area_m2"] / 1e4
    gs = sum(shares.get(c, 0.0) for c in GREEN)
    bm = vals["biomass"]
    return {"call_id": d["call_id"], "tool": "read_sites", "area_ha": round(area_ha, 2),
            "green_share": round(gs, 6), "green_ha": round(gs * area_ha, 1),
            "biomass_total_mgc": round(bm["mean"], 2), "biomass_max_mgc_per_ha": round(bm["max"], 3),
            "biomass_p90_mgc_per_ha": round(bm["p90"], 3)}


def pearson(pairs):
    n = len(pairs)
    mx = sum(a for a, _ in pairs) / n
    my = sum(b for _, b in pairs) / n
    sxy = sum((a - mx) * (b - my) for a, b in pairs)
    sxx = sum((a - mx) ** 2 for a, _ in pairs)
    syy = sum((b - my) ** 2 for _, b in pairs)
    return sxy / math.sqrt(sxx * syy)


def register(o):
    """data/numbers.d/green.json: one entry per number, in the fields the twin reads."""
    b, f, pv = o["balance"], o["balance_full_cells"], o["plan_version"]
    rc, hp, gx, dn = o["receiving_cells"], o["hazard_proof_checks"], o["greenness_cross_check"], o["data_notes"]
    rcp = o["toolkit_receipt_city"]
    LC, PH, PA, BD = C_B, C_A, C_PA, C_PLACE
    RS = b["today_call_id"]
    plan_files = ["plan/plan_meta.json", "plan/freed_land.geojson", "plan/districts.geojson",
                  "plan/freed_land_uses.json"]
    files = {LC: str(GRID_B.relative_to(ROOT)), PH: str(GRID_A.relative_to(ROOT)),
             PA: str(PROTECTED.relative_to(ROOT)), BD: "data/calllog.jsonl"}
    if RS:
        files[RS] = "data/calllog.jsonl"
    plan_note = f"Plan {pv} (plan/plan_meta.json)."
    area_f = "cell area = (pixel_deg x 111320 x cos(lat)) x (pixel_deg x 110574) m2, as in build_plan.py"
    green_f = "green share = sum of the WorldCover shares tree cover, shrubland, grassland, cropland, wetland, mangroves, moss and lichen"
    edge_f = (f"edge cells weighted by {b['edge_factor']} = (official area - interior cell area) / edge cell area, "
              "official area from find_place 6d3ee25abd3381f0")
    part_f = f"freed cell part area = cover fraction x cell area x edge weight; {area_f}; {edge_f}"

    def fmt(v):
        return f"{v:,}"

    def sgn(v):
        return f"+{v:,}" if v > 0 else f"{v:,}"

    if RS:
        today_g = ([RS], f"read_sites {RS} on the city boundary: (sum of the land_cover shares of the green classes) x area_m2 / 10,000; {green_f}",
                   f"Grid cross-check on the official area: {fmt(rcp['grid_green_ha_official_basis'])} ha ({sgn(rcp['grid_minus_receipt_green_ha'])} ha against read_sites).",
                   f"from read_sites {RS} on the city boundary")
        today_b = ([RS, LC], f"read_sites {RS} on the city boundary: values.biomass.mean, which for this sum layer is the city total",
                   f"Equals the sum of the biomass band of grid 28b471bd4bc88dc6 ({fmt(rcp['grid_biomass_sum_mgc'])}). read_sites gives a maximum of {rcp['biomass_max_mgc_per_ha']} Mg C per ha; the densest grid cell holds {rcp['grid_densest_cell_mgc_per_ha']} Mg C per ha of cell area, so the band is Mg C per cell. {dn['cells_without_biomass_value']} grid cells have no value (mean water share {dn['their_mean_water_share']}).",
                   f"from read_sites {RS} on the city boundary")
        area_src = ([RS], f"read_sites {RS}: area_m2 / 10,000", f"read_sites {RS}")
    else:
        today_g = ([LC, PH, BD], f"sum over cells inside the city of green share x cell area x edge weight; {green_f}; {area_f}; {edge_f}",
                   "No read_sites receipt for the whole city in the call log yet.", "from the 100 m grid 28b471bd4bc88dc6")
        today_b = ([LC], "sum of the biomass band over cells inside the city; band unit Mg C per cell; cells without a value count 0",
                   f"{dn['cells_without_biomass_value']} cells have no biomass value.", "from the 2010 biomass layer in grid 28b471bd4bc88dc6")
        area_src = ([BD], "find_place 6d3ee25abd3381f0: area_km2 x 100", "find_place 6d3ee25abd3381f0")
    delta_ids = [LC, PH, BD] + ([RS] if RS else [])

    rows = [  # (id, value, unit, text, call_ids, formula, note, path in plan/green_balance.json)
        ("city_area.ha", b["city_area_ha"], "ha",
         f"Valencia covers {fmt(b['city_area_ha'])} ha inside the boundary {CITY_REF} ({area_src[2]}).",
         area_src[0], area_src[1], "Base of the green shares.", "balance.city_area_ha"),
        ("city_green_area.today_ha", b["green_today_ha"], "ha",
         f"Valencia has {fmt(b['green_today_ha'])} ha of green land today, {today_g[3]} (WorldCover 2021 classes).",
         today_g[0], today_g[1], today_g[2], "balance.green_today_ha"),
        ("city_green_area.delta_ha", b["green_delta_ha"], "ha",
         f"Housing plan {pv} changes Valencia's green land by {sgn(b['green_delta_ha'])} ha against today, because built-up land on the freed areas turns green.",
         [LC, PH, BD], f"sum over freed cell parts of part area x share of the classes in converts_to_green; {part_f}",
         plan_note + " Uses from plan/freed_land_uses.json; district cells unchanged, since build_plan.py keeps today's built footprint.",
         "balance.green_delta_ha"),
        ("city_green_area.plan_ha", b["green_plan_ha"], "ha",
         f"In housing plan {pv}, Valencia has {fmt(b['green_plan_ha'])} ha of green land.",
         delta_ids, "valencia.green.city_green_area.today_ha + valencia.green.city_green_area.delta_ha",
         plan_note, "balance.green_plan_ha"),
        ("city_green_area.delta_pct", b["green_delta_pct"], "%",
         f"Housing plan {pv} changes Valencia's green land by {sgn(b['green_delta_pct'])} % against today.",
         delta_ids, "100 x delta_ha / today_ha", plan_note, "balance.green_delta_pct"),
        ("city_green_area.today_share_pct", b["green_today_share_pct"], "%",
         f"Green land covers {fmt(b['green_today_share_pct'])} % of Valencia today.",
         today_g[0], "100 x today_ha / valencia.green.city_area.ha", today_g[2], "balance.green_today_share_pct"),
        ("city_green_area.plan_share_pct", b["green_plan_share_pct"], "%",
         f"Green land covers {fmt(b['green_plan_share_pct'])} % of Valencia in housing plan {pv}.",
         delta_ids, "100 x plan_ha / valencia.green.city_area.ha", plan_note, "balance.green_plan_share_pct"),
        ("city_green_area.delta_worst_case_ha", b["green_delta_worst_case_ha"], "ha",
         f"If every district cell that takes or could take new residents lost all of its green, housing plan {pv} would change Valencia's green land by {sgn(b['green_delta_worst_case_ha'])} ha.",
         [LC, PH, BD], "delta_ha - green in district cells that have no residents today or meet the v0 receiving rule (cover fraction x green share x cell area)",
         plan_note + " A bound, not the plan: the plan keeps the built footprint.", "balance.green_delta_worst_case_ha"),
        ("freed_land.newly_green_ha", b["freed_newly_green_ha"], "ha",
         f"{fmt(b['freed_newly_green_ha'])} ha of the freed land turn green in housing plan {pv}: today's built-up land, and bare land away from the coast.",
         [LC, PH, BD], f"sum over freed cell parts of part area x share of the converts_to_green classes; {part_f}",
         plan_note, "balance.freed_newly_green_ha"),
        ("freed_land.builtup_today_ha", b["freed_builtup_today_ha"], "ha",
         f"{fmt(b['freed_builtup_today_ha'])} ha of the freed land are built-up today (WorldCover 2021).",
         [LC, PH, BD], f"sum over freed cell parts of part area x WorldCover built-up share; {part_f}",
         plan_note, "balance.freed_builtup_today_ha"),
        ("freed_land.green_today_ha", b["freed_green_today_ha"], "ha",
         f"{fmt(b['freed_green_today_ha'])} ha of the freed land are green already today (WorldCover 2021).",
         [LC, PH, BD], f"sum over freed cell parts of part area x green share; {part_f}", plan_note,
         "balance.freed_green_today_ha"),
        ("freed_land.water_kept_ha", b["freed_water_kept_ha"], "ha",
         f"{fmt(b['freed_water_kept_ha'])} ha of the freed land are water today (WorldCover 2021) and stay water.",
         [LC, PH, BD], f"sum over freed cell parts of part area x WorldCover water share; {part_f}",
         plan_note, "balance.freed_water_kept_ha"),
        ("freed_land.bare_kept_ha", b["freed_bare_kept_ha"], "ha",
         f"{fmt(b['freed_bare_kept_ha'])} ha of bare land on coastal freed areas stay beach and open dune.",
         [LC, PH, BD], f"sum over freed cell parts whose hazard key contains flood_coast of part area x WorldCover bare share; {part_f}",
         plan_note, "balance.freed_bare_kept_ha"),
        ("freed_land.area_ha", b["freed_area_ha"], "ha",
         f"The freed land of housing plan {pv} covers {fmt(b['freed_area_ha'])} ha inside Valencia.",
         [PH, BD], f"sum over freed cell parts of part area; {part_f}",
         plan_note + f" With edge cells at full area it is {fmt(dn['freed_area_full_cells_ha'])} ha, the figure in plan/plan_meta.json.",
         "balance.freed_area_ha"),
        ("city_biomass.today_mgc", b["biomass_today_mgc"], "Mg C",
         f"Valencia's above-ground living biomass holds {fmt(b['biomass_today_mgc'])} Mg of carbon today, {today_b[3]} (2010 layer).",
         today_b[0], today_b[1], today_b[2], "balance.biomass_today_mgc"),
        ("city_biomass.delta_mgc", b["biomass_delta_mgc"], "Mg C",
         f"Housing plan {pv} changes Valencia's above-ground biomass carbon by {sgn(b['biomass_delta_mgc'])} Mg against today, with new green valued at the measured median of today's cells of the same use.",
         [LC, PH, PA, BD], "sum over freed cell parts of [max(today's biomass of the part, green area of the part in the plan x analog median Mg C per ha of green) - today's biomass of the part]; on cells without a biomass value only newly green area x analog median; biomass is not edge-weighted, since the sum band already holds only the part inside the city",
         plan_note + " Analog medians: valencia.green.analog_*.", "balance.biomass_delta_mgc"),
        ("city_biomass.plan_mgc", b["biomass_plan_mgc"], "Mg C",
         f"In housing plan {pv}, Valencia's above-ground biomass holds {fmt(b['biomass_plan_mgc'])} Mg of carbon.",
         sorted(set(today_b[0] + [LC, PH, PA, BD])), "valencia.green.city_biomass.today_mgc + valencia.green.city_biomass.delta_mgc",
         plan_note, "balance.biomass_plan_mgc"),
        ("city_biomass.delta_pct", b["biomass_delta_pct"], "%",
         f"Housing plan {pv} changes Valencia's above-ground biomass carbon by {sgn(b['biomass_delta_pct'])} % against today.",
         sorted(set(today_b[0] + [LC, PH, PA, BD])), "100 x delta_mgc / today_mgc", plan_note, "balance.biomass_delta_pct"),
        ("city_biomass.plan_worst_case_mgc", b["biomass_plan_worst_case_mgc"], "Mg C",
         f"If every district cell that takes or could take new residents lost all of its biomass, Valencia would hold {fmt(b['biomass_plan_worst_case_mgc'])} Mg of above-ground biomass carbon in housing plan {pv}.",
         sorted(set(today_b[0] + [LC, PH, PA, BD])), "plan_mgc - biomass of district cells that have no residents today or meet the v0 receiving rule",
         plan_note + " A bound, not the plan.", "balance.biomass_plan_worst_case_mgc"),
        ("city_ndvi.today_mean", b["ndvi_today_mean"], "NDVI",
         f"Valencia's area-weighted mean greenness (MODIS NDVI, 2024 median) is {b['ndvi_today_mean']} today.",
         [LC, BD], f"sum(NDVI x cell area x edge weight) / sum(cell area x edge weight) over cells with an NDVI value; {edge_f}",
         "Cross-check of the green area; MODIS 250 m.", "balance.ndvi_today_mean"),
        ("city_ndvi.plan_mean", b["ndvi_plan_mean"], "NDVI",
         f"Valencia's area-weighted mean greenness would be {b['ndvi_plan_mean']} in housing plan {pv}, with each freed area at least at the median NDVI of today's cells of the same use.",
         [LC, PH, PA, BD], "as today, with each freed part at max(today's NDVI, analog median NDVI)", plan_note,
         "balance.ndvi_plan_mean"),
        ("ndvi_green_share.pearson_r", gx["pearson_r_green_share_vs_ndvi"], "r",
         f"Across {fmt(gx['cells'])} cells of Valencia, the WorldCover green share and the MODIS NDVI correlate with r = {gx['pearson_r_green_share_vs_ndvi']}.",
         [LC], "Pearson r over cells with an NDVI value", "Cross-check that the land-cover classes mark green land.",
         "greenness_cross_check.pearson_r_green_share_vs_ndvi"),
        ("city_green_area.delta_full_cells_ha", f["green_delta_ha"], "ha",
         f"With every grid cell at its full area, housing plan {pv} would change Valencia's green land by {sgn(f['green_delta_ha'])} ha.",
         [LC, PH], f"as delta_ha with edge weight 1; {area_f}", "Sensitivity: edge cells reach past the boundary, so this overstates.",
         "balance_full_cells.green_delta_ha"),
        ("city_biomass.delta_full_cells_mgc", f["biomass_delta_mgc"], "Mg C",
         f"With every grid cell at its full area, housing plan {pv} would change Valencia's above-ground biomass carbon by {sgn(f['biomass_delta_mgc'])} Mg.",
         [LC, PH, PA], "as city_biomass.delta_mgc with edge weight 1", "Sensitivity.", "balance_full_cells.biomass_delta_mgc"),
        ("receiving_cells.green_share_mean", rc["candidate_green_share_mean"], "share",
         f"The {fmt(rc['candidate_cells'])} district cells that take or could take new residents have a mean green share of {rc['candidate_green_share_mean']} today.",
         [LC, PH], "mean green share over district cells with no residents today or meeting the v0 receiving rule",
         plan_note + " Receiving cells are built-up but not free of green.", "receiving_cells.candidate_green_share_mean"),
        ("receiving_cells.green_share_max", rc["candidate_green_share_max"], "share",
         f"The highest green share among those district cells is {rc['candidate_green_share_max']}, under the limit of 0.5 in the receiving rule of build_plan.py.",
         [LC, PH], "max green share over the same cells, rounded down to 3 decimals", plan_note,
         "receiving_cells.candidate_green_share_max"),
        ("receiving_cells.breaking_rule_count", rc["of_these_breaking_rule"], "cells",
         f"{fmt(rc['of_these_breaking_rule'])} of the {fmt(rc['district_cells_without_residents_today'])} district cells without residents today break the receiving rule of build_plan.py.",
         [LC, PH], rc["rule_checked"], plan_note, "receiving_cells.of_these_breaking_rule"),
        ("freed_land.residents_plan", hp["freed_residents_plan"], "residents",
         f"Housing plan {pv} houses {fmt(hp['freed_residents_plan'])} residents on the freed land.",
         [PH], "sum of the property residents over plan/freed_land.geojson", plan_note,
         "hazard_proof_checks.freed_residents_plan"),
        ("freed_land.built_m2_plan", hp["freed_built_m2_plan"], "m2",
         f"Housing plan {pv} keeps {fmt(hp['freed_built_m2_plan'])} m2 of built surface on the freed land.",
         [PH], "sum of the property built_m2 over plan/freed_land.geojson", plan_note,
         "hazard_proof_checks.freed_built_m2_plan"),
        ("zone_cells.built_m2_not_freed", hp["built_m2_in_zone_cells_not_freed_100m"], "m2",
         f"{fmt(hp['built_m2_in_zone_cells_not_freed_100m'])} m2 of GHSL built surface lie in counted-zone cells of the 100 m grid that housing plan {pv} does not free.",
         [PH], "sum over cells with any counted zone of built surface x (1 - freed cover fraction)", plan_note,
         "hazard_proof_checks.built_m2_in_zone_cells_not_freed_100m"),
    ]
    labels = {"floodable_city_park": "floodable city park", "albufera_dune_wetland": "Albufera dune and marsh",
              "albufera_rice": "Albufera rice paddy", "horta_fields": "huerta field",
              "city_park": "city park", "tree_stand": "tree stand"}
    for aid, a in o["biomass_analogs"].items():
        v = a["biomass_mgc_per_green_ha_median"]
        if v is None:
            continue
        rows.append((f"analog_{aid}.mgc_per_green_ha", v, "Mg C per ha of green",
                     f"Today's {labels.get(aid, aid)} cells in Valencia hold a median of {v} Mg of carbon per hectare of green ({fmt(a['cells_with_biomass'])} cells with a biomass value).",
                     [LC, PH] + ([PA] if aid in ("floodable_city_park", "albufera_dune_wetland", "albufera_rice", "horta_fields") else []),
                     "median over analog cells with a biomass value of biomass / (green share x cell area)",
                     f"Rule: {a['rule']}", f"biomass_analogs.{aid}.biomass_mgc_per_green_ha_median"))
    out = []
    for sid, v, u, text, cids, formula, note, path in rows:
        out.append({
            "id": f"valencia.green.{sid}",
            "value": v,
            "unit": u,
            "text": text,
            "source": {"kind": "script", "script": SCRIPT, "command": "uv run python -m twin_api.plan.green_balance (from backend/)",
                       "inputs": sorted({files[c] for c in cids}) + plan_files, "call_ids": cids, "step": formula,
                       "output": "plan/green_balance.json", "path": path},
            "data_version": DATA_VERSION,
            "call_ids": cids,
            "formula": formula,
            "note": note,
        })
    return out


if __name__ == "__main__":
    raise SystemExit(main())
