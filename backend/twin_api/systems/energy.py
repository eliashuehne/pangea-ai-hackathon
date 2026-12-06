"""Energy system for the Valencia plan: demand, supply sites, grid.

Demand: cooling electricity by the degree-day method (TABULA): heat removed
= 24 h x cooling degree days x H, H = specific heat transfer coefficient
(transmission and ventilation) x cooled floor area. The floor area is that
of every building, from GHSL built surface x storeys, with the storey height
measured in the data; after the plan, the stock on freed land is gone and the
residents who move get today's floor area per resident at the 2007 standard.
The cooling peak is H at the record temperature over the 18 C base, divided
by the full-load EER; a 4 h battery carries it after sunset. Other
electricity is the city's use per resident in 2020, which already contains
today's cooling (stated in the register texts). Supply: rooftop solar on
every building outside freed land, ground solar and wind turbines on the best
cells outside every counted zone and not on green. Grid: substations in a
counted zone and a replacement site for each; power lines with their length
in a counted zone. Districts: for each plan district the same demand
against the rooftop solar of its cells, and the load after sunset on the
record day (Red Electrica's curve of 10 August 2023 scaled to the district's
design peak) as the storage it needs to run the night on its own roofs.
Sites carry the numbers that place them; receipts
(read_sites call_ids in data/calllog.jsonl) are attached when they match the
geometry.

Inputs: systems/config.json (assumptions, sources, toolkit call_ids), the
grids and feature exports in data/raw, plan/districts.geojson and
plan/freed_land.geojson, data/calllog.jsonl.

Outputs: systems/energy.geojson, systems/energy_meta.json,
data/numbers.d/energy.json, requests/energy.md (read_sites calls still
needed for the wind checks); with --requests PATH also the read_sites calls
still needed for every site without a receipt (at most 50 sites each).

Usage: uv run python -m twin_api.systems.energy (from backend/) [--plan DIR] [--requests PATH]
Standard library only.
"""
from __future__ import annotations

import calendar
import datetime
import json
import math
import sys
from pathlib import Path

from ..grid import read_grid
from .common import (  # noqa: E402
    ROOT, Grid, call_response, cells_to_multipolygon, distance_m, geom_centroid, geom_key,
    get_path, inside_fractions, load_config, percentile, plan_cells, polygon_area_m2,
    read_sites_receipts, write_json,
)

OUT_GEOJSON = ROOT / "systems" / "energy.geojson"
OUT_META = ROOT / "systems" / "energy_meta.json"
OUT_NUMBERS = ROOT / "data" / "numbers.d" / "energy.json"
OUT_REQUESTS = ROOT / "requests" / "energy.md"
SCRIPT = "backend/twin_api/systems/energy.py"
COUNTED = ["flood_river", "flood_coast", "liquefaction", "landslide", "wildfire"]
ZONE_LAYERS = ["flood_river", "flood_coast", "liquefaction", "landslide", "wildfire"]
SUB = 4               # samples per cell side when a plan polygon is laid on the grid
LINE_STEP_M = 10.0    # sampling step along power lines


# ---------------------------------------------------------------- demand

def polygon_rings(geom: dict) -> list:
    if geom["type"] == "Polygon":
        return list(geom["coordinates"])
    if geom["type"] == "MultiPolygon":
        return [ring for poly in geom["coordinates"] for ring in poly]
    return []


def rasterize(geom: dict, grid: Grid, sub: int = SUB) -> dict:
    """Share of each grid cell inside a (Multi)Polygon: sub x sub sample points
    per cell, even-odd rule over all rings (holes included)."""
    edges = []
    for ring in polygon_rings(geom):
        pts = [((lon - grid.west) / grid.px, (grid.north - lat) / grid.px) for lon, lat in ring]
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            if y1 != y2:
                edges.append((x1, y1, x2, y2))
    if not edges:
        return {}
    ymin = max(0.0, min(min(e[1], e[3]) for e in edges))
    ymax = min(float(grid.h), max(max(e[1], e[3]) for e in edges))
    counts: dict = {}
    for row_s in range(int(math.floor(ymin * sub)), int(math.ceil(ymax * sub))):
        yy = (row_s + 0.5) / sub
        xs = sorted(x1 + (yy - y1) * (x2 - x1) / (y2 - y1)
                    for x1, y1, x2, y2 in edges if (y1 <= yy < y2) or (y2 <= yy < y1))
        row = int(yy)
        if not 0 <= row < grid.h:
            continue
        for a, b in zip(xs[0::2], xs[1::2]):
            c0 = max(0, int(math.ceil(a * sub - 0.5)))
            c1 = min(grid.w * sub - 1, int(math.floor(b * sub - 0.5)))
            for c in range(c0, c1 + 1):
                xx = (c + 0.5) / sub
                if a <= xx < b:
                    i = row * grid.w + int(xx)
                    counts[i] = counts.get(i, 0) + 1
    return {i: k / (sub * sub) for i, k in counts.items()}


def floor_area(cfg: dict, grid: Grid) -> dict:
    """Floor area of every building per cell today: GHSL built surface x max(1, height / storey height).

    The storey height is measured in the data: GHSL building height against the
    Overture num_floors of the buildings in cells where most of the footprint has it.
    """
    names, bands, meta = read_grid(str(ROOT / cfg["inputs"]["grid_height"]["path"]))
    for k in ("width", "height", "pixel_deg", "west", "north"):
        assert abs(meta[k] - grid.meta[k]) < 1e-12, "building height grid layout differs"
    height = bands[0]
    with open(ROOT / cfg["inputs"]["buildings"]["path"], encoding="utf-8") as fh:
        gj = json.load(fh)
    fp_all, fp_known, fp_floors = {}, {}, {}
    for f in gj["features"]:
        geom = f.get("geometry") or {}
        if geom.get("type") not in ("Polygon", "MultiPolygon"):
            continue
        i = grid.cell_of(*geom_centroid(geom))
        if i is None or not grid.valid[i]:
            continue
        area = polygon_area_m2(geom)
        fp_all[i] = fp_all.get(i, 0.0) + area
        floors = f["properties"].get("num_floors")
        if floors:
            fp_known[i] = fp_known.get(i, 0.0) + area
            fp_floors[i] = fp_floors.get(i, 0.0) + area * floors
    share = cfg["demand"]["floor_area"]["min_known_share"]

    def h(i):
        v = height[i]
        return 0.0 if v is None or math.isnan(v) else float(v)
    cal = [i for i in fp_all if fp_all[i] > 0 and fp_known.get(i, 0.0) >= share * fp_all[i]
           and h(i) > 0 and grid.v("built_surface", i) > 0]
    storey = (sum(grid.v("built_surface", i) * h(i) for i in cal)
              / sum(grid.v("built_surface", i) * fp_floors[i] / fp_known[i] for i in cal))
    ratios = sorted(h(i) / (fp_floors[i] / fp_known[i]) for i in cal)
    floor = [grid.v("built_surface", i) * max(1.0, h(i) / storey) if grid.valid[i] else 0.0
             for i in range(grid.n)]
    return {"floor": floor, "storey_m": storey, "storey_median_m": ratios[len(ratios) // 2],
            "calibration_cells": len(cal)}


def freed_fractions(cfg: dict, grid: Grid) -> dict:
    """Share of each cell under freed land (the plan removes the floor area there)."""
    with open(ROOT / cfg["inputs"]["plan_freed_land"], encoding="utf-8") as fh:
        freed_gj = json.load(fh)
    freed_frac: dict = {}
    for f in freed_gj["features"]:
        for i, s in rasterize(f["geometry"], grid).items():
            freed_frac[i] = min(1.0, freed_frac.get(i, 0.0) + s)
    return freed_frac


def demand_constants(cfg: dict, city: dict) -> dict:
    """Factors of the demand model that apply to every cell and district."""
    d = cfg["demand"]
    oe, pk, cp = d["other_electricity"], d["peak"], d["cooling_peak"]
    return {
        "cdd": get_path(city, d["cooling_degree_days"]["path"]),
        "seer": d["seer"]["value"],
        "h_kept": d["heat_transfer"]["kept_stock"]["value"],
        "h_new": d["heat_transfer"]["new_floor_area"]["value"],
        "other_kwh_per_res": oe["city_electricity_gwh"] * 1e6 / oe["city_population"],
        "peak_ratio": pk["peak_mw"] / (pk["demand_gwh"] * 1000 / pk["hours"]),
        "dt": cp["design_temperature_c"] - cp["base_temperature_c"],
        "eer": cp["eer"]["value"],
    }


def demand(cfg: dict, city: dict, grid: Grid, fa: dict, freed_frac: dict) -> dict:
    d = cfg["demand"]
    n_res = cfg["inputs"]["check_city"]["population"]
    k = demand_constants(cfg, city)
    cdd = k["cdd"]
    cdd_mean = get_path(city, "payload.sites[0].values.cooling_degree_days.mean")
    hot_days = get_path(city, d["cooling_peak"]["hot_days_path"])
    seer = k["seer"]
    h_kept = k["h_kept"]
    h_new = k["h_new"]

    floor = fa["floor"]
    floor_today = sum(floor)
    per_res = floor_today / n_res
    # after the plan: the share of each cell under freed land loses its floor area
    kept = sum(floor[i] * (1.0 - freed_frac.get(i, 0.0)) for i in range(grid.n) if grid.valid[i])
    # residents who move get today's floor area per resident in their new district
    with open(ROOT / cfg["inputs"]["plan_districts"], encoding="utf-8") as fh:
        districts = json.load(fh)
    moved = 0.0
    for f in districts["features"]:
        p = f["properties"]
        if p.get("residents_moved_in") is not None:
            moved += float(p["residents_moved_in"])
        elif p.get("residents_today") is not None:
            moved += max(0.0, p["residents"] - p["residents_today"])
        else:
            raise SystemExit(f"district {p.get('id')} has neither residents_moved_in nor residents_today")
    new = moved * per_res
    h_w_k = h_kept * kept + h_new * new
    cool_heat_kwh = h_w_k * cdd * 24 / 1000
    cool_el_kwh = cool_heat_kwh / seer
    # today's stock in the same climate, for comparison
    cool_el_today_kwh = h_kept * floor_today * cdd * 24 / 1000 / seer
    other_kwh_per_res = k["other_kwh_per_res"]
    other_kwh = n_res * other_kwh_per_res
    peak_ratio = k["peak_ratio"]
    other_peak_mw = other_kwh / 1000 / 8760 * peak_ratio
    dt = k["dt"]
    cool_peak_mw = h_w_k * dt / k["eer"] / 1e6
    total_kwh = cool_el_kwh + other_kwh
    st = d["storage"]
    storage_mwh = cool_peak_mw * st["hours"]
    return {
        "residents": n_res,
        "cooling_degree_days": round(cdd, 2),
        "cooling_degree_days_city_mean": round(cdd_mean, 2),
        "hot_days_max": round(hot_days, 2),
        "storey_height_m": round(fa["storey_m"], 2),
        "storey_height_median_m": round(fa["storey_median_m"], 2),
        "storey_calibration_cells": fa["calibration_cells"],
        "floor_area_today_km2": round(floor_today / 1e6, 2),
        "floor_area_per_resident_m2": round(per_res, 1),
        "residents_moved_in": round(moved),
        "floor_area_kept_km2": round(kept / 1e6, 2),
        "floor_area_new_km2": round(new / 1e6, 2),
        "floor_area_km2": round((kept + new) / 1e6, 2),
        "h_mw_per_k": round(h_w_k / 1e6, 2),
        "cooling_heat_gwh": round(cool_heat_kwh / 1e6, 1),
        "cooling_electricity_gwh": round(cool_el_kwh / 1e6, 1),
        "cooling_electricity_today_stock_gwh": round(cool_el_today_kwh / 1e6, 1),
        "cooling_kwh_per_resident": round(cool_el_kwh / n_res, 1),
        "other_kwh_per_resident": round(other_kwh_per_res, 1),
        "other_electricity_gwh": round(other_kwh / 1e6, 1),
        "total_gwh": round(total_kwh / 1e6, 1),
        "peak_ratio": round(peak_ratio, 4),
        "peak_other_mw": round(other_peak_mw, 1),
        "peak_cooling_mw": round(cool_peak_mw, 1),
        "peak_total_mw": round(other_peak_mw + cool_peak_mw, 1),
        "design_delta_k": round(dt, 1),
        "storage_mw": round(cool_peak_mw, 1),
        "storage_mwh": round(storage_mwh),
        "storage_charge_mwh": round(storage_mwh / st["round_trip_efficiency"]),
    }


# ---------------------------------------------------------------- supply

def rejected_roof_cells(grid: Grid, receipts: dict) -> set:
    """Cells whose rooftop receipt point shows a counted zone or lies outside the city."""
    out = set()
    for sid, recs in receipts.items():
        if not str(sid).startswith("RS-"):
            continue
        for r in recs:
            if r["geometry"].get("type") == "Point" and not receipt_ok(r):
                i = grid.cell_of(*r["geometry"]["coordinates"][:2])
                if i is not None:
                    out.add(i)
    return out


def rooftop(cfg: dict, grid: Grid, freed: set, rejected: set = frozenset()) -> tuple:
    rt = cfg["supply"]["rooftop"]
    usable, kwp_m2 = rt["usable_share_of_footprint"], rt["kwp_per_m2"]
    days = cfg["supply"]["pvout"]["days_per_year"]
    block = rt["block_cells"]
    with open(ROOT / cfg["inputs"]["buildings"]["path"], encoding="utf-8") as fh:
        gj = json.load(fh)
    stats = {"buildings_total": 0, "footprint_m2_total": 0.0, "buildings_outside_grid": 0,
             "buildings_on_freed_land": 0, "footprint_m2_on_freed_land": 0.0,
             "buildings_in_zone_cells": 0, "footprint_m2_in_zone_cells": 0.0,
             "buildings_in_cells_rejected_by_receipt": 0, "footprint_m2_rejected_by_receipt": 0.0}
    blocks: dict = {}
    cell_mwh: dict = {}
    for f in gj["features"]:
        geom = f.get("geometry") or {}
        if geom.get("type") not in ("Polygon", "MultiPolygon"):
            continue
        area = polygon_area_m2(geom)
        x, y = geom_centroid(geom)
        i = grid.cell_of(x, y)
        stats["buildings_total"] += 1
        stats["footprint_m2_total"] += area
        if i is None or not grid.valid[i]:
            stats["buildings_outside_grid"] += 1
            continue
        if i in freed:
            stats["buildings_on_freed_land"] += 1
            stats["footprint_m2_on_freed_land"] += area
            continue
        if not grid.safe(i):
            stats["buildings_in_zone_cells"] += 1
            stats["footprint_m2_in_zone_cells"] += area
            continue
        if i in rejected:
            stats["buildings_in_cells_rejected_by_receipt"] += 1
            stats["footprint_m2_rejected_by_receipt"] += area
            continue
        pv = grid.v("solar_pvout", i)
        kwp = area * usable * kwp_m2
        r, c = grid.rc(i)
        b = blocks.setdefault((r // block, c // block), {"cells": set(), "buildings": 0, "footprint_m2": 0.0,
                                                         "kwp": 0.0, "mwh": 0.0, "pv_kwp": 0.0, "cell_kwp": {}})
        b["cells"].add(i)
        b["cell_kwp"][i] = b["cell_kwp"].get(i, 0.0) + kwp
        b["buildings"] += 1
        b["footprint_m2"] += area
        b["kwp"] += kwp
        b["mwh"] += kwp * pv * days / 1000
        b["pv_kwp"] += pv * kwp
        cell_mwh[i] = cell_mwh.get(i, 0.0) + kwp * pv * days / 1000
    feats = []
    for (br, bc), b in sorted(blocks.items()):
        pv_mean = b["pv_kwp"] / b["kwp"] if b["kwp"] else 0.0
        pvs = [grid.v("solar_pvout", i) for i in b["cells"]]
        fid = f"RS-{br:02d}-{bc:02d}"
        ranked = sorted(b["cell_kwp"], key=lambda i: -b["cell_kwp"][i])[:5]
        main = ranked[0]
        mx, my = grid.centre(main)
        cands = [{"type": "Point", "coordinates": [round(grid.centre(i)[0], 6), round(grid.centre(i)[1], 6)]} for i in ranked]
        feats.append({
            "type": "Feature",
            "id": fid,
            "geometry": cells_to_multipolygon(grid, b["cells"]),
            "properties": {
                "id": fid, "kind": "rooftop_pv",
                "buildings": b["buildings"], "cells": len(b["cells"]),
                "footprint_m2": round(b["footprint_m2"]),
                "usable_roof_m2": round(b["footprint_m2"] * usable),
                "kwp": round(b["kwp"], 1),
                "mwh_per_year": round(b["mwh"], 1),
                "pvout_kwh_per_kwp_day": round(pv_mean, 3),
                "pvout_min": round(min(pvs), 3), "pvout_max": round(max(pvs), 3),
                "zone_share_max": 0,
                "receipt_point": {"type": "Point", "coordinates": [round(mx, 6), round(my, 6)]},
                "receipt_candidates": cands,
                "text": (f"Rooftop solar on {b['buildings']} buildings ({round(b['footprint_m2'] * usable):,} m2 of usable roof), "
                         f"{b['kwp'] / 1000:.1f} MWp, {b['mwh'] / 1000:.1f} GWh a year at {pv_mean:.2f} kWh per kWp a day; "
                         "every building sits outside the counted hazard zones."),
            },
        })
    stats["footprint_m2_total"] = round(stats["footprint_m2_total"])
    stats["footprint_m2_on_freed_land"] = round(stats["footprint_m2_on_freed_land"])
    stats["footprint_m2_in_zone_cells"] = round(stats["footprint_m2_in_zone_cells"])
    stats["footprint_m2_rejected_by_receipt"] = round(stats["footprint_m2_rejected_by_receipt"])
    stats["cells_rejected_by_receipt"] = sorted(rejected)
    stats["buildings_with_pv"] = sum(b["buildings"] for b in blocks.values())
    stats["footprint_m2_with_pv"] = round(sum(b["footprint_m2"] for b in blocks.values()))
    stats["kwp"] = round(sum(b["kwp"] for b in blocks.values()), 1)
    stats["mwh_per_year"] = round(sum(b["mwh"] for b in blocks.values()), 1)
    stats["blocks"] = len(blocks)
    return feats, stats, cell_mwh


def components(grid: Grid, cells: set) -> list:
    seen, comps = set(), []
    for start in sorted(cells):
        if start in seen:
            continue
        stack, comp = [start], []
        seen.add(start)
        while stack:
            i = stack.pop()
            comp.append(i)
            r, c = grid.rc(i)
            for rr, cc in ((r - 1, c), (r + 1, c), (r, c - 1), (r, c + 1)):
                if 0 <= rr < grid.h and 0 <= cc < grid.w:
                    j = grid.idx(rr, cc)
                    if j in cells and j not in seen:
                        seen.add(j)
                        stack.append(j)
        comps.append(sorted(comp))
    return comps


def eligible_base(grid: Grid, frac: list, i: int, freed: set, housing: set, inside_only: bool) -> bool:
    if not grid.valid[i] or not grid.safe(i):
        return False
    if inside_only and frac[i] < 1.0:
        return False
    return i not in freed and i not in housing


def open_land(grid: Grid, i: int) -> tuple:
    """Bare and paved m2 of a cell: paved = built-up share x area - GHSL built surface (roofs)."""
    a = grid.cell_area(i)
    bare = grid.v("land_cover:bare", i) * a
    paved = max(0.0, grid.v("land_cover:built-up", i) * a - grid.v("built_surface", i))
    return bare, paved


def ground_solar_cells(cfg: dict, grid: Grid, frac: list, freed: set, housing: set,
                       inhabited: bool = False) -> tuple:
    """Cells where ground solar may stand: inside the city, outside every counted zone, freed
    land and plan housing, at least min_open_share bare land or paved yards, green share at most
    max_green_share, at most max_residents_per_cell residents, solar yield at or above the
    min_pvout_percentile of the city. Returns (cells, cells only below the yield threshold, threshold).
    ``inhabited=True`` drops the resident step: the impact engine (twin_api.impact) lets planner
    fields stand on bare land and paved yards of inhabited cells, where the residents stay. The
    plan's energy system calls it with the default."""
    rules = cfg["supply"]["ground"]["rules"]
    pv_all = [grid.v("solar_pvout", i) for i in range(grid.n) if grid.valid[i]]
    pv_min = percentile(pv_all, rules["min_pvout_percentile"])
    cands, below_pv = set(), 0
    for i in range(grid.n):
        if not eligible_base(grid, frac, i, freed, housing, rules["inside_city_only"]):
            continue
        bare, paved = open_land(grid, i)
        if (bare + paved) / grid.cell_area(i) < rules["min_open_share"]:
            continue
        if grid.green_share(i) > rules["max_green_share"]:
            continue
        if not inhabited and grid.v("population", i) > rules["max_residents_per_cell"]:
            continue
        if grid.v("solar_pvout", i) < pv_min:
            below_pv += 1
            continue
        cands.add(i)
    return cands, below_pv, pv_min


def ground_solar(cfg: dict, grid: Grid, frac: list, freed: set, housing: set, receipts: dict) -> tuple:
    g = cfg["supply"]["ground"]
    days = cfg["supply"]["pvout"]["days_per_year"]
    cands, below_pv, pv_min = ground_solar_cells(cfg, grid, frac, freed, housing)
    pv_all = [grid.v("solar_pvout", i) for i in range(grid.n) if grid.valid[i]]
    sites = []
    for comp in components(grid, cands):
        bare = sum(open_land(grid, i)[0] for i in comp)
        paved = sum(open_land(grid, i)[1] for i in comp)
        area_pv = bare + paved
        kwp = area_pv * g["kwp_per_m2_land"]
        pv_mean = sum(grid.v("solar_pvout", i) * sum(open_land(grid, i)) for i in comp) / area_pv
        mwh = kwp * pv_mean * days / 1000
        sites.append((mwh, comp, bare, paved, kwp, pv_mean))
    sites.sort(key=lambda s: -s[0])
    feats = []
    excluded = []
    receipt_ids = set()
    for k, (mwh, comp, bare, paved, kwp, pv_mean) in enumerate(sites, 1):
        fid = f"GS-{k:02d}"
        geometry = cells_to_multipolygon(grid, comp)
        receipt = latest_receipt(receipts, fid, geometry)
        if receipt:
            receipt_ids.add(receipt["call_id"])
            if not receipt_ok(receipt):
                excluded.append({"id": fid, "receipt": receipt["call_id"],
                                 "outside_boundary": receipt["site"]["outside_boundary"]})
                continue
        area = sum(grid.cell_area(i) for i in comp)
        green = sum(grid.green_share(i) * grid.cell_area(i) for i in comp) / area
        pv_rank = 100 * sum(1 for v in pv_all if v <= pv_mean) / len(pv_all)
        what = "bare land" if paved < bare else ("paved yards under solar canopies" if bare < 0.1 * paved else "bare land and paved yards")
        feats.append({
            "type": "Feature", "id": fid,
            "geometry": geometry,
            "properties": {
                "id": fid, "kind": "ground_pv", "cells": len(comp),
                "bare_m2": round(bare), "paved_m2": round(paved), "panel_area_m2": round(bare + paved),
                "kwp": round(kwp, 1), "mwh_per_year": round(mwh, 1),
                "pvout_kwh_per_kwp_day": round(pv_mean, 3),
                "pvout_city_percentile": round(pv_rank, 1),
                "ghi_kwh_per_m2_day": round(sum(grid.v("solar_ghi", i) for i in comp) / len(comp), 3),
                "green_share": round(green, 3),
                "residents_today": round(sum(grid.v("population", i) for i in comp), 1),
                "zone_share_max": 0,
                "text": (f"Ground solar on {round(bare + paved):,} m2 of {what}, {kwp / 1000:.2f} MWp, {mwh / 1000:.2f} GWh a year; "
                         f"solar yield {pv_mean:.3f} kWh per kWp a day (at or above {pv_rank:.0f} % of the city's cells); "
                         "outside every counted hazard zone, nobody lives there."),
            },
        })
    stats = {
        "pvout_threshold": round(pv_min, 3), "candidate_cells": len(cands), "cells_below_pvout_threshold": below_pv,
        "sites": len(feats),
        "excluded_sites": excluded,
        "receipt_ids": sorted(receipt_ids),
        "bare_m2": round(sum(f["properties"]["bare_m2"] for f in feats)),
        "paved_m2": round(sum(f["properties"]["paved_m2"] for f in feats)),
        "panel_area_m2": round(sum(f["properties"]["panel_area_m2"] for f in feats)),
        "kwp": round(sum(f["properties"]["kwp"] for f in feats), 1),
        "mwh_per_year": round(sum(f["properties"]["mwh_per_year"] for f in feats), 1),
    }
    return feats, stats


def weibull_k(ratio: float) -> float:
    def f(k):
        return math.gamma(1 + 3 / k) / math.gamma(1 + 1 / k) ** 3
    lo, hi = 1.0, 6.0
    if ratio >= f(lo):
        return lo
    if ratio <= f(hi):
        return hi
    for _ in range(80):
        mid = (lo + hi) / 2
        if f(mid) > ratio:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def power_kw(curve, v: float, cut_out: float) -> float:
    if v < curve[0][0] or v > cut_out:
        return 0.0
    for (v0, p0), (v1, p1) in zip(curve, curve[1:]):
        if v0 <= v <= v1:
            return p0 + (p1 - p0) * (v - v0) / (v1 - v0)
    return curve[-1][1]


def turbine_aep(cfg: dict, v_mean: float, p_density: float) -> dict:
    w = cfg["supply"]["wind"]
    rho = w["air_density_kg_m3"]
    ratio = (2 * p_density / rho) / v_mean ** 3
    k = weibull_k(ratio)
    c = v_mean / math.gamma(1 + 1 / k)
    curve = w["power_curve_ms_kw"]
    dv, e = 0.05, 0.0
    v = dv / 2
    while v < 30:
        pdf = (k / c) * (v / c) ** (k - 1) * math.exp(-((v / c) ** k))
        e += power_kw(curve, v, w["cut_out_ms"]) * pdf * dv
        v += dv
    aep_mwh = e * 8760 / 1000
    return {"weibull_k": round(k, 3), "weibull_c_ms": round(c, 3), "aep_mwh": round(aep_mwh, 1),
            "capacity_factor": round(aep_mwh / (w["rated_kw"] * 8.76), 4)}


def wind(cfg: dict, grid: Grid, frac: list, freed: set, housing: set) -> tuple:
    w = cfg["supply"]["wind"]
    rules = w["rules"]
    clear = rules["clearance_m"]
    cands = []
    for i in range(grid.n):
        if not eligible_base(grid, frac, i, freed, housing, rules["inside_city_only"]):
            continue
        if grid.green_share(i) > rules["max_green_share"]:
            continue
        if grid.v("population", i) > rules["max_residents_per_cell"]:
            continue
        lon, lat = grid.centre(i)
        r0, c0 = grid.rc(i)
        near, near_housing = 0.0, False
        rad = int(clear / 70) + 1
        for dr in range(-rad, rad + 1):
            for dc in range(-rad, rad + 1):
                r, c = r0 + dr, c0 + dc
                if not (0 <= r < grid.h and 0 <= c < grid.w):
                    continue
                j = grid.idx(r, c)
                if not grid.valid[j]:
                    continue
                x, y = grid.centre(j)
                if distance_m(lon, lat, x, y) > clear:
                    continue
                if j in housing:
                    near_housing = True
                if j not in freed:
                    near += grid.v("population", j)
        if near_housing or near > rules["max_residents_in_clearance"]:
            continue
        cands.append((grid.v("wind_power_100m", i), i, near))
    cands.sort(key=lambda t: -t[0])
    spacing = rules["min_spacing_rotors"] * w["rotor_m"]
    chosen = []
    for p, i, near in cands:
        lon, lat = grid.centre(i)
        if all(distance_m(lon, lat, *grid.centre(j)) >= spacing for _, j, _ in chosen):
            chosen.append((p, i, near))
        if len(chosen) >= rules["max_turbines"]:
            break
    pw_all = [grid.v("wind_power_100m", i) for i in range(grid.n) if grid.valid[i]]
    feats = []
    for k, (p, i, near) in enumerate(chosen, 1):
        v = grid.v("wind_speed_100m", i)
        a = turbine_aep(cfg, v, p)
        lon, lat = grid.centre(i)
        rank = 100 * sum(1 for x in pw_all if x <= p) / len(pw_all)
        fid = f"WT-{k:02d}"
        feats.append({
            "type": "Feature", "id": fid,
            "geometry": {"type": "Point", "coordinates": [round(lon, 6), round(lat, 6)]},
            "properties": {
                "id": fid, "kind": "wind_turbine", "turbine": w["turbine"], "rated_kw": w["rated_kw"],
                "wind_power_w_m2": round(p, 1), "wind_power_city_percentile": round(rank, 1),
                "wind_speed_ms": round(v, 3), **a,
                "mwh_per_year": a["aep_mwh"],
                "residents_within_clearance": round(near, 1), "clearance_m": clear,
                "green_share": round(grid.green_share(i), 3), "zone_share_max": 0,
                "text": (f"Wind turbine of {w['rated_kw'] / 1000:.2f} MW on a cell with {p:.0f} W/m2 wind power and {v:.2f} m/s at 100 m "
                         f"(above {rank:.0f} % of the city's cells); about {a['aep_mwh'] / 1000:.1f} GWh a year, capacity factor "
                         f"{100 * a['capacity_factor']:.0f} %; outside every counted hazard zone."),
            },
        })
    best_any = max(range(grid.n), key=lambda i: grid.v("wind_power_100m", i) if grid.valid[i] else -1)
    best_any_aep = turbine_aep(cfg, grid.v("wind_speed_100m", best_any), grid.v("wind_power_100m", best_any))
    checks = []
    if not feats:
        # Why no turbine: the windiest safe cell, and the windiest safe cell that is not green.
        safe_cells = [i for i in range(grid.n) if eligible_base(grid, frac, i, freed, housing, rules["inside_city_only"])]
        pick = []
        if safe_cells:
            pick.append(("windiest safe cell", max(safe_cells, key=lambda i: grid.v("wind_power_100m", i))))
            ng = [i for i in safe_cells if grid.green_share(i) <= rules["max_green_share"]
                  and grid.v("population", i) <= rules["max_residents_per_cell"]]
            if ng:
                pick.append(("windiest safe cell that is not green", max(ng, key=lambda i: grid.v("wind_power_100m", i))))
        for k, (label, i) in enumerate(pick, 1):
            p, v = grid.v("wind_power_100m", i), grid.v("wind_speed_100m", i)
            a = turbine_aep(cfg, v, p)
            lon, lat = grid.centre(i)
            d_home = min((distance_m(lon, lat, *grid.centre(j)) for j in housing), default=None)
            green = grid.green_share(i)
            reason = (f"{100 * green:.0f} % green land" if green > rules["max_green_share"]
                      else f"plan homes {d_home:.0f} m away, inside the {clear} m clearance")
            fid = f"WC-{k:02d}"
            checks.append({
                "type": "Feature", "id": fid,
                "geometry": {"type": "Point", "coordinates": [round(lon, 6), round(lat, 6)]},
                "properties": {
                    "id": fid, "kind": "wind_cell", "built": False, "label": label,
                    "wind_power_w_m2": round(p, 1), "wind_speed_ms": round(v, 3), **a,
                    "share_of_demand_pct": None, "green_share": round(green, 3),
                    "distance_to_plan_homes_m": round(d_home) if d_home is not None else None,
                    "reason_not_built": reason, "zone_share_max": 0,
                    "text": (f"Wind check, not built: the {label} has {p:.0f} W/m2 and {v:.2f} m/s at 100 m. One 3.4 MW turbine "
                             f"would make about {a['aep_mwh'] / 1000:.1f} GWh a year. Not used: {reason}."),
                },
            })
    stats = {
        "candidate_cells": len(cands), "turbines": len(feats),
        "mw": round(len(feats) * w["rated_kw"] / 1000, 2),
        "mwh_per_year": round(sum(f["properties"]["mwh_per_year"] for f in feats), 1),
        "best_cell_city": {"wind_power_w_m2": round(grid.v("wind_power_100m", best_any), 1),
                           "wind_speed_ms": round(grid.v("wind_speed_100m", best_any), 3), **best_any_aep,
                           "safe": grid.safe(best_any)},
        "checks": [{k: c["properties"][k] for k in ("id", "label", "wind_power_w_m2", "wind_speed_ms", "weibull_k",
                                                    "aep_mwh", "capacity_factor", "green_share",
                                                    "distance_to_plan_homes_m", "reason_not_built")} for c in checks],
    }
    return feats + checks, stats


# ---------------------------------------------------------------- grid

def substations(cfg: dict, grid: Grid, frac: list, freed: set, housing: set, receipts: dict) -> tuple:
    with open(ROOT / cfg["inputs"]["substations"]["path"], encoding="utf-8") as fh:
        gj = json.load(fh)
    rules = cfg["grid"]["replacement_rules"]
    feats, repl = [], []
    for k, f in enumerate(gj["features"], 1):
        lon, lat = f["geometry"]["coordinates"][:2]
        sid = f"SS-{k:02d}"
        i = grid.cell_of(lon, lat)
        grid_zones = {z: round(grid.v(z, i), 3) for z in grid.zones} if i is not None else {}
        rec = latest_receipt(receipts, sid, f["geometry"])
        if rec:
            exp = rec["site"].get("exposure") or {}
            hazards = [h for h in COUNTED if (exp.get(h) or {}).get("zone_share", 0) > 0]
            source = "read_sites"
        else:
            hazards = [z.split(":")[0] for z, v in grid_zones.items() if v > 0]
            source = "grid cell (no receipt yet)"
        props = {
            "id": sid, "kind": "substation_today", "name": f["properties"].get("name"),
            "voltage": f["properties"].get("voltage"), "in_zone": bool(hazards), "hazards": hazards,
            "zone_source": source, "grid_cell_zone_shares": grid_zones,
            "receipt": rec["call_id"] if rec else None,
        }
        props["text"] = (f"Existing substation {sid} ({props['voltage'] or 'voltage unknown'} V): "
                         + (f"inside the {', '.join(hazards)} zone, replaced on safe ground." if hazards else "outside every counted hazard zone, kept."))
        d_home = min((distance_m(lon, lat, *grid.centre(j)) for j in housing), default=None)
        props["nearest_plan_homes_m"] = round(d_home) if d_home is not None else None
        retire = bool(hazards) and d_home is not None and d_home > rules["retire_if_no_homes_within_m"]
        props["action"] = "keep" if not hazards else ("retire" if retire else "relocate")
        if retire:
            props["text"] = (f"Existing substation {sid} ({props['voltage'] or 'voltage unknown'} V): inside the {', '.join(hazards)} zone. "
                             f"The plan moves everyone within {rules['retire_if_no_homes_within_m']:,} m away (nearest plan homes {d_home:,.0f} m), "
                             "so it is retired with the freed land.")
        feats.append({"type": "Feature", "id": sid, "geometry": {"type": "Point", "coordinates": [lon, lat]}, "properties": props})
        if not hazards or retire:
            continue
        best = None
        for j in range(grid.n):
            if not eligible_base(grid, frac, j, freed, housing if rules["not_on_plan_housing"] else set(), rules["inside_city_only"]):
                continue
            if grid.green_share(j) > rules["max_green_share"]:
                continue
            x, y = grid.centre(j)
            dist = distance_m(lon, lat, x, y)
            if best is None or dist < best[0]:
                best = (dist, j)
        if best is None:
            continue
        dist, j = best
        x, y = grid.centre(j)
        rid = f"SR-{k:02d}"
        repl.append({
            "type": "Feature", "id": rid,
            "geometry": {"type": "Point", "coordinates": [round(x, 6), round(y, 6)]},
            "properties": {
                "id": rid, "kind": "substation_new", "replaces": sid, "voltage": props["voltage"],
                "distance_m": round(dist), "green_share": round(grid.green_share(j), 3),
                "built_up_share": round(grid.v("land_cover:built-up", j), 3),
                "bare_share": round(grid.v("land_cover:bare", j), 3), "zone_share_max": 0,
                "text": (f"Replacement for substation {sid}, {round(dist)} m away on a cell outside every counted hazard zone "
                         f"({100 * grid.v('land_cover:built-up', j):.0f} % built-up, {100 * grid.green_share(j):.0f} % green)."),
            },
        })
    return feats, repl


def voltage_kv(props: dict):
    if props.get("voltage_kv_max") is not None:
        return props["voltage_kv_max"]
    vals = [float(x) for x in str(props.get("voltage") or "").replace(",", ";").split(";") if x.strip()]
    return round(max(vals) / 1000, 1) if vals else None


def power_lines(cfg: dict, grid: Grid) -> tuple:
    """Power lines with their length in the city and in a counted zone, sampled every 10 m
    against the 100 m zone grid (any zone share > 0 counts, as in the housing plan)."""
    with open(ROOT / cfg["inputs"]["power_lines"]["path"], encoding="utf-8") as fh:
        gj = json.load(fh)
    feats = []
    tot = {"lines": 0, "lines_in_zone": 0, "length_m": 0.0, "length_in_city_m": 0.0, "in_zone_m": 0.0,
           "in_zone_m_by_hazard": {}}
    for k, f in enumerate(gj["features"], 1):
        geom = f["geometry"]
        parts = [geom["coordinates"]] if geom["type"] == "LineString" else geom["coordinates"]
        length = length_in = in_zone = 0.0
        per: dict = {}
        for coords in parts:
            for (lon1, lat1), (lon2, lat2) in zip([c[:2] for c in coords], [c[:2] for c in coords[1:]]):
                seg = distance_m(lon1, lat1, lon2, lat2)
                if seg == 0:
                    continue
                steps = max(1, int(math.ceil(seg / LINE_STEP_M)))
                part = seg / steps
                for t in range(steps):
                    u = (t + 0.5) / steps
                    i = grid.cell_of(lon1 + u * (lon2 - lon1), lat1 + u * (lat2 - lat1))
                    length += part
                    if i is None or not grid.valid[i]:
                        continue
                    length_in += part
                    hz = [z.split(":")[0] for z, v in grid.zone_shares(i).items() if v > 0]
                    if hz:
                        in_zone += part
                        for h in hz:
                            per[h] = per.get(h, 0.0) + part
        kv = voltage_kv(f["properties"])
        if in_zone == 0:
            action = "keep"
        elif "wildfire" in per and kv is not None and kv <= 66:
            action = "underground along safe streets (wildfire zone)"
        elif "wildfire" in per:
            action = "clear and keep a fire break under the line (wildfire zone)"
        else:
            action = "flood-proof the towers or reroute on safe ground when rebuilt (flood zone)"
        fid = f"LINE-{k:03d}"
        feats.append({
            "type": "Feature", "id": fid, "geometry": geom,
            "properties": {
                "id": fid, "kind": "power_line_today", "operator": f["properties"].get("operator"),
                "voltage_kv_max": kv, "length_m": round(length), "length_in_city_m": round(length_in),
                "length_in_zone_m": round(in_zone),
                "length_in_zone_m_by_hazard": {h: round(v) for h, v in sorted(per.items())},
                "action": action,
                "text": (f"Power line {fid} ({kv if kv is not None else 'unknown'} kV): "
                         + (f"{round(in_zone):,} m of its {round(length_in):,} m in the city lie in the "
                            f"{', '.join(sorted(per))} zone; {action}." if in_zone else "outside every counted hazard zone, kept.")),
            },
        })
        tot["lines"] += 1
        tot["lines_in_zone"] += int(in_zone > 0)
        tot["length_m"] += length
        tot["length_in_city_m"] += length_in
        tot["in_zone_m"] += in_zone
        for h, v in per.items():
            tot["in_zone_m_by_hazard"][h] = tot["in_zone_m_by_hazard"].get(h, 0.0) + v
    stats = {"lines": tot["lines"], "lines_in_zone": tot["lines_in_zone"],
             "length_km": round(tot["length_m"] / 1000, 2), "length_in_city_km": round(tot["length_in_city_m"] / 1000, 2),
             "in_zone_km": round(tot["in_zone_m"] / 1000, 2),
             "in_zone_km_by_hazard": {h: round(v / 1000, 2) for h, v in sorted(tot["in_zone_m_by_hazard"].items())}}
    return feats, stats


# ---------------------------------------------------------------- receipts

# ---------------------------------------------------------------- districts

def sun_times(lat: float, lon: float, date_iso: str, tz_hours: float) -> tuple:
    """Sunrise and sunset in local decimal hours: NOAA General Solar Position Calculations,
    zenith 90.833 degrees, longitude positive to the east."""
    day = datetime.date.fromisoformat(date_iso)
    doy = day.timetuple().tm_yday
    g = 2 * math.pi / (366 if calendar.isleap(day.year) else 365) * (doy - 1)
    eqtime = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g)
                       - 0.014615 * math.cos(2 * g) - 0.040849 * math.sin(2 * g))
    decl = (0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g)
            + 0.000907 * math.sin(2 * g) - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g))
    phi = math.radians(lat)
    ha = math.degrees(math.acos(math.cos(math.radians(90.833)) / (math.cos(phi) * math.cos(decl))
                                - math.tan(phi) * math.tan(decl)))
    sunrise = (720 - 4 * (lon + ha) - eqtime) / 60 + tz_hours
    sunset = (720 - 4 * (lon - ha) - eqtime) / 60 + tz_hours
    return sunrise, sunset


def hours_since(t_iso: str, day: str) -> float:
    return (datetime.datetime.fromisoformat(t_iso)
            - datetime.datetime.fromisoformat(day + "T00:00")).total_seconds() / 3600


def linear_integral(points: list, a: float, b: float) -> float:
    """Integral from a to b of the piecewise linear curve through the sorted points (t, y)."""
    total = 0.0
    for (t0, y0), (t1, y1) in zip(points, points[1:]):
        lo, hi = max(a, t0), min(b, t1)
        if hi <= lo:
            continue
        y_lo = y0 + (y1 - y0) * (lo - t0) / (t1 - t0)
        y_hi = y0 + (y1 - y0) * (hi - t0) / (t1 - t0)
        total += (y_lo + y_hi) / 2 * (hi - lo)
    return total


def load_profile(cfg: dict, lat: float, lon: float) -> dict:
    """The record day's national load curve against sunset and sunrise in Valencia."""
    lp = cfg["demand"]["load_profile"]
    day, tz = lp["day"], lp["tz_hours"]
    nxt = (datetime.date.fromisoformat(day) + datetime.timedelta(days=1)).isoformat()
    sunset = sun_times(lat, lon, day, tz)[1]
    sunrise = 24 + sun_times(lat, lon, nxt, tz)[0]
    peak = lp["day_max"]["mw"]
    pts = sorted((hours_since(t, day), v / peak) for t, v in lp["hourly_mw"].items())
    assert pts[0][0] <= sunset and pts[-1][0] >= sunrise, "the load samples do not span the night"
    assert max(y for _, y in pts) <= 1.0, "an hourly value exceeds the day's largest value"
    t_max = hours_since(lp["day_max"]["at"], day)
    after = peak if t_max > sunset else max(y * peak for t, y in pts if sunset < t < sunrise)
    night = linear_integral(pts, sunset, sunrise)
    return {
        "day": day, "sun_point": [round(lon, 5), round(lat, 5)],
        "sunset_h": round(sunset, 3), "sunrise_next_h": round(sunrise - 24, 3),
        "night_length_h": round(sunrise - sunset, 2),
        "day_max_mw": peak, "day_max_at": lp["day_max"]["at"], "day_max_after_sunset": t_max > sunset,
        "afternoon_max_mw": lp["afternoon_max"]["mw"], "afternoon_max_at": lp["afternoon_max"]["at"],
        "evening_ratio": round(after / peak, 4),
        "night_hours_at_peak": round(night, 3),
        "night_mean_ratio": round(night / (sunrise - sunset), 4),
    }


def num(x: float) -> str:
    """A number for a feature text: whole numbers from 100, otherwise three significant digits."""
    return f"{x:,.0f}" if abs(x) >= 100 else f"{x:.1f}" if abs(x) >= 10 else f"{x:.2f}"


def district_balance(cfg: dict, city: dict, grid: Grid, fa: dict, freed_frac: dict, roof_cell_mwh: dict,
                     housing_by_id: dict, dem: dict, roof: dict) -> tuple:
    """Yearly balance of rooftop solar against demand for each plan district, and the load after
    sunset on the record day. Same factors as the city-wide demand; the cells of a district are
    those of plan/districts.geojson."""
    k = demand_constants(cfg, city)
    n_res = cfg["inputs"]["check_city"]["population"]
    per_res = sum(fa["floor"]) / n_res
    with open(ROOT / cfg["inputs"]["plan_districts"], encoding="utf-8") as fh:
        gj = json.load(fh)
    sx = sy = sw = 0.0
    for f in gj["features"]:
        x, y = geom_centroid(f["geometry"])
        w = f["properties"]["residents"]
        sx, sy, sw = sx + x * w, sy + y * w, sw + w
    prof = load_profile(cfg, sy / sw, sx / sw)
    feats, rows = [], []
    for f in gj["features"]:
        p = f["properties"]
        did = p["id"]
        cells = housing_by_id.get(did, set())
        res = p["residents"]
        moved = p["residents_moved_in"] if p.get("residents_moved_in") is not None else max(0, res - p["residents_today"])
        kept = sum(fa["floor"][i] * (1.0 - freed_frac.get(i, 0.0)) for i in cells)
        h = k["h_kept"] * kept + k["h_new"] * moved * per_res
        cool = h * k["cdd"] * 24 / 1000 / k["seer"]
        other = res * k["other_kwh_per_res"]
        need = cool + other
        sun = sum(roof_cell_mwh.get(i, 0.0) for i in cells) * 1000
        peak = other / 1000 / 8760 * k["peak_ratio"] + h * k["dt"] / k["eer"] / 1e6
        evening = peak * prof["evening_ratio"]
        night = peak * prof["night_hours_at_peak"]
        cover = 100 * sun / need if need else 0.0
        row = {"district": did, "residents": res, "cells": len(cells), "demand_kwh": need, "cooling_kwh": cool,
               "other_kwh": other, "rooftop_kwh": sun, "peak_mw": peak, "evening_mw": evening, "night_mwh": night,
               "self_sufficient": sun >= need, "cooling_covered": sun >= cool, "cover_pct": cover}
        rows.append(row)
        fid = f"EN-{did}"
        feats.append({
            "type": "Feature", "id": fid, "geometry": f["geometry"],
            "properties": {
                "id": fid, "kind": "district_balance", "district": did, "residents": res,
                "demand_gwh": round(need / 1e6, 3), "cooling_gwh": round(cool / 1e6, 3),
                "other_gwh": round(other / 1e6, 3), "rooftop_pv_gwh": round(sun / 1e6, 3),
                "cover_pct": round(cover, 1), "self_sufficient": row["self_sufficient"],
                "rooftop_covers_cooling": row["cooling_covered"],
                "peak_mw": round(peak, 2), "evening_peak_mw": round(evening, 2), "night_storage_mwh": round(night, 1),
                "receipt": p.get("receipt"), "verified": bool(p.get("verified")),
                "text": (f"District {did}: {res:,} residents need {num(need / 1e6)} GWh a year, {num(cool / 1e6)} GWh of it "
                         f"for cooling; the roofs in the district give {num(sun / 1e6)} GWh ({cover:.0f} %). On the record "
                         f"day the load after sunset reaches {num(evening)} MW, and running the night on the district's "
                         f"own roofs takes {num(night)} MWh of storage."),
            },
        })
    tot_res = sum(r["residents"] for r in rows)
    ss = [r for r in rows if r["self_sufficient"]]
    cc = [r for r in rows if r["cooling_covered"]]
    by_cover = sorted(rows, key=lambda r: r["cover_pct"])
    acc, median_cover = 0, 0.0
    for r in by_cover:
        acc += r["residents"]
        if acc >= tot_res / 2:
            median_cover = r["cover_pct"]
            break

    def gwh(rs, key):
        return round(sum(r[key] for r in rs) / 1e6, 1)
    summary = {
        "districts": len(rows), "residents": tot_res,
        "demand_gwh": gwh(rows, "demand_kwh"), "cooling_gwh": gwh(rows, "cooling_kwh"),
        "other_gwh": gwh(rows, "other_kwh"), "rooftop_gwh": gwh(rows, "rooftop_kwh"),
        "cover_pct": round(100 * sum(r["rooftop_kwh"] for r in rows) / sum(r["demand_kwh"] for r in rows), 1),
        "cover_pct_median_by_residents": round(median_cover, 1),
        "self_sufficient_count": len(ss), "self_sufficient_residents": sum(r["residents"] for r in ss),
        "self_sufficient_residents_pct": round(100 * sum(r["residents"] for r in ss) / tot_res, 1),
        "cooling_covered_count": len(cc), "cooling_covered_residents": sum(r["residents"] for r in cc),
        "cooling_covered_residents_pct": round(100 * sum(r["residents"] for r in cc) / tot_res, 1),
        "peak_mw": round(sum(r["peak_mw"] for r in rows), 1),
        "evening_peak_mw": round(sum(r["evening_mw"] for r in rows), 1),
        "night_storage_mwh": round(sum(r["night_mwh"] for r in rows)),
        "self_sufficient_evening_peak_mw": round(sum(r["evening_mw"] for r in ss), 1),
        "self_sufficient_night_storage_mwh": round(sum(r["night_mwh"] for r in ss)),
        "outside_districts_cooling_gwh": round(dem["cooling_electricity_gwh"] - gwh(rows, "cooling_kwh"), 1),
        "outside_districts_rooftop_gwh": round(roof["mwh_per_year"] / 1000 - gwh(rows, "rooftop_kwh"), 1),
        "self_sufficient": [r["district"] for r in ss],
    }
    return feats, summary, prof


def latest_receipt(receipts: dict, sid: str, geom: dict):
    key = geom_key(geom)
    best = None
    for r in receipts.get(sid, []):
        if geom_key(r["geometry"]) == key and (best is None or (r["ts"] or "") > (best["ts"] or "")):
            best = r
    return best


def receipt_ok(rec) -> bool:
    site = rec["site"]
    exp = site.get("exposure") or {}
    for h in COUNTED:
        e = exp.get(h) or {}
        if e.get("modelled") is False:
            continue
        if e.get("zone_share") != 0:
            return False
    return not site.get("outside_boundary")


def attach_receipts(feats: list, receipts: dict) -> dict:
    counts = {"sites": 0, "with_receipt": 0, "verified": 0}
    for f in feats:
        p = f["properties"]
        if p["kind"] == "substation_today":
            # The receipt confirms the zone status of today's substation (not a zone share of 0).
            p["verified"] = bool(p.get("receipt"))
            continue
        if p["kind"] == "power_line_today":
            # A line is an existing asset measured against the grid; it is not a new site to confirm.
            p["receipt"], p["verified"] = None, False
            continue
        if p["kind"] == "district_balance":
            # The receipt is the plan's read_sites call for the district; the balance is not a new site.
            continue
        counts["sites"] += 1
        rec = None
        if p.get("receipt_candidates"):
            # Rooftop blocks: the receipt point is the cell with the most rooftop power; if its
            # receipt shows a zone or a point outside the city, try the next cell.
            rejected = []
            for cand in p["receipt_candidates"]:
                r = latest_receipt(receipts, f["id"], cand)
                p["receipt_point"] = cand
                if r is None:
                    break
                if receipt_ok(r):
                    rec = r
                    break
                rejected.append({"point": cand["coordinates"], "receipt": r["call_id"]})
            if rejected:
                p["receipt_points_rejected"] = rejected
            del p["receipt_candidates"]
        else:
            rec = latest_receipt(receipts, f["id"], p.get("receipt_point") or f["geometry"])
        p["receipt"] = rec["call_id"] if rec else None
        p["verified"] = False
        if not rec:
            continue
        counts["with_receipt"] += 1
        site = rec["site"]
        exp = site.get("exposure") or {}
        shares = {h: (exp.get(h) or {}).get("zone_share") for h in COUNTED}
        # The toolkit counts a hazard that is not modelled at a site as outside its zone.
        unmodelled = [h for h in COUNTED if (exp.get(h) or {}).get("modelled") is False]
        for h in unmodelled:
            shares[h] = 0
        p["receipt_zone_shares"] = shares
        if unmodelled:
            p["receipt_not_modelled"] = unmodelled
        vals = {}
        for layer, v in (site.get("values") or {}).items():
            if v.get("value") is not None:
                vals[layer] = v["value"]
            elif v.get("shares"):
                vals[layer] = {k: round(s, 3) for k, s in v["shares"].items()}
            elif v.get("mean") is not None:
                vals[layer] = {"min": v.get("min"), "mean": v.get("mean"), "max": v.get("max")}
        p["receipt_values"] = vals
        ok = all(s is not None and s == 0 for s in shares.values()) and not site.get("outside_boundary")
        p["verified"] = bool(ok)
        counts["verified"] += int(ok)
    return counts


def receipt_requests(feats: list) -> list:
    """read_sites calls still needed: sites without a matching receipt, by kind, 50 per call."""
    layers = {
        "rooftop_pv": ["solar_pvout", "built_surface", "population"] + ZONE_LAYERS,
        "ground_pv": ["solar_pvout", "solar_ghi", "land_cover", "population"] + ZONE_LAYERS,
        "wind_turbine": ["wind_power_100m", "wind_speed_100m", "land_cover", "population"] + ZONE_LAYERS,
        "wind_cell": ["wind_power_100m", "wind_speed_100m", "land_cover", "population"] + ZONE_LAYERS,
        "substation_today": ZONE_LAYERS + ["distance_to:power_lines"],
        "substation_new": ["land_cover", "distance_to:power_lines", "distance_to:substations"] + ZONE_LAYERS,
    }
    calls = []
    for kind, lay in layers.items():
        todo = [f for f in feats if f["properties"]["kind"] == kind and not f["properties"].get("receipt")]
        for s in range(0, len(todo), 50):
            calls.append({"kind": kind, "layers": lay[:10], "boundary_ref": "e39384d8b7900f24",
                          "sites": [{"id": f["id"], "geometry": f["properties"].get("receipt_point") or f["geometry"],
                                     "properties": {"kind": kind}} for f in todo[s:s + 50]]})
    return calls


# ---------------------------------------------------------------- numbers

CMD = "cd backend && python3 -m twin_api.systems.energy"



# Register texts name what a number is, not the number itself (the register and the twin show the value).
TEXTS = {
    "cooling.degree_days": "Cooling degree days a year in Valencia's hottest projected cell, 2041-2060 (SSP5-8.5, 90th percentile of the climate models, base 18 C); the energy system is sized on it.",
    "hot_days.max_days": "Days a year above 35 C in Valencia in 2041-2060 at most.",
    "solar.pvout_max_kwh_per_kwp_day": "Solar yield of Valencia's sunniest cell per installed kWp and day (Global Solar Atlas).",
    "wind.power_max_w_m2": "Wind power density at 100 m in Valencia's windiest cell (Global Wind Atlas).",
    "formula.hours_per_degree_day": "Hours per degree day in the degree-day method: yearly cooling heat equals H times cooling degree days times this factor.",
    "heat_transfer.kept_stock_w_per_m2k": "Heat transfer through envelope and ventilation per m2 of floor area and kelvin for the buildings that stay: TABULA's Spanish Mediterranean apartment block of 1960-1979.",
    "heat_transfer.new_floor_w_per_m2k": "Heat transfer through envelope and ventilation per m2 of floor area and kelvin for the new homes of the residents who move: TABULA's Spanish Mediterranean apartment block from 2007.",
    "peak.design_temperature_c": "Highest temperature on record at Valencia airport (10 August 2023, AEMET); the cooling peak is sized for it.",
    "ac.seer": "Seasonal efficiency of air conditioners, the EU minimum for units under 6 kW.",
    "ac.eer": "Efficiency of air conditioners at the hottest hour, the class A threshold of the EU label.",
    "city_2020.electricity_gwh": "Electricity Valencia used in 2020 (city statistical yearbook).",
    "city_2021.residents": "Registered residents of Valencia on 1 January 2021 (city statistical yearbook).",
    "spain_grid.peak_mw": "Highest load of Spain's peninsular grid in 2024 (Red Electrica).",
    "spain_grid.demand_gwh": "Electricity delivered by Spain's peninsular grid in 2024 (Red Electrica).",
    "spain_grid.peak_to_average": "Ratio of the Spanish grid's peak to its average load in 2024.",
    "spain_grid.renewable_pct": "Share of renewable power in Spain's electricity in 2024 (Red Electrica).",
    "rooftop.usable_share": "Share of a building's footprint that carries rooftop panels: suitable roofs times the area left after spacing and walkways.",
    "rooftop.kwp_per_m2": "Installed solar power per m2 of panel area.",
    "ground.kwp_per_m2": "Installed solar power per m2 of land in a fixed-tilt ground plant (2019 median).",
    "storage.hours": "Hours of full discharge that count as peaking capacity for a battery.",
    "storage.round_trip_efficiency": "Share of the charged electricity a utility lithium-ion battery gives back.",
    "buildings.storey_height_m": "Height of one storey in Valencia, measured in the data: GHSL building height against the Overture floor counts.",
    "floor_area.today_km2": "Floor area of all of Valencia's buildings today, all uses: GHSL built surface times storeys.",
    "floor_area.kept_km2": "Floor area of the buildings that stay outside the freed land.",
    "floor_area.new_km2": "New floor area for the residents who move, at today's floor area per resident.",
    "floor_area.cooled_km2": "Floor area to cool after the plan: the buildings that stay plus the new floor area; all of it is cooled.",
    "heat_transfer.city_mw_per_k": "Heat transfer coefficient of all cooled floor area after the plan.",
    "cooling.heat_gwh": "Heat that air conditioning removes from all buildings in the hottest projected year.",
    "cooling.electricity_gwh": "Electricity for cooling all buildings in the hottest projected year.",
    "cooling.electricity_today_stock_gwh": "Electricity for cooling today's buildings in the same climate, without the plan (comparison).",
    "other.electricity_gwh": "Electricity for all other uses at Valencia's 2020 use per resident; it already contains today's cooling, which the cooling demand counts again.",
    "demand.total_gwh": "Valencia's yearly electricity demand in the hottest projected case: cooling plus all other uses; today's cooling is in both parts, so the total errs high.",
    "peak.cooling_mw": "Electric load of cooling at the record temperature, every m2 cooled at once.",
    "peak.total_mw": "Peak load the grid is sized for: other load at the Spanish peak-to-average ratio plus the cooling peak.",
    "storage.power_mw": "Battery power that carries the cooling peak after sunset, when rooftop solar gives nothing.",
    "storage.energy_mwh": "Battery energy for the cooling peak over the peaking duration.",
    "storage.charge_mwh": "Electricity it takes to fill that battery once.",
    "rooftop.buildings_count": "Buildings that get rooftop solar: outside the freed land and outside every counted hazard zone.",
    "rooftop.capacity_mwp": "Installed rooftop solar power on those buildings.",
    "rooftop.yield_gwh": "Yearly rooftop solar yield at the solar yield of each building's cell.",
    "ground.capacity_mwp": "Installed ground solar power on bare land and paved yards outside every counted zone.",
    "ground.yield_gwh": "Yearly ground solar yield.",
    "wind.turbines_count": "Wind turbines that fit on safe land that is not green and away from homes.",
    "wind.threshold_w_m2": "Lowest wind power density of wind power class 3 ('Fair') at 50 m; classes 1 and 2 are 'Poor' and 'Marginal' (NREL wind resource atlas).",
    "wind_cell_02.power_w_m2": "Wind power density at 100 m on the windiest cell outside every counted zone that is not green; it falls short of the class 3 threshold, so the plan builds no wind turbine.",
    "wind_cell_01.turbine_gwh": "Yearly yield one 3.4 MW turbine would have on Valencia's windiest safe cell, which is green land and therefore not used.",
    "wind_cell_02.turbine_gwh": "Yearly yield one 3.4 MW turbine would have on the windiest safe cell that is not green, which lies too close to plan homes and is therefore not used.",
    "local.supply_gwh": "Yearly electricity from sun and wind inside the city.",
    "local.cover_pct": "Share of the yearly demand that sun and wind inside the city cover; the grid brings the rest.",
    "substations.count": "Substations the toolkit lists in Valencia.",
    "substations.in_zone_count": "Substations that stand in a counted hazard zone at their point; each gets a replacement site on safe ground.",
    "substations.replaced_outside_zones.count": "Substations rebuilt outside every counted hazard zone.",
    "power_lines.count": "Power lines the toolkit lists in Valencia.",
    "power_lines.in_zone_count": "Power lines with any length in a counted hazard zone.",
    "power_lines.in_zone_km": "Length of power lines inside the city that lies in a counted hazard zone.",
    "sites.verified_count": "New energy sites with a read_sites receipt showing zone share 0 for every counted hazard.",
    "load.record_day_max_mw": "Largest 5-minute load of Spain's grid on 10 August 2023, the day of Valencia's record temperature; it came at 21:40, after sunset (Red Electrica, peninsula and islands).",
    "load.record_day_afternoon_max_mw": "Largest 5-minute load of Spain's grid in the afternoon of 10 August 2023, at 14:35; it stayed below the evening value (Red Electrica, peninsula and islands).",
    "load.sunset_h": "Sunset in Valencia on 10 August 2023 in local summer time, in decimal hours: NOAA solar position equations at the resident-weighted centre of the plan districts.",
    "load.night_hours_at_peak": "Hours at full peak load that the night from sunset to sunrise holds on the record day: Spain's load curve of 10 and 11 August 2023, divided by the day's largest value and summed from sunset to sunrise.",
    "storage.night_share_pct": "Share of that night that a battery of 4 hours at the peak load carries.",
    "districts.count": "Plan districts; together they hold every resident of the plan.",
    "districts.demand_gwh": "Yearly electricity demand of all plan districts: cooling of the floor area in their cells plus the other electricity of their residents.",
    "districts.rooftop_gwh": "Yearly rooftop solar yield of the buildings inside the plan districts.",
    "districts.cover_pct": "Share of the districts' yearly demand that the roofs inside them give.",
    "districts.cover_median_pct": "Rooftop share of the yearly demand in the district of the median resident: half of the residents live in districts whose roofs give less.",
    "districts.self_sufficient_count": "Plan districts whose roofs give at least their yearly demand.",
    "districts.self_sufficient_residents": "Residents of the plan districts whose roofs give at least their yearly demand.",
    "districts.self_sufficient_residents_pct": "Share of all residents who live in a district whose roofs give at least its yearly demand.",
    "districts.cooling_covered_residents_pct": "Share of all residents who live in a district whose roofs give at least its yearly cooling electricity.",
    "districts.evening_peak_mw": "Sum of the districts' loads after sunset on the record day; the day's largest load came after sunset, so rooftop solar does not lower it.",
    "districts.night_storage_mwh": "Storage all districts would need to run from sunset to sunrise of the record day on their own roofs.",
    "districts.self_sufficient_night_storage_mwh": "Storage the self-sufficient districts need to run from sunset to sunrise of the record day on their own roofs.",
}


def register_values(cfg, dem, roof, ground, wnd, ss, lines, totals, rc, dist, prof) -> dict:
    """Values the register reads from systems/energy_meta.json (path register.<key>)."""
    checks = {c["id"]: c for c in wnd.get("checks", [])}
    return {
        "load_sunset_h": prof["sunset_h"],
        "load_night_hours_at_peak": prof["night_hours_at_peak"],
        "load_evening_ratio": prof["evening_ratio"],
        "districts_count": dist["districts"],
        "districts_demand_gwh": dist["demand_gwh"],
        "districts_rooftop_gwh": dist["rooftop_gwh"],
        "districts_cover_pct": dist["cover_pct"],
        "districts_cover_median_pct": dist["cover_pct_median_by_residents"],
        "districts_self_sufficient_count": dist["self_sufficient_count"],
        "districts_self_sufficient_residents": dist["self_sufficient_residents"],
        "districts_self_sufficient_residents_pct": dist["self_sufficient_residents_pct"],
        "districts_cooling_covered_residents_pct": dist["cooling_covered_residents_pct"],
        "districts_evening_peak_mw": dist["evening_peak_mw"],
        "districts_night_storage_mwh": dist["night_storage_mwh"],
        "districts_self_sufficient_night_storage_mwh": dist["self_sufficient_night_storage_mwh"],
        "storey_height_m": dem["storey_height_m"],
        "floor_area_today_km2": dem["floor_area_today_km2"],
        "floor_area_per_resident_m2": dem["floor_area_per_resident_m2"],
        "residents_moved_in": dem["residents_moved_in"],
        "floor_area_kept_km2": dem["floor_area_kept_km2"],
        "floor_area_new_km2": dem["floor_area_new_km2"],
        "floor_area_km2": dem["floor_area_km2"],
        "h_mw_per_k": dem["h_mw_per_k"],
        "cooling_heat_gwh": dem["cooling_heat_gwh"],
        "cooling_electricity_gwh": dem["cooling_electricity_gwh"],
        "cooling_electricity_today_stock_gwh": dem["cooling_electricity_today_stock_gwh"],
        "cooling_per_resident_kwh": dem["cooling_kwh_per_resident"],
        "other_per_resident_kwh": dem["other_kwh_per_resident"],
        "other_electricity_gwh": dem["other_electricity_gwh"],
        "demand_total_gwh": dem["total_gwh"],
        "peak_other_mw": dem["peak_other_mw"],
        "peak_cooling_mw": dem["peak_cooling_mw"],
        "peak_total_mw": dem["peak_total_mw"],
        "storage_mw": dem["storage_mw"],
        "storage_mwh": dem["storage_mwh"],
        "storage_charge_mwh": dem["storage_charge_mwh"],
        "rooftop_buildings_count": roof["buildings_with_pv"],
        "rooftop_footprint_km2": round(roof["footprint_m2_with_pv"] / 1e6, 2),
        "rooftop_capacity_mwp": round(roof["kwp"] / 1000, 1),
        "rooftop_yield_gwh": round(roof["mwh_per_year"] / 1000, 1),
        "ground_sites_count": ground["sites"],
        "ground_area_ha": round(ground["panel_area_m2"] / 1e4, 2),
        "ground_capacity_mwp": round(ground["kwp"] / 1000, 2),
        "ground_yield_gwh": round(ground["mwh_per_year"] / 1000, 2),
        "wind_turbines_count": wnd["turbines"],
        "wind_cell_02_power_w_m2": round(checks["WC-02"]["wind_power_w_m2"], 1) if "WC-02" in checks else None,
        "wind_cell_01_gwh": round(checks["WC-01"]["aep_mwh"] / 1000, 2) if "WC-01" in checks else None,
        "wind_cell_02_gwh": round(checks["WC-02"]["aep_mwh"] / 1000, 2) if "WC-02" in checks else None,
        "local_supply_gwh": totals["supply_gwh"],
        "local_cover_pct": totals["coverage_pct"],
        "grid_import_gwh": totals["grid_import_gwh"],
        "substations_count": len(ss),
        "substations_in_zone_count": sum(1 for f in ss if f["properties"]["in_zone"]),
        "power_lines_count": lines["lines"],
        "power_lines_in_zone_count": lines["lines_in_zone"],
        "power_lines_in_city_km": lines["length_in_city_km"],
        "power_lines_in_zone_km": lines["in_zone_km"],
        "sites_count": rc["sites"],
        "sites_verified_count": rc["verified"],
    }


def numbers(cfg, reg, ss, wnd, verified_receipts, wind_decision_receipt=None, repl_receipts=(), ground_receipts=()) -> dict:
    d, s_, g = cfg["demand"], cfg["supply"], cfg["grid"]
    city = cfg["inputs"]["city_read"]["call_id"]
    inp = cfg["inputs"]
    population = inp["check_city"]["call_id"]
    grids = [inp["grid_people_hazards"]["call_id"], inp["grid_land_energy"]["call_id"]]
    floor_ids = [inp["grid_people_hazards"]["call_id"], inp["grid_height"]["call_id"], inp["buildings"]["call_id"]]
    floor_files = [inp["grid_people_hazards"]["path"], inp["grid_height"]["path"], inp["buildings"]["path"]]
    plan_files = [inp["plan_districts"], inp["plan_freed_land"]]
    demand_ids = [city] + floor_ids + [population]
    ground_ids = grids + list(ground_receipts)
    supply_ids = [inp["buildings"]["call_id"], inp["grid_ghi_wind_speed"]["call_id"]] + ground_ids
    supply_files = [inp["buildings"]["path"], inp["grid_people_hazards"]["path"], inp["grid_land_energy"]["path"],
                    inp["grid_ghi_wind_speed"]["path"], "data/calllog.jsonl"] + plan_files
    receipts = sorted({f["properties"]["receipt"] for f in ss if f["properties"].get("receipt")})
    ht = d["heat_transfer"]
    cp = d["cooling_peak"]
    st = d["storage"]

    def tk(path, rnd):
        return {"kind": "toolkit", "tool": "read_sites", "call_id": city, "path": path, "round": rnd}

    def ext(url, title, step=None):
        o = {"kind": "external", "url": url, "title": title}
        if step:
            o["step"] = step
        return o

    def sc(key, step, inputs, call_ids):
        return {"kind": "script", "script": SCRIPT, "command": CMD, "inputs": inputs,
                "call_ids": list(dict.fromkeys(call_ids)), "step": step, "output": "systems/energy_meta.json",
                "path": f"register.{key}"}

    def e(eid, value, unit, source):
        return {"id": f"valencia.energy.{eid}", "value": value, "unit": unit, "text": TEXTS[eid], "source": source,
                "data_version": cfg["data_version"]}

    out = [
        e("cooling.degree_days", round(get_path(call_response(city), d["cooling_degree_days"]["path"])),
          "degree days per year (base 18 C)", tk(d["cooling_degree_days"]["path"], 0)),
        e("hot_days.max_days", round(get_path(call_response(city), cp["hot_days_path"])), "days per year above 35 C",
          tk(cp["hot_days_path"], 0)),
        e("solar.pvout_max_kwh_per_kwp_day", round(get_path(call_response(city), "payload.sites[0].values.solar_pvout.max"), 3),
          "kWh per kWp per day", tk("payload.sites[0].values.solar_pvout.max", 3)),
        e("wind.power_max_w_m2", round(get_path(call_response(city), "payload.sites[0].values.wind_power_100m.max"), 1),
          "W/m2", tk("payload.sites[0].values.wind_power_100m.max", 1)),
        e("formula.hours_per_degree_day", 24, "h per degree day",
          ext(d["formula"]["url"], "Heating and Cooling Degree Days (degree-day method, E = UA x sum of dT x dt)",
              "24 h per day turns degree days into degree hours")),
        e("heat_transfer.kept_stock_w_per_m2k", ht["kept_stock"]["value"], "W per K and m2 of floor area",
          ext(ht["kept_stock"]["url"], "TABULA/EPISCOPE tabula-calculator.xlsx, row ES.ME.AB.04.Gen.ReEx.001.001",
              "h_Transmission 1.264 + h_Ventilation 0.68")),
        e("heat_transfer.new_floor_w_per_m2k", ht["new_floor_area"]["value"], "W per K and m2 of floor area",
          ext(ht["new_floor_area"]["url"], "TABULA/EPISCOPE tabula-calculator.xlsx, row ES.ME.AB.06.Gen.ReEx.001.001",
              "h_Transmission 0.889 + h_Ventilation 0.425")),
        e("peak.design_temperature_c", cp["design_temperature_c"], "C",
          ext(cp["design_temperature_url"], "AEMET, Avance climatologico agosto 2023 (Valencia airport, 10 August 2023)")),
        e("ac.seer", d["seer"]["value"], "ratio", ext(d["seer"]["url"], "Commission Regulation (EU) No 206/2012, Annex I, Table 6")),
        e("ac.eer", cp["eer"]["value"], "ratio", ext(cp["eer"]["url"], "Commission Directive 2002/31/EC, Annex IV, Table 1.1")),
        e("city_2020.electricity_gwh", d["other_electricity"]["city_electricity_gwh"], "GWh per year",
          ext(d["other_electricity"]["url"], "Ajuntament de Valencia, Recull 2022, Abastecimientos basicos 2020")),
        e("city_2021.residents", d["other_electricity"]["city_population"], "residents",
          ext(d["other_electricity"]["url"], "Ajuntament de Valencia, Recull 2022, Poblacion a 1/1/2021")),
        e("spain_grid.peak_mw", d["peak"]["peak_mw"], "MW", ext(d["peak"]["peak_url"], "Red Electrica, year-end press release 2024")),
        e("spain_grid.demand_gwh", d["peak"]["demand_gwh"], "GWh per year",
          ext(d["peak"]["demand_url"], "Red Electrica, demand press release January 2025")),
        e("spain_grid.peak_to_average", round(d["peak"]["peak_mw"] / (d["peak"]["demand_gwh"] * 1000 / d["peak"]["hours"]), 4), "ratio",
          {"kind": "calc", "expr": "a / (b * 1000 / 8784)",
           "inputs": {"a": "valencia.energy.spain_grid.peak_mw", "b": "valencia.energy.spain_grid.demand_gwh"}}),
        e("spain_grid.renewable_pct", g["spain_mix_2024"]["renewable_share_pct"], "%",
          ext(g["spain_mix_2024"]["url"], "Red Electrica, press release on the Informe del sistema electrico espanol 2024")),
        e("rooftop.usable_share", s_["rooftop"]["usable_share_of_footprint"], "share of footprint",
          ext(s_["rooftop"]["url"], "Bodis et al. 2019, Renewable and Sustainable Energy Reviews 114, 109309, section 2.1", "0.49 x 0.60")),
        e("rooftop.kwp_per_m2", s_["rooftop"]["kwp_per_m2"], "kWp per m2", ext(s_["rooftop"]["kwp_per_m2_url"], "Fraunhofer ISE, Photovoltaics Report")),
        e("ground.kwp_per_m2", s_["ground"]["kwp_per_m2_land"], "kWp per m2 of land",
          ext(s_["ground"]["url"], "Bolinger and Bolinger 2022, Land Requirements for Utility-Scale PV", "0.35 MWdc per acre / 4,046.86 m2")),
        e("storage.hours", st["hours"], "h", ext(st["hours_url"], "Denholm et al. 2019, NREL/TP-6A20-74184, p. 1")),
        e("storage.round_trip_efficiency", st["round_trip_efficiency"], "ratio",
          ext(st["round_trip_url"], "NREL/NLR Annual Technology Baseline 2025, Utility-Scale Battery Storage")),
        e("buildings.storey_height_m", reg["storey_height_m"], "m",
          sc("storey_height_m", "sum(built surface x GHSL height) / sum(built surface x mean Overture num_floors) over cells "
             "where at least 80 % of the footprint has num_floors", floor_files, floor_ids)),
        e("floor_area.today_km2", reg["floor_area_today_km2"], "km2",
          sc("floor_area_today_km2", "sum over cells of GHSL built surface x max(1, GHSL height / storey height)", floor_files, floor_ids)),
        e("floor_area.kept_km2", reg["floor_area_kept_km2"], "km2",
          sc("floor_area_kept_km2", "sum over cells of floor area x (1 - share of the cell under freed land)",
             floor_files + plan_files, floor_ids)),
        e("floor_area.new_km2", reg["floor_area_new_km2"], "km2",
          sc("floor_area_new_km2", "residents_moved_in of the plan districts x floor area today / residents (check_city)",
             floor_files + plan_files, floor_ids + [population])),
        e("floor_area.cooled_km2", reg["floor_area_km2"], "km2",
          sc("floor_area_km2", "kept floor area + new floor area", floor_files + plan_files, floor_ids + [population])),
        e("heat_transfer.city_mw_per_k", reg["h_mw_per_k"], "MW per K",
          sc("h_mw_per_k", "kept floor area x 1.944 + new floor area x 1.314 W per K and m2", floor_files + plan_files,
             floor_ids + [population])),
        e("cooling.heat_gwh", reg["cooling_heat_gwh"], "GWh per year",
          sc("cooling_heat_gwh", "H x cooling degree days of the hottest cell x 24 h", floor_files + plan_files, demand_ids)),
        e("cooling.electricity_gwh", reg["cooling_electricity_gwh"], "GWh per year",
          sc("cooling_electricity_gwh", "cooling heat / SEER 4.6", floor_files + plan_files, demand_ids)),
        e("cooling.electricity_today_stock_gwh", reg["cooling_electricity_today_stock_gwh"], "GWh per year",
          sc("cooling_electricity_today_stock_gwh", "floor area today x 1.944 W per K and m2 x cooling degree days x 24 h / SEER",
             floor_files, [city] + floor_ids)),
        e("other.electricity_gwh", reg["other_electricity_gwh"], "GWh per year",
          sc("other_electricity_gwh", "2,444.31 GWh / 797,665 residents x 860,025 residents (check_city); contains today's cooling",
             ["systems/config.json"], [population])),
        e("demand.total_gwh", reg["demand_total_gwh"], "GWh per year",
          sc("demand_total_gwh", "cooling electricity + other electricity", floor_files + plan_files, demand_ids)),
        e("peak.cooling_mw", reg["peak_cooling_mw"], "MW",
          sc("peak_cooling_mw", "H x (46.8 C - 18 C) / EER 3.2", floor_files + plan_files, demand_ids)),
        e("peak.total_mw", reg["peak_total_mw"], "MW",
          sc("peak_total_mw", "other electricity / 8,760 h x peak-to-average ratio + cooling peak", floor_files + plan_files, demand_ids)),
        e("storage.power_mw", reg["storage_mw"], "MW",
          sc("storage_mw", "cooling peak", floor_files + plan_files, demand_ids)),
        e("storage.energy_mwh", reg["storage_mwh"], "MWh",
          sc("storage_mwh", "cooling peak x 4 h", floor_files + plan_files, demand_ids)),
        e("storage.charge_mwh", reg["storage_charge_mwh"], "MWh",
          sc("storage_charge_mwh", "battery energy / round-trip efficiency 0.85", floor_files + plan_files, demand_ids)),
        e("rooftop.buildings_count", reg["rooftop_buildings_count"], "buildings",
          sc("rooftop_buildings_count", "buildings whose centre lies in a cell outside every counted zone and outside freed land",
             [inp["buildings"]["path"], inp["plan_freed_land"]], [inp["buildings"]["call_id"]] + grids)),
        e("rooftop.capacity_mwp", reg["rooftop_capacity_mwp"], "MWp",
          sc("rooftop_capacity_mwp", "footprint area x usable share x kWp per m2", [inp["buildings"]["path"]], [inp["buildings"]["call_id"]] + grids)),
        e("rooftop.yield_gwh", reg["rooftop_yield_gwh"], "GWh per year",
          sc("rooftop_yield_gwh", "sum over buildings of kWp x solar_pvout x 365.25", [inp["buildings"]["path"], inp["grid_land_energy"]["path"]],
             [inp["buildings"]["call_id"]] + grids)),
        e("ground.capacity_mwp", reg["ground_capacity_mwp"], "MWp",
          sc("ground_capacity_mwp", "eligible bare or paved area x 0.0865 kWp per m2, excluding sites rejected by read_sites",
             [inp["grid_land_energy"]["path"], inp["grid_people_hazards"]["path"], "data/calllog.jsonl"], ground_ids)),
        e("ground.yield_gwh", reg["ground_yield_gwh"], "GWh per year",
          sc("ground_yield_gwh", "kWp x solar_pvout x 365.25 per eligible site after read_sites exclusions",
             [inp["grid_land_energy"]["path"], "data/calllog.jsonl"], ground_ids)),
        e("wind.turbines_count", reg["wind_turbines_count"], "turbines",
          sc("wind_turbines_count", "cells outside every zone, not green, nobody living there, no plan homes and at most 50 residents within 300 m",
             [inp["grid_land_energy"]["path"], inp["grid_people_hazards"]["path"]], grids)),
    ]
    for k, c in enumerate(wnd.get("checks", []), 1):
        key = f"wind_cell_{k:02d}_gwh"
        out.append(e(f"wind_cell_{k:02d}.turbine_gwh", reg[key], "GWh per year",
                     sc(key, "Weibull k from wind_power_100m and wind_speed_100m (air 1.225 kg/m3), IEA 3.4 MW 130 m power curve, 8,760 h",
                        [inp["grid_land_energy"]["path"], inp["grid_ghi_wind_speed"]["path"]], grids + [inp["grid_ghi_wind_speed"]["call_id"]])))
    thr = s_["wind"]["threshold"]
    out += [
        e("wind.threshold_w_m2", thr["power_density_w_m2"], "W/m2 at 50 m", ext(thr["url"], thr["source"], thr["rule"])),
    ]
    if wind_decision_receipt:
        out.append(e("wind_cell_02.power_w_m2", reg["wind_cell_02_power_w_m2"], "W/m2 at 100 m",
                     {"kind": "toolkit", "tool": "read_sites", "call_id": wind_decision_receipt,
                      "path": "payload.sites[id=WC-02].values.wind_power_100m.value", "round": 1}))
    out += [
        e("local.supply_gwh", reg["local_supply_gwh"], "GWh per year",
          sc("local_supply_gwh", "rooftop solar + ground solar + wind", supply_files, supply_ids)),
        e("local.cover_pct", reg["local_cover_pct"], "%",
          sc("local_cover_pct", "local supply / yearly demand x 100", supply_files + floor_files, supply_ids + demand_ids)),
        e("substations.count", reg["substations_count"], "substations",
          sc("substations_count", "features in the substations export", [inp["substations"]["path"]], [inp["substations"]["call_id"]])),
        e("substations.in_zone_count", reg["substations_in_zone_count"], "substations",
          sc("substations_in_zone_count", "read_sites zone_share above 0 at each substation point", [inp["substations"]["path"], "data/calllog.jsonl"],
             [inp["substations"]["call_id"]] + receipts)),
        e("substations.replaced_outside_zones.count", reg["substations_replaced_outside_zones_count"], "substations",
          sc("substations_replaced_outside_zones_count",
             "count replacement substation sites (kind substation_new) whose read_sites receipt shows zone share 0 for every counted hazard",
             ["systems/energy.geojson", "data/calllog.jsonl"], [inp["substations"]["call_id"]] + list(repl_receipts))),
        e("power_lines.count", reg["power_lines_count"], "lines",
          sc("power_lines_count", "features in the power lines export", [inp["power_lines"]["path"]], [inp["power_lines"]["call_id"]])),
        e("power_lines.in_zone_count", reg["power_lines_in_zone_count"], "lines",
          sc("power_lines_in_zone_count", "lines with any 10 m sample on a cell with a counted zone share above 0",
             [inp["power_lines"]["path"], inp["grid_people_hazards"]["path"]], [inp["power_lines"]["call_id"], inp["grid_people_hazards"]["call_id"]])),
        e("power_lines.in_zone_km", reg["power_lines_in_zone_km"], "km",
          sc("power_lines_in_zone_km", "length of the 10 m samples inside the city on cells with a counted zone share above 0",
             [inp["power_lines"]["path"], inp["grid_people_hazards"]["path"]], [inp["power_lines"]["call_id"], inp["grid_people_hazards"]["call_id"]])),
        e("sites.verified_count", reg["sites_verified_count"], "sites",
          sc("sites_verified_count", "match each site's geometry to a read_sites call and check zone_share",
             ["data/calllog.jsonl"], verified_receipts + grids)),
    ]
    lp = d["load_profile"]
    sun_files = ["systems/config.json", inp["plan_districts"]]
    sun_ids = [inp["grid_people_hazards"]["call_id"]]
    dist_files = floor_files + plan_files + [inp["grid_land_energy"]["path"]]
    dist_ids = demand_ids + [inp["buildings"]["call_id"]] + grids
    out += [
        e("load.record_day_max_mw", lp["day_max"]["mw"], "MW",
          ext(lp["day_max"]["url"], "Red Electrica REData, Demanda nacional en tiempo real, Demanda real, 10 August 2023 18:00 to 23:59",
              "largest 5-minute value, at 21:40 (+02:00)")),
        e("load.record_day_afternoon_max_mw", lp["afternoon_max"]["mw"], "MW",
          ext(lp["afternoon_max"]["url"], "Red Electrica REData, Demanda nacional en tiempo real, Demanda real, 10 August 2023 12:00 to 17:59",
              "largest 5-minute value, at 14:35 (+02:00)")),
        e("load.sunset_h", reg["load_sunset_h"], "h, local time (+02:00)",
          sc("load_sunset_h", "NOAA sunset (zenith 90.833 degrees) on 10 August 2023 at the resident-weighted centre of the plan districts",
             sun_files, sun_ids)),
        e("load.night_hours_at_peak", reg["load_night_hours_at_peak"], "h",
          sc("load_night_hours_at_peak", "integral from sunset to next sunrise of the hourly load (linear between full hours) / largest load of the day",
             sun_files, sun_ids)),
        e("storage.night_share_pct", round(100 * st["hours"] / reg["load_night_hours_at_peak"], 1), "%",
          {"kind": "calc", "expr": "a / b * 100",
           "inputs": {"a": "valencia.energy.storage.hours", "b": "valencia.energy.load.night_hours_at_peak"}}),
        e("districts.count", reg["districts_count"], "districts",
          sc("districts_count", "features of plan/districts.geojson", [inp["plan_districts"]], [inp["grid_people_hazards"]["call_id"]])),
        e("districts.demand_gwh", reg["districts_demand_gwh"], "GWh per year",
          sc("districts_demand_gwh", "sum over districts of (kept floor area x 1.944 + moved residents x floor area per resident x 1.314) "
             "x cooling degree days x 24 h / SEER + residents x other electricity per resident", dist_files, dist_ids)),
        e("districts.rooftop_gwh", reg["districts_rooftop_gwh"], "GWh per year",
          sc("districts_rooftop_gwh", "sum of the rooftop solar yield of the cells in each district", dist_files, dist_ids)),
        e("districts.cover_pct", reg["districts_cover_pct"], "%",
          sc("districts_cover_pct", "rooftop yield in the districts / demand of the districts x 100", dist_files, dist_ids)),
        e("districts.cover_median_pct", reg["districts_cover_median_pct"], "%",
          sc("districts_cover_median_pct", "districts sorted by rooftop share of their demand; share of the district where the "
             "running sum of residents reaches half", dist_files, dist_ids)),
        e("districts.self_sufficient_count", reg["districts_self_sufficient_count"], "districts",
          sc("districts_self_sufficient_count", "districts with rooftop yield >= yearly demand", dist_files, dist_ids)),
        e("districts.self_sufficient_residents", reg["districts_self_sufficient_residents"], "residents",
          sc("districts_self_sufficient_residents", "residents of districts with rooftop yield >= yearly demand", dist_files, dist_ids)),
        e("districts.self_sufficient_residents_pct", reg["districts_self_sufficient_residents_pct"], "%",
          sc("districts_self_sufficient_residents_pct", "residents of districts with rooftop yield >= yearly demand / all residents x 100",
             dist_files, dist_ids)),
        e("districts.cooling_covered_residents_pct", reg["districts_cooling_covered_residents_pct"], "%",
          sc("districts_cooling_covered_residents_pct", "residents of districts with rooftop yield >= cooling electricity / all residents x 100",
             dist_files, dist_ids)),
        e("districts.evening_peak_mw", reg["districts_evening_peak_mw"], "MW",
          sc("districts_evening_peak_mw", "sum over districts of design peak (other load at the peak-to-average ratio + cooling at "
             "46.8 C / EER) x largest load after sunset / largest load of the record day", dist_files + sun_files, dist_ids)),
        e("districts.night_storage_mwh", reg["districts_night_storage_mwh"], "MWh",
          sc("districts_night_storage_mwh", "sum over districts of design peak x hours at peak from sunset to sunrise",
             dist_files + sun_files, dist_ids)),
        e("districts.self_sufficient_night_storage_mwh", reg["districts_self_sufficient_night_storage_mwh"], "MWh",
          sc("districts_self_sufficient_night_storage_mwh", "the same sum over the self-sufficient districts", dist_files + sun_files, dist_ids)),
    ]
    return {"area": "energy", "numbers": out}


# ---------------------------------------------------------------- main

def main() -> int:
    cfg = load_config()
    city = call_response(cfg["inputs"]["city_read"]["call_id"])
    grid = Grid(cfg)
    frac = inside_fractions(grid, cfg)
    freed_by_id = plan_cells(grid, ROOT / cfg["inputs"]["plan_freed_land"])
    housing_by_id = plan_cells(grid, ROOT / cfg["inputs"]["plan_districts"])
    freed = set().union(*freed_by_id.values()) if freed_by_id else set()
    housing = set().union(*housing_by_id.values()) if housing_by_id else set()
    receipts = read_sites_receipts()

    fa = floor_area(cfg, grid)
    freed_frac = freed_fractions(cfg, grid)
    dem = demand(cfg, city, grid, fa, freed_frac)
    roof_feats, roof, roof_cell_mwh = rooftop(cfg, grid, freed, rejected_roof_cells(grid, receipts))
    ground_feats, ground = ground_solar(cfg, grid, frac, freed, housing, receipts)
    wind_feats, wnd = wind(cfg, grid, frac, freed, housing)
    ss_feats, repl_feats = substations(cfg, grid, frac, freed, housing, receipts)
    line_feats, lines = power_lines(cfg, grid)
    dist_feats, dist, prof = district_balance(cfg, city, grid, fa, freed_frac, roof_cell_mwh, housing_by_id, dem, roof)

    feats = roof_feats + ground_feats + wind_feats + ss_feats + repl_feats + line_feats + dist_feats
    inp = cfg["inputs"]
    grids = [inp["grid_people_hazards"]["call_id"], inp["grid_land_energy"]["call_id"]]
    call_ids = {
        "district_balance": [inp["city_read"]["call_id"], inp["check_city"]["call_id"], inp["buildings"]["call_id"],
                             inp["grid_height"]["call_id"]] + grids,
        "rooftop_pv": [inp["buildings"]["call_id"]] + grids,
        "ground_pv": grids + [inp["grid_ghi_wind_speed"]["call_id"]],
        "wind_turbine": grids + [inp["grid_ghi_wind_speed"]["call_id"]],
        "wind_cell": grids + [inp["grid_ghi_wind_speed"]["call_id"]],
        "substation_today": [inp["substations"]["call_id"]] + grids,
        "substation_new": [inp["substations"]["call_id"]] + grids,
        "power_line_today": [inp["power_lines"]["call_id"], inp["grid_people_hazards"]["call_id"]],
    }
    for f in feats:
        f["properties"]["system"] = "energy"
        f["properties"]["call_ids"] = call_ids[f["properties"]["kind"]]
    rc = attach_receipts(feats, receipts)
    verified_receipts = sorted({f["properties"]["receipt"] for f in feats
                                if f["properties"].get("verified")
                                and f["properties"]["kind"] not in ("substation_today", "district_balance")})
    supply_mwh = roof["mwh_per_year"] + ground["mwh_per_year"] + wnd["mwh_per_year"]
    totals = {
        "supply_gwh": round(supply_mwh / 1000, 1),
        "coverage_pct": round(100 * supply_mwh / 1000 / dem["total_gwh"], 1),
        "solar_mwp": round((roof["kwp"] + ground["kwp"]) / 1000, 1),
        "grid_import_gwh": round(dem["total_gwh"] - supply_mwh / 1000, 1),
    }
    with open(ROOT / cfg["inputs"]["power_plants"]["path"], encoding="utf-8") as fh:
        n_plants = len(json.load(fh)["features"])

    gj = {"type": "FeatureCollection", "name": "valencia_energy_system",
          "plan": "Energy sites for the Valencia plan; numbers per site, receipts from read_sites",
          "features": feats}
    write_json(OUT_GEOJSON, gj)
    # Why no wind turbine: the windiest safe, non-green cell against the class 3 threshold.
    thr = cfg["supply"]["wind"]["threshold"]
    wc2 = next((f["properties"] for f in feats if f["properties"]["id"] == "WC-02"), None)
    wind_decision = None
    if wc2:
        wind_decision = {
            "cell": "WC-02", "wind_power_w_m2_at_100m": wc2["wind_power_w_m2"], "receipt": wc2.get("receipt"),
            "verified": wc2.get("verified"), "threshold_w_m2_at_50m": thr["power_density_w_m2"],
            "threshold_source": thr["url"], "below_threshold": wc2["wind_power_w_m2"] < thr["power_density_w_m2"],
            "readme_sentence": (f"The plan builds no wind turbine: the windiest cell outside every counted zone that is not green "
                                f"has {wc2['wind_power_w_m2']:.0f} W/m2 of wind power at 100 m (Global Wind Atlas, read_sites "
                                f"{wc2.get('receipt')}), below the {thr['power_density_w_m2']} W/m2 at 50 m where NREL's wind power "
                                f"class 3 begins; classes 1 and 2 are rated poor and marginal."),
        }
    meta = {
        "system": "energy", "data_version": cfg["data_version"], "script": SCRIPT,
        "plan_files": {"districts": cfg["inputs"]["plan_districts"], "freed_land": cfg["inputs"]["plan_freed_land"],
                       "freed_cells": len(freed), "housing_cells": len(housing)},
        "demand": dem, "rooftop_pv": roof, "ground_pv": ground, "wind": wnd,
        "grid": {"substations": len(ss_feats), "substations_in_zone": sum(1 for f in ss_feats if f["properties"]["in_zone"]),
                 "replacements": len(repl_feats), "power_lines": lines, "power_plants_in_city": n_plants},
        "totals": totals, "receipts": rc, "districts": dist, "load_profile": prof,
        "register": register_values(cfg, dem, roof, ground, wnd, ss_feats, lines, totals, rc, dist, prof),
        "wind_decision": wind_decision,
        "limits": [
            "Other electricity (Valencia's 2020 use per resident) contains today's cooling of homes and other buildings, "
            "which the cooling demand counts again; no source used here gives today's cooling electricity, so the total "
            "errs high by that amount.",
            "The cooling peak takes the record 46.8 C with every m2 cooled at once (no diversity), an upper bound.",
            "The winter-evening peak of other load and the summer cooling peak are added (errs high).",
            "Solar and internal gains enter only through the 18 C base temperature of the degree days.",
            "Wind speeds at 100 m are used for a 110 m hub (errs low).",
            "Edge cells use the find_place preview boundary to estimate their inside share. For ground solar, "
            "read_sites can still reject a site for boundary disagreement or hazard exposure.",
            "Power lines are tested against the 100 m zone grid, not with read_sites.",
            "District balances give each district the city's other electricity per resident, which includes shops, "
            "offices and industry, so a residential district's demand errs high; rooftop solar counts only today's "
            "buildings, so new homes add no roofs (errs low).",
            "The load after sunset follows the national curve of Red Electrica on 10 August 2023 (peninsula and "
            "islands), scaled to each district's design peak; Valencia's own curve is not available here.",
        ],
        "sources": {k: v for k, v in cfg["inputs"].items()},
    }
    repl_ok = [f["properties"] for f in repl_feats if f["properties"].get("verified")]
    repl_receipts = sorted({p_["receipt"] for p_ in repl_ok})
    meta["register"]["substations_replaced_outside_zones_count"] = len(repl_ok)
    write_json(OUT_META, meta)
    write_json(OUT_NUMBERS, numbers(cfg, meta["register"], ss_feats, wnd, verified_receipts,
                                      wind_decision["receipt"] if wind_decision and wind_decision.get("verified") else None,
                                      repl_receipts, ground["receipt_ids"]))
    write_requests(feats, receipts)
    if "--requests" in sys.argv:
        write_json(Path(sys.argv[sys.argv.index("--requests") + 1]), receipt_requests(feats))
    print(json.dumps({"demand": dem, "rooftop": roof, "ground": ground, "wind": wnd, "lines": lines,
                      "substations_in_zone": meta["grid"]["substations_in_zone"], "totals": totals, "receipts": rc,
                      "districts": dist, "load_profile": prof}, indent=1))
    return 0


def write_requests(feats: list, receipts: dict) -> None:
    """requests/energy.md: the read_sites calls the wind checks still need, and what else lacks a receipt."""
    wind_calls = [c for c in receipt_requests(feats) if c["kind"] in ("wind_cell", "wind_turbine")]
    open_kinds: dict = {}
    for f in feats:
        p = f["properties"]
        if p["kind"] in ("power_line_today", "wind_cell", "wind_turbine", "district_balance") or p.get("receipt"):
            continue
        open_kinds[p["kind"]] = open_kinds.get(p["kind"], 0) + 1
    parts = ["# Toolkit-Anfragen: Strom", "",
             f"Erzeugt von `{CMD}`. Bitte über Johannes' Konto ausführen; die call_ids landen in "
             "`data/calllog.jsonl`. Danach das Modul neu laufen lassen, es hängt die Belege selbst an.", ""]
    if wind_calls:
        for call in wind_calls:
            ids = [s["id"] for s in call["sites"]]
            parts += [f"## 1. read_sites: Windprüfung {', '.join(ids)}", ""]
            for s in call["sites"]:
                # the call log may hold a call twice; name each earlier receipt once
                old = {(r["call_id"], geom_key(r["geometry"])): r for r in receipts.get(s["id"], [])
                       if geom_key(r["geometry"]) != geom_key(s["geometry"])}
                lon, lat = s["geometry"]["coordinates"][:2]
                parts.append(f"- {s['id']} liegt jetzt bei {lat}, {lon} (lat, lon).")
                for r in old.values():
                    olon, olat = r["geometry"]["coordinates"][:2]
                    parts.append(f"  Der Beleg {r['call_id']} gilt dem früheren Punkt {olat}, {olon} und passt nicht mehr.")
            parts += ["",
                      "Wozu: Für diesen Standort im aktuellen Wohnungsplan fehlt ein passender Punktbeleg. "
                      "read_sites belegt, dass der Punkt außerhalb jeder gezählten Zone liegt, und liefert "
                      "Windleistung, Windgeschwindigkeit und Landbedeckung.", "",
                      "Argumente:", "", "```json",
                      json.dumps({"boundary_ref": call["boundary_ref"], "layers": call["layers"], "sites": call["sites"]},
                                 indent=1, ensure_ascii=False),
                      "```", ""]
    else:
        parts += ["## 1. read_sites: Windprüfungen", "", "Jede Windprüfung hat einen Beleg.", ""]
    parts += ["## 2. Weitere Standorte ohne Beleg", ""]
    if open_kinds:
        parts.append(", ".join(f"{k}: {v}" for k, v in sorted(open_kinds.items()))
                     + f". Die Argumente schreibt `{CMD} --requests <Datei>` (höchstens 50 Standorte je Aufruf).")
    else:
        parts.append("Keine.")
    OUT_REQUESTS.parent.mkdir(parents=True, exist_ok=True)
    OUT_REQUESTS.write_text("\n".join(parts) + "\n", encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
