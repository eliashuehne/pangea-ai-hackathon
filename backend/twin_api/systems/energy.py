"""Energy system for the Valencia plan: demand, supply sites, grid.

Demand: cooling electricity from the toolkit's cooling degree days
(degree-day method, cited factors in systems/config.json) plus the city's
other electricity per resident; yearly energy and peak load for the hottest
projected case. Supply: rooftop solar on every building outside freed land,
ground solar and wind turbines on the best cells outside every counted zone
and not on green. Grid: substations in a counted zone and a replacement site
for each. Sites carry the numbers that place them; receipts (read_sites
call_ids in data/calllog.jsonl) are attached when they match the geometry.

Inputs: systems/config.json (assumptions, sources, toolkit call_ids), the
grids and feature exports in data/raw, plan/districts.geojson and
plan/freed_land.geojson, data/calllog.jsonl.

Outputs: systems/energy.geojson, systems/energy_meta.json,
data/numbers.d/energy.json; with --requests PATH also the read_sites calls
still needed for receipts (at most 50 sites each).

Usage: uv run python -m twin_api.systems.energy (from backend/) [--plan DIR] [--requests PATH]
Standard library only.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

from .common import (  # noqa: E402
    ROOT, Grid, call_response, cells_to_multipolygon, distance_m, geom_centroid, geom_key,
    get_path, inside_fractions, load_config, percentile, plan_cells, polygon_area_m2,
    read_sites_receipts, write_json,
)

OUT_GEOJSON = ROOT / "systems" / "energy.geojson"
OUT_META = ROOT / "systems" / "energy_meta.json"
OUT_NUMBERS = ROOT / "data" / "numbers.d" / "energy.json"
SCRIPT = "backend/twin_api/systems/energy.py"
COUNTED = ["flood_river", "flood_coast", "liquefaction", "landslide", "wildfire"]
ZONE_LAYERS = ["flood_river", "flood_coast", "liquefaction", "landslide", "wildfire"]


# ---------------------------------------------------------------- demand

def demand(cfg: dict, city: dict) -> dict:
    d = cfg["demand"]
    n_res = cfg["inputs"]["check_city"]["population"]
    cdd = get_path(city, d["cooling_degree_days"]["path"])
    cdd_mean = get_path(city, "payload.sites[0].values.cooling_degree_days.mean")
    hot_days = get_path(city, d["cooling_peak"]["hot_days_path"])
    a = d["floor_area_m2_per_resident"]["value"]
    u = d["envelope_u_w_per_m2k"]["value"]
    env = d["envelope_area_per_floor_area"]["value"]
    seer = d["seer"]["value"]
    floor_m2 = n_res * a
    ua_w_k = floor_m2 * u * env
    cool_heat_kwh = ua_w_k * cdd * 24 / 1000
    cool_el_kwh = cool_heat_kwh / seer
    oe = d["other_electricity"]
    other_kwh_per_res = oe["city_electricity_gwh"] * 1e6 / oe["city_population"]
    other_kwh = n_res * other_kwh_per_res
    pk = d["peak"]
    peak_ratio = pk["peak_mw"] / (pk["demand_gwh"] * 1000 / pk["hours"])
    other_peak_mw = other_kwh / 1000 / 8760 * peak_ratio
    cp = d["cooling_peak"]
    dt = cp["design_temperature_c"] - cp["base_temperature_c"]
    cool_peak_mw = ua_w_k * dt / cp["eer"]["value"] / 1e6
    total_kwh = cool_el_kwh + other_kwh
    return {
        "residents": n_res,
        "cooling_degree_days": round(cdd, 2),
        "cooling_degree_days_city_mean": round(cdd_mean, 2),
        "hot_days_max": round(hot_days, 2),
        "floor_area_m2": round(floor_m2),
        "ua_mw_per_k": round(ua_w_k / 1e6, 3),
        "cooling_heat_gwh": round(cool_heat_kwh / 1e6, 1),
        "cooling_electricity_gwh": round(cool_el_kwh / 1e6, 1),
        "cooling_kwh_per_resident": round(cool_el_kwh / n_res, 1),
        "other_kwh_per_resident": round(other_kwh_per_res, 1),
        "other_electricity_gwh": round(other_kwh / 1e6, 1),
        "total_gwh": round(total_kwh / 1e6, 1),
        "peak_ratio": round(peak_ratio, 4),
        "peak_other_mw": round(other_peak_mw, 1),
        "peak_cooling_mw": round(cool_peak_mw, 1),
        "peak_total_mw": round(other_peak_mw + cool_peak_mw, 1),
        "design_delta_k": dt,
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
    feats = []
    for (br, bc), b in sorted(blocks.items()):
        pv_mean = b["pv_kwp"] / b["kwp"] if b["kwp"] else 0.0
        pvs = [grid.v("solar_pvout", i) for i in b["cells"]]
        fid = f"RS-{br:02d}-{bc:02d}"
        ranked = sorted(b["cell_kwp"], key=lambda i: -b["cell_kwp"][i])[:5]
        main = ranked[0]
        mx, my = grid.center(main)
        cands = [{"type": "Point", "coordinates": [round(grid.center(i)[0], 6), round(grid.center(i)[1], 6)]} for i in ranked]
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
    return feats, stats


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


def ground_solar(cfg: dict, grid: Grid, frac: list, freed: set, housing: set) -> tuple:
    g = cfg["supply"]["ground"]
    rules = g["rules"]
    days = cfg["supply"]["pvout"]["days_per_year"]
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
        if grid.v("population", i) > rules["max_residents_per_cell"]:
            continue
        if grid.v("solar_pvout", i) < pv_min:
            below_pv += 1
            continue
        cands.add(i)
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
    for k, (mwh, comp, bare, paved, kwp, pv_mean) in enumerate(sites, 1):
        fid = f"GS-{k:02d}"
        area = sum(grid.cell_area(i) for i in comp)
        green = sum(grid.green_share(i) * grid.cell_area(i) for i in comp) / area
        pv_rank = 100 * sum(1 for v in pv_all if v <= pv_mean) / len(pv_all)
        what = "bare land" if paved < bare else ("paved yards under solar canopies" if bare < 0.1 * paved else "bare land and paved yards")
        feats.append({
            "type": "Feature", "id": fid,
            "geometry": cells_to_multipolygon(grid, comp),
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
        lon, lat = grid.center(i)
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
                x, y = grid.center(j)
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
        lon, lat = grid.center(i)
        if all(distance_m(lon, lat, *grid.center(j)) >= spacing for _, j, _ in chosen):
            chosen.append((p, i, near))
        if len(chosen) >= rules["max_turbines"]:
            break
    pw_all = [grid.v("wind_power_100m", i) for i in range(grid.n) if grid.valid[i]]
    feats = []
    for k, (p, i, near) in enumerate(chosen, 1):
        v = grid.v("wind_speed_100m", i)
        a = turbine_aep(cfg, v, p)
        lon, lat = grid.center(i)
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
            lon, lat = grid.center(i)
            d_home = min((distance_m(lon, lat, *grid.center(j)) for j in housing), default=None)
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
        d_home = min((distance_m(lon, lat, *grid.center(j)) for j in housing), default=None)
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
            x, y = grid.center(j)
            dist = distance_m(lon, lat, x, y)
            if best is None or dist < best[0]:
                best = (dist, j)
        if best is None:
            continue
        dist, j = best
        x, y = grid.center(j)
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


# ---------------------------------------------------------------- receipts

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
    "hot_days.max_days": "Days a year above 35 C in Valencia in 2041-2060 at most; the cooling peak is sized for a 35 C day.",
    "solar.pvout_max_kwh_per_kwp_day": "Solar yield of Valencia's sunniest cell per installed kWp and day (Global Solar Atlas).",
    "wind.power_max_w_m2": "Wind power density at 100 m in Valencia's windiest cell (Global Wind Atlas).",
    "formula.hours_per_degree_day": "Hours per degree day in the degree-day method: yearly cooling heat equals UA times cooling degree days times this factor.",
    "homes.floor_area_per_resident_m2": "Useful floor area of home per resident in Valencia (city indicator 02102360, 2020).",
    "envelope.u_w_per_m2k": "Heat transfer through a home's envelope per m2 and kelvin, at the Spanish code limit for renovations in climate zone B.",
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
    "homes.floor_area_km2": "Floor area of all homes to cool: residents times floor area per resident.",
    "cooling.heat_gwh": "Heat that air conditioning removes from all homes in the hottest projected year.",
    "cooling.electricity_gwh": "Electricity for cooling all homes in the hottest projected year.",
    "other.electricity_gwh": "Electricity for everything except the new cooling demand, at Valencia's 2020 use per resident.",
    "demand.total_gwh": "Valencia's yearly electricity demand in the hottest projected case: cooling plus all other uses.",
    "peak.cooling_mw": "Electric load of cooling on a 35 C day.",
    "peak.total_mw": "Peak load the grid is sized for: other load at the Spanish peak-to-average ratio plus the cooling peak.",
    "rooftop.buildings_count": "Buildings that get rooftop solar: outside the freed land and outside every counted hazard zone.",
    "rooftop.capacity_mwp": "Installed rooftop solar power on those buildings.",
    "rooftop.yield_gwh": "Yearly rooftop solar yield at the solar yield of each building's cell.",
    "ground.capacity_mwp": "Installed ground solar power on bare land and paved yards outside every counted zone.",
    "ground.yield_gwh": "Yearly ground solar yield.",
    "wind.turbines_count": "Wind turbines that fit on safe land that is not green and away from homes.",
    "wind_cell_01.turbine_gwh": "Yearly yield one 3.4 MW turbine would have on Valencia's windiest safe cell, which is green land and therefore not used.",
    "wind_cell_02.turbine_gwh": "Yearly yield one 3.4 MW turbine would have on the windiest safe cell that is not green, which lies too close to plan homes and is therefore not used.",
    "local.supply_gwh": "Yearly electricity from sun and wind inside the city.",
    "local.cover_pct": "Share of the yearly demand that sun and wind inside the city cover; the grid brings the rest.",
    "substations.count": "Substations the toolkit lists in Valencia.",
    "substations.in_zone_count": "Substations that stand in a counted hazard zone at their point; each gets a replacement site on safe ground.",
    "sites.verified_count": "New energy sites with a read_sites receipt showing zone share 0 for every counted hazard.",
}

def register_values(cfg, dem, roof, ground, wnd, ss, totals, rc) -> dict:
    """Values the register reads from systems/energy_meta.json (path register.<key>)."""
    checks = {c["id"]: c for c in wnd.get("checks", [])}
    return {
        "floor_area_km2": round(dem["floor_area_m2"] / 1e6, 2),
        "cooling_heat_gwh": dem["cooling_heat_gwh"],
        "cooling_electricity_gwh": dem["cooling_electricity_gwh"],
        "cooling_per_resident_kwh": dem["cooling_kwh_per_resident"],
        "other_per_resident_kwh": dem["other_kwh_per_resident"],
        "other_electricity_gwh": dem["other_electricity_gwh"],
        "demand_total_gwh": dem["total_gwh"],
        "peak_other_mw": dem["peak_other_mw"],
        "peak_cooling_mw": dem["peak_cooling_mw"],
        "peak_total_mw": dem["peak_total_mw"],
        "rooftop_buildings_count": roof["buildings_with_pv"],
        "rooftop_footprint_km2": round(roof["footprint_m2_with_pv"] / 1e6, 2),
        "rooftop_capacity_mwp": round(roof["kwp"] / 1000, 1),
        "rooftop_yield_gwh": round(roof["mwh_per_year"] / 1000, 1),
        "ground_sites_count": ground["sites"],
        "ground_area_ha": round(ground["panel_area_m2"] / 1e4, 2),
        "ground_capacity_mwp": round(ground["kwp"] / 1000, 2),
        "ground_yield_gwh": round(ground["mwh_per_year"] / 1000, 2),
        "wind_turbines_count": wnd["turbines"],
        "wind_cell_01_gwh": round(checks["WC-01"]["aep_mwh"] / 1000, 2) if "WC-01" in checks else None,
        "wind_cell_02_gwh": round(checks["WC-02"]["aep_mwh"] / 1000, 2) if "WC-02" in checks else None,
        "local_supply_gwh": totals["supply_gwh"],
        "local_cover_pct": totals["coverage_pct"],
        "grid_import_gwh": totals["grid_import_gwh"],
        "substations_count": len(ss),
        "substations_in_zone_count": sum(1 for f in ss if f["properties"]["in_zone"]),
        "sites_count": rc["sites"],
        "sites_verified_count": rc["verified"],
    }


def numbers(cfg, reg, ss, wnd) -> dict:
    d, s_, g = cfg["demand"], cfg["supply"], cfg["grid"]
    city = cfg["inputs"]["city_read"]["call_id"]
    inp = cfg["inputs"]
    grids = [inp["grid_people_hazards"]["call_id"], inp["grid_land_energy"]["call_id"]]
    receipts = sorted({f["properties"]["receipt"] for f in ss if f["properties"].get("receipt")})

    def tk(path, rnd):
        return {"kind": "toolkit", "tool": "read_sites", "call_id": city, "path": path, "round": rnd}

    def ext(url, title, step=None):
        o = {"kind": "external", "url": url, "title": title}
        if step:
            o["step"] = step
        return o

    def sc(key, step, inputs, call_ids):
        return {"kind": "script", "script": SCRIPT, "command": CMD, "inputs": inputs, "call_ids": call_ids,
                "step": step, "output": "systems/energy_meta.json", "path": f"register.{key}"}

    def e(eid, value, unit, text, source):
        return {"id": f"valencia.energy.{eid}", "value": value, "unit": unit, "text": text, "source": source,
                "data_version": cfg["data_version"]}

    demand_in = ["systems/config.json", "data/calllog.jsonl"]
    out = [
        e("cooling.degree_days", round(get_path(call_response(city), d["cooling_degree_days"]["path"])), "degree days per year (base 18 C)",
          "The hottest projected cell of Valencia has 1,816 cooling degree days a year in 2041-2060 (SSP5-8.5, 90th percentile of the climate models); the energy system is sized on it.",
          tk(d["cooling_degree_days"]["path"], 0)),
        e("hot_days.max_days", round(get_path(call_response(city), d["cooling_peak"]["hot_days_path"])), "days per year above 35 C",
          "Valencia will see up to 50 days a year above 35 C in 2041-2060, so the cooling peak is sized for a 35 C day.",
          tk(d["cooling_peak"]["hot_days_path"], 0)),
        e("solar.pvout_max_kwh_per_kwp_day", round(get_path(call_response(city), "payload.sites[0].values.solar_pvout.max"), 3), "kWh per kWp per day",
          "Valencia's sunniest cell yields 4.538 kWh per installed kWp a day (Global Solar Atlas).",
          tk("payload.sites[0].values.solar_pvout.max", 3)),
        e("wind.power_max_w_m2", round(get_path(call_response(city), "payload.sites[0].values.wind_power_100m.max"), 1), "W/m2",
          "Valencia's windiest cell has 243 W/m2 of wind power at 100 m (Global Wind Atlas).",
          tk("payload.sites[0].values.wind_power_100m.max", 1)),
        e("formula.hours_per_degree_day", 24, "h per degree day",
          "Cooling heat follows the degree-day method: UA times cooling degree days times 24 hours.",
          ext(d["formula"]["url"], "Heating and Cooling Degree Days (degree-day method, E = UA x sum of dT x dt)", "24 h per day turns degree days into degree hours")),
        e("homes.floor_area_per_resident_m2", d["floor_area_m2_per_resident"]["value"], "m2 per resident",
          "A Valencia resident lives in 39.89 m2 of home on average (city indicator 02102360, 2020).",
          ext(d["floor_area_m2_per_resident"]["url"], "Ajuntament de Valencia, indicator 02102360, useful floor area of main dwellings per resident")),
        e("envelope.u_w_per_m2k", d["envelope_u_w_per_m2k"]["value"], "W per m2 and K",
          "Homes are taken at the Spanish code limit for renovated envelopes in climate zone B: 0.90 W per m2 and K.",
          ext(d["envelope_u_w_per_m2k"]["url"], "CTE DB-HE (2022), Table 3.1.1.b-HE1, Klim, zone B, renovation, V/A >= 4")),
        e("ac.seer", d["seer"]["value"], "ratio",
          "Air conditioners convert electricity to cooling at the EU minimum seasonal efficiency of 4.6.",
          ext(d["seer"]["url"], "Commission Regulation (EU) No 206/2012, Annex I, Table 6")),
        e("ac.eer", d["cooling_peak"]["eer"]["value"], "ratio",
          "At the hottest hour they convert at 3.2, the class A threshold of the EU label.",
          ext(d["cooling_peak"]["eer"]["url"], "Commission Directive 2002/31/EC, Annex IV, Table 1.1")),
        e("city_2020.electricity_gwh", d["other_electricity"]["city_electricity_gwh"], "GWh per year",
          "Valencia used 2,444 GWh of electricity in 2020.",
          ext(d["other_electricity"]["url"], "Ajuntament de Valencia, Recull 2022, Abastecimientos basicos 2020")),
        e("city_2021.residents", d["other_electricity"]["city_population"], "residents",
          "Valencia had 797,665 registered residents on 1 January 2021.",
          ext(d["other_electricity"]["url"], "Ajuntament de Valencia, Recull 2022, Poblacion a 1/1/2021")),
        e("spain_grid.peak_mw", d["peak"]["peak_mw"], "MW",
          "Spain's peninsular grid peaked at 38,272 MW in 2024.",
          ext(d["peak"]["peak_url"], "Red Electrica, year-end press release 2024")),
        e("spain_grid.demand_gwh", d["peak"]["demand_gwh"], "GWh per year",
          "Spain's peninsular grid delivered 231,808 GWh in 2024.",
          ext(d["peak"]["demand_url"], "Red Electrica, demand press release January 2025")),
        e("spain_grid.peak_to_average", round(d["peak"]["peak_mw"] / (d["peak"]["demand_gwh"] * 1000 / d["peak"]["hours"]), 4), "ratio",
          "The Spanish grid's peak is 1.45 times its average load.",
          {"kind": "calc", "expr": "a / (b * 1000 / 8784)", "inputs": {"a": "valencia.energy.spain_grid.peak_mw", "b": "valencia.energy.spain_grid.demand_gwh"}}),
        e("spain_grid.renewable_pct", g["spain_mix_2024"]["renewable_share_pct"], "%",
          "Power from the grid was 56.8 % renewable in 2024, with wind the largest source at 23.2 %.",
          ext(g["spain_mix_2024"]["url"], "Red Electrica, press release on the Informe del sistema electrico espanol 2024")),
        e("rooftop.usable_share", s_["rooftop"]["usable_share_of_footprint"], "share of footprint",
          "0.294 of each roof carries panels: half of roofs suit PV, and 60 % of that is left after spacing and walkways.",
          ext(s_["rooftop"]["url"], "Bodis et al. 2019, Renewable and Sustainable Energy Reviews 114, 109309, section 2.1", "0.49 x 0.60")),
        e("rooftop.kwp_per_m2", s_["rooftop"]["kwp_per_m2"], "kWp per m2",
          "Panels deliver 0.20 kWp per m2, below the 22 % efficiency of today's commercial modules.",
          ext(s_["rooftop"]["kwp_per_m2_url"], "Fraunhofer ISE, Photovoltaics Report")),
        e("ground.kwp_per_m2", s_["ground"]["kwp_per_m2_land"], "kWp per m2 of land",
          "Ground solar packs 0.0865 kWp per m2 of land, the 2019 median of fixed-tilt plants.",
          ext(s_["ground"]["url"], "Bolinger and Bolinger 2022, Land Requirements for Utility-Scale PV", "0.35 MWdc per acre / 4,046.86 m2")),
        e("homes.floor_area_km2", reg["floor_area_km2"], "km2",
          f"860,025 residents x 39.89 m2 = {reg['floor_area_km2']} km2 of homes to cool.",
          sc("floor_area_km2", "residents (check_city 9924905561477caa) x floor area per resident", demand_in, [city, "9924905561477caa"])),
        e("cooling.heat_gwh", reg["cooling_heat_gwh"], "GWh per year",
          f"Cooling every home through the hottest projected year takes {reg['cooling_heat_gwh']:,.0f} GWh of heat removal.",
          sc("cooling_heat_gwh", "floor area x 0.90 W/m2K x 1,816.37 degree days x 24 h", demand_in, [city])),
        e("cooling.electricity_gwh", reg["cooling_electricity_gwh"], "GWh per year",
          f"That heat costs {reg['cooling_electricity_gwh']:,.0f} GWh of electricity a year ({reg['cooling_per_resident_kwh']:.0f} kWh per resident).",
          sc("cooling_electricity_gwh", "cooling heat / SEER 4.6", demand_in, [city])),
        e("other.electricity_gwh", reg["other_electricity_gwh"], "GWh per year",
          f"All other electricity: {reg['other_per_resident_kwh']:,.0f} kWh per resident, as Valencia used in 2020, = {reg['other_electricity_gwh']:,.0f} GWh.",
          sc("other_electricity_gwh", "2,444.31 GWh / 797,665 residents x 860,025 residents", demand_in, ["9924905561477caa"])),
        e("demand.total_gwh", reg["demand_total_gwh"], "GWh per year",
          f"Valencia's yearly electricity demand in the hottest projected case: {reg['demand_total_gwh']:,.0f} GWh.",
          sc("demand_total_gwh", "cooling electricity + other electricity", demand_in, [city, "9924905561477caa"])),
        e("peak.cooling_mw", reg["peak_cooling_mw"], "MW",
          f"Cooling peak on a 35 C day: {reg['peak_cooling_mw']:.0f} MW.",
          sc("peak_cooling_mw", "floor area x 0.90 W/m2K x (35 C - 18 C) / EER 3.2", demand_in, [city])),
        e("peak.total_mw", reg["peak_total_mw"], "MW",
          f"The grid is sized for {reg['peak_total_mw']:.0f} MW: {reg['peak_other_mw']:.0f} MW of other load at the Spanish peak-to-average ratio plus {reg['peak_cooling_mw']:.0f} MW of cooling.",
          sc("peak_total_mw", "other electricity / 8,760 h x peak-to-average ratio + cooling peak", demand_in, [city, "9924905561477caa"])),
        e("rooftop.buildings_count", reg["rooftop_buildings_count"], "buildings",
          f"Rooftop solar goes on {reg['rooftop_buildings_count']:,} buildings outside the freed land and the hazard zones.",
          sc("rooftop_buildings_count", "buildings whose centre lies in a cell outside every counted zone and outside freed land",
             [inp["buildings"]["path"], cfg["inputs"]["plan_freed_land"]], [inp["buildings"]["call_id"]] + grids)),
        e("rooftop.capacity_mwp", reg["rooftop_capacity_mwp"], "MWp",
          f"{reg['rooftop_footprint_km2']} km2 of roofs x 0.294 x 0.20 kWp per m2 = {reg['rooftop_capacity_mwp']:,.0f} MWp.",
          sc("rooftop_capacity_mwp", "footprint area x usable share x kWp per m2", [inp["buildings"]["path"]], [inp["buildings"]["call_id"]] + grids)),
        e("rooftop.yield_gwh", reg["rooftop_yield_gwh"], "GWh per year",
          f"Rooftop solar yields {reg['rooftop_yield_gwh']:,.0f} GWh a year at each building's solar yield.",
          sc("rooftop_yield_gwh", "sum over buildings of kWp x solar_pvout x 365.25", [inp["buildings"]["path"], inp["grid_land_energy"]["path"]], [inp["buildings"]["call_id"]] + grids)),
        e("ground.capacity_mwp", reg["ground_capacity_mwp"], "MWp",
          f"Ground solar on {reg['ground_sites_count']} sites of bare land and paved yards outside every zone: {reg['ground_area_ha']} ha, {reg['ground_capacity_mwp']} MWp.",
          sc("ground_capacity_mwp", "open (bare or paved) area of eligible cells x 0.0865 kWp per m2", [inp["grid_land_energy"]["path"], inp["grid_people_hazards"]["path"]], grids)),
        e("ground.yield_gwh", reg["ground_yield_gwh"], "GWh per year",
          f"Ground solar yields {reg['ground_yield_gwh']} GWh a year.",
          sc("ground_yield_gwh", "kWp x solar_pvout x 365.25 per site", [inp["grid_land_energy"]["path"]], grids)),
        e("wind.turbines_count", reg["wind_turbines_count"], "turbines",
          ("No wind turbine fits: every safe cell is either green or close to homes, so the plan takes wind power from the grid."
           if not reg["wind_turbines_count"] else f"{reg['wind_turbines_count']} wind turbines fit on safe, non-green land away from homes."),
          sc("wind_turbines_count", "cells outside every zone, not green, nobody living there, no plan homes and at most 50 residents within 300 m",
             [inp["grid_land_energy"]["path"], inp["grid_people_hazards"]["path"]], grids)),
    ]
    for k, c in enumerate(wnd.get("checks", []), 1):
        key = f"wind_cell_{k:02d}_gwh"
        out.append(e(f"wind_cell_{k:02d}.turbine_gwh", reg[key], "GWh per year",
                     f"The {c['label']} has {c['wind_power_w_m2']:.0f} W/m2 at 100 m; one 3.4 MW turbine there would make {c['aep_mwh'] / 1000:.1f} GWh a year. Not built: {c['reason_not_built']}.",
                     sc(key, "Weibull k from wind_power_100m and wind_speed_100m (air 1.225 kg/m3), IEA 3.4 MW 130 m power curve, 8,760 h",
                        [inp["grid_land_energy"]["path"], inp["grid_ghi_wind_speed"]["path"]], grids + [inp["grid_ghi_wind_speed"]["call_id"]])))
    out += [
        e("local.supply_gwh", reg["local_supply_gwh"], "GWh per year",
          f"Sun and wind inside the city deliver {reg['local_supply_gwh']:,.0f} GWh a year.",
          sc("local_supply_gwh", "rooftop + ground solar + wind", ["systems/energy.geojson"], grids)),
        e("local.cover_pct", reg["local_cover_pct"], "%",
          f"Local sun and wind cover {reg['local_cover_pct']:.0f} % of the yearly demand; the grid brings the rest.",
          sc("local_cover_pct", "local supply / yearly demand x 100", ["systems/energy.geojson"], grids + [city])),
        e("substations.count", reg["substations_count"], "substations",
          f"The toolkit lists {reg['substations_count']} substations in Valencia.",
          sc("substations_count", "features in the substations export", [inp["substations"]["path"]], [inp["substations"]["call_id"]])),
        e("substations.in_zone_count", reg["substations_in_zone_count"], "substations",
          f"{reg['substations_in_zone_count']} of {reg['substations_count']} substations stand in a counted hazard zone; each gets a replacement site on safe ground.",
          sc("substations_in_zone_count", "read_sites zone_share above 0 at each substation point", [inp["substations"]["path"], "data/calllog.jsonl"], [inp["substations"]["call_id"]] + receipts)),
        e("sites.verified_count", reg["sites_verified_count"], "sites",
          f"{reg['sites_verified_count']} of {reg['sites_count']} new energy sites carry a read_sites receipt with zone share 0 for every counted hazard.",
          sc("sites_verified_count", "match each site's geometry to a read_sites call and check zone_share", ["data/calllog.jsonl"], grids)),
    ]
    for n in out:
        n["text"] = TEXTS.get(n["id"].replace("valencia.energy.", ""), n["text"])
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

    dem = demand(cfg, city)
    roof_feats, roof = rooftop(cfg, grid, freed, rejected_roof_cells(grid, receipts))
    ground_feats, ground = ground_solar(cfg, grid, frac, freed, housing)
    wind_feats, wnd = wind(cfg, grid, frac, freed, housing)
    ss_feats, repl_feats = substations(cfg, grid, frac, freed, housing, receipts)

    feats = roof_feats + ground_feats + wind_feats + ss_feats + repl_feats
    inp = cfg["inputs"]
    grids = [inp["grid_people_hazards"]["call_id"], inp["grid_land_energy"]["call_id"]]
    call_ids = {
        "rooftop_pv": [inp["buildings"]["call_id"]] + grids,
        "ground_pv": grids + [inp["grid_ghi_wind_speed"]["call_id"]],
        "wind_cell": grids + [inp["grid_ghi_wind_speed"]["call_id"]],
        "substation_today": [inp["substations"]["call_id"]] + grids,
        "substation_new": [inp["substations"]["call_id"]] + grids,
    }
    for f in feats:
        f["properties"]["system"] = "energy"
        f["properties"]["call_ids"] = call_ids[f["properties"]["kind"]]
    rc = attach_receipts(feats, receipts)
    supply_mwh = roof["mwh_per_year"] + ground["mwh_per_year"] + wnd["mwh_per_year"]
    totals = {
        "supply_gwh": round(supply_mwh / 1000, 1),
        "coverage_pct": round(100 * supply_mwh / 1000 / dem["total_gwh"], 1),
        "solar_mwp": round((roof["kwp"] + ground["kwp"]) / 1000, 1),
        "grid_import_gwh": round(dem["total_gwh"] - supply_mwh / 1000, 1),
    }
    with open(ROOT / cfg["inputs"]["power_lines"]["path"], encoding="utf-8") as fh:
        n_lines = len(json.load(fh)["features"])
    with open(ROOT / cfg["inputs"]["power_plants"]["path"], encoding="utf-8") as fh:
        n_plants = len(json.load(fh)["features"])

    gj = {"type": "FeatureCollection", "name": "valencia_energy_system",
          "plan": "Energy sites for the Valencia plan; numbers per site, receipts from read_sites",
          "features": feats}
    write_json(OUT_GEOJSON, gj)
    meta = {
        "system": "energy", "data_version": cfg["data_version"], "script": SCRIPT,
        "plan_files": {"districts": cfg["inputs"]["plan_districts"], "freed_land": cfg["inputs"]["plan_freed_land"],
                       "freed_cells": len(freed), "housing_cells": len(housing)},
        "demand": dem, "rooftop_pv": roof, "ground_pv": ground, "wind": wnd,
        "grid": {"substations": len(ss_feats), "substations_in_zone": sum(1 for f in ss_feats if f["properties"]["in_zone"]),
                 "replacements": len(repl_feats), "power_lines": n_lines, "power_plants_in_city": n_plants},
        "totals": totals, "receipts": rc,
        "register": register_values(cfg, dem, roof, ground, wnd, ss_feats, totals, rc),
        "limits": [
            "Ventilation heat is not in the cooling demand; the envelope area equals the floor area (own assumption).",
            "Other electricity includes today's cooling, so cooling is partly counted twice (errs high).",
            "The winter-evening peak of other load and the summer cooling peak are added (errs high).",
            "Wind speeds at 100 m are used for a 110 m hub (errs low).",
            "Edge cells use the find_place preview boundary to estimate their inside share; sites use interior cells only.",
            "Non-residential floor area is not in the cooling formula; its cooling sits in the other electricity at today's level.",
        ],
        "sources": {k: v for k, v in cfg["inputs"].items()},
    }
    write_json(OUT_META, meta)
    write_json(OUT_NUMBERS, numbers(cfg, meta["register"], ss_feats, wnd))
    if "--requests" in sys.argv:
        write_json(Path(sys.argv[sys.argv.index("--requests") + 1]), receipt_requests(feats))
    print(json.dumps({"demand": dem, "rooftop": roof, "ground": ground, "wind": wnd,
                      "substations_in_zone": meta["grid"]["substations_in_zone"], "totals": totals, "receipts": rc}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
