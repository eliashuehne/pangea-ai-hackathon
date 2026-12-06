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

from ..register_entries import to_register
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
                "id": fid, "kind": "rooftop_solar",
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
                "id": fid, "kind": "ground_solar", "cells": len(comp),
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
                    "id": fid, "kind": "wind_check", "built": False, "label": label,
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
            "id": sid, "kind": "substation_existing", "name": f["properties"].get("name"),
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
                "id": rid, "kind": "substation_replacement", "replaces": sid, "voltage": props["voltage"],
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
        if p["kind"] == "substation_existing":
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
        "rooftop_solar": ["solar_pvout", "built_surface", "population"] + ZONE_LAYERS,
        "ground_solar": ["solar_pvout", "solar_ghi", "land_cover", "population"] + ZONE_LAYERS,
        "wind_turbine": ["wind_power_100m", "wind_speed_100m", "land_cover", "population"] + ZONE_LAYERS,
        "wind_check": ["wind_power_100m", "wind_speed_100m", "land_cover", "population"] + ZONE_LAYERS,
        "substation_existing": ZONE_LAYERS + ["distance_to:power_lines"],
        "substation_replacement": ["land_cover", "distance_to:power_lines", "distance_to:substations"] + ZONE_LAYERS,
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

def entry(eid, value, unit, text, source):
    return {"id": eid, "value": value, "unit": unit, "text": text, "source": source, "data_version": "2026-12-02b"}


def numbers(cfg, dem, roof, ground, wnd, ss, repl, totals, receipts_count) -> list:
    city = cfg["inputs"]["city_read"]["call_id"]
    d = cfg["demand"]
    inputs_demand = [city, "systems/config.json"]
    step = lambda s: {"script": SCRIPT, "inputs": inputs_demand, "step": s}  # noqa: E731
    in_zone = [f for f in ss if f["properties"]["in_zone"]]
    out = [
        entry("energy.cooling_degree_days_design", dem["cooling_degree_days"], "degree days per year (base 18 C)",
              "The hottest projected cell of Valencia has 1,816 cooling degree days a year in 2041-2060 (SSP5-8.5, 90th percentile of the climate models); the energy system is sized on it.",
              {"call_id": city, "path": d["cooling_degree_days"]["path"]}),
        entry("energy.hot_days_max", dem["hot_days_max"], "days per year above 35 C",
              f"Valencia will see up to {dem['hot_days_max']:.0f} days a year above 35 C in 2041-2060, so the cooling peak is sized for a 35 C day.",
              {"call_id": city, "path": d["cooling_peak"]["hot_days_path"]}),
        entry("energy.floor_area_m2", dem["floor_area_m2"], "m2",
              f"{dem['residents']:,} residents x {d['floor_area_m2_per_resident']['value']} m2 of home each = {dem['floor_area_m2'] / 1e6:.1f} million m2 to cool.",
              step("residents (check_city 9924905561477caa) x floor area per resident (Ajuntament de Valencia indicator 02102360)")),
        entry("energy.cooling_electricity_gwh", dem["cooling_electricity_gwh"], "GWh per year",
              f"Cooling every home through the hottest projected year takes {dem['cooling_electricity_gwh']:,.0f} GWh of electricity ({dem['cooling_kwh_per_resident']:.0f} kWh per resident).",
              step("floor area x envelope U 0.90 W/m2K (CTE DB-HE Table 3.1.1.b-HE1) x 1,816 degree days x 24 h / SEER 4.6 (Regulation (EU) 206/2012)")),
        entry("energy.other_electricity_gwh", dem["other_electricity_gwh"], "GWh per year",
              f"All other electricity: {dem['other_kwh_per_resident']:,.0f} kWh per resident, as Valencia used in 2020, x {dem['residents']:,} residents = {dem['other_electricity_gwh']:,.0f} GWh.",
              step("2,444.31 GWh / 797,665 residents (Ajuntament de Valencia, Recull 2022) x residents")),
        entry("energy.demand_total_gwh", dem["total_gwh"], "GWh per year",
              f"Valencia's yearly electricity demand in the hottest projected case: {dem['total_gwh']:,.0f} GWh.",
              step("cooling electricity + other electricity")),
        entry("energy.peak_cooling_mw", dem["peak_cooling_mw"], "MW",
              f"Cooling peak on a 35 C day: {dem['peak_cooling_mw']:.0f} MW.",
              step("UA (floor area x 0.90 W/m2K) x (35 C - 18 C) / EER 3.2 (Directive 2002/31/EC, class A)")),
        entry("energy.peak_total_mw", dem["peak_total_mw"], "MW",
              f"The grid is sized for {dem['peak_total_mw']:.0f} MW: {dem['peak_other_mw']:.0f} MW of other load at the Spanish peak-to-average ratio of {dem['peak_ratio']:.2f} plus {dem['peak_cooling_mw']:.0f} MW of cooling.",
              step("other electricity / 8,760 h x (38,272 MW / (231,808 GWh / 8,784 h), Red Electrica 2024) + cooling peak")),
        entry("energy.rooftop_buildings", roof["buildings_with_pv"], "buildings",
              f"Rooftop solar goes on {roof['buildings_with_pv']:,} buildings outside the freed land and the hazard zones.",
              {"script": SCRIPT, "inputs": [cfg["inputs"]["buildings"]["call_id"], "plan/freed_land.geojson", cfg["inputs"]["grid_people_hazards"]["call_id"]],
               "step": "count buildings whose centroid lies in a cell outside every counted zone and outside freed land"}),
        entry("energy.rooftop_mwp", round(roof["kwp"] / 1000, 1), "MWp",
              f"{roof['footprint_m2_with_pv'] / 1e6:.2f} km2 of roofs x 0.294 usable x 0.20 kWp per m2 = {roof['kwp'] / 1000:,.0f} MWp of rooftop solar.",
              {"script": SCRIPT, "inputs": [cfg["inputs"]["buildings"]["call_id"], "systems/config.json"],
               "step": "footprint area x 0.294 (Bodis et al. 2019) x 0.20 kWp/m2"}),
        entry("energy.rooftop_gwh", round(roof["mwh_per_year"] / 1000, 1), "GWh per year",
              f"Rooftop solar yields {roof['mwh_per_year'] / 1000:,.0f} GWh a year at the toolkit's solar yield of each building's cell.",
              {"script": SCRIPT, "inputs": [cfg["inputs"]["buildings"]["call_id"], cfg["inputs"]["grid_land_energy"]["call_id"]],
               "step": "sum over buildings of kWp x solar_pvout (kWh per kWp per day) x 365.25"}),
        entry("energy.ground_solar_mwp", round(ground["kwp"] / 1000, 2), "MWp",
              f"Ground solar on {ground['sites']} sites of bare land outside every zone: {ground['panel_area_m2'] / 1e4:.1f} ha, {ground['kwp'] / 1000:.1f} MWp.",
              {"script": SCRIPT, "inputs": [cfg["inputs"]["grid_land_energy"]["call_id"], cfg["inputs"]["grid_people_hazards"]["call_id"]],
               "step": "bare area of eligible cells x 0.0865 kWp per m2 of land (Bolinger and Bolinger 2022)"}),
        entry("energy.ground_solar_gwh", round(ground["mwh_per_year"] / 1000, 2), "GWh per year",
              f"Ground solar yields {ground['mwh_per_year'] / 1000:.1f} GWh a year.",
              {"script": SCRIPT, "inputs": [cfg["inputs"]["grid_land_energy"]["call_id"]],
               "step": "kWp x solar_pvout x 365.25 per site"}),
        entry("energy.wind_best_power_w_m2", round(wnd["best_cell_city"]["wind_power_w_m2"], 1), "W/m2",
              f"Valencia's windiest cell has {wnd['best_cell_city']['wind_power_w_m2']:.0f} W/m2 of wind power at 100 m ({wnd['best_cell_city']['wind_speed_ms']:.2f} m/s); a 3.4 MW turbine there would run at a capacity factor of {100 * wnd['best_cell_city']['capacity_factor']:.0f} %.",
              {"call_id": city, "path": "payload.sites[0].values.wind_power_100m.max"}),
        entry("energy.wind_turbines", wnd["turbines"], "turbines",
              (f"{wnd['turbines']} wind turbines fit on safe, non-green land away from homes; together {wnd['mw']:.1f} MW and {wnd['mwh_per_year'] / 1000:.1f} GWh a year."
               if wnd["turbines"] else
               "No wind turbine fits: every safe cell is either green or close to homes, so the plan takes wind power from the grid."),
              {"script": SCRIPT, "inputs": [cfg["inputs"]["grid_land_energy"]["call_id"], cfg["inputs"]["grid_people_hazards"]["call_id"], "systems/config.json"],
               "step": "cells outside every counted zone, not green, nobody living there, at most 50 residents and no plan homes within 300 m, 5 rotor diameters apart"}),
    ]
    for c in wnd.get("checks", []):
        out.append(entry(f"energy.wind_check_{c['id'].lower().replace('-', '_')}_gwh", round(c["aep_mwh"] / 1000, 2), "GWh per year",
                         f"The {c['label']} has {c['wind_power_w_m2']:.0f} W/m2 at 100 m; one 3.4 MW turbine there would make {c['aep_mwh'] / 1000:.1f} GWh a year, "
                         f"{100 * c['aep_mwh'] / 1000 / dem['total_gwh']:.2f} % of the demand. Not built: {c['reason_not_built']}.",
                         {"script": SCRIPT, "inputs": [cfg["inputs"]["grid_land_energy"]["call_id"], cfg["inputs"]["grid_ghi_wind_speed"]["call_id"], "systems/config.json"],
                          "step": "Weibull k from wind_power_100m and wind_speed_100m (air 1.225 kg/m3), IEA 3.4 MW 130 m power curve, 8,760 h"}))
    out += [
        entry("energy.supply_local_gwh", totals["supply_gwh"], "GWh per year",
              f"Sun and wind inside the city deliver {totals['supply_gwh']:,.0f} GWh a year.",
              {"script": SCRIPT, "inputs": ["systems/energy.geojson"], "step": "rooftop + ground solar + wind"}),
        entry("energy.coverage_pct", totals["coverage_pct"], "%",
              f"Local sun and wind cover {totals['coverage_pct']:.0f} % of the yearly demand; the grid brings the rest.",
              {"script": SCRIPT, "inputs": ["systems/energy.geojson", "systems/energy_meta.json"], "step": "local supply / yearly demand x 100"}),
        entry("energy.substations_total", len(ss), "substations",
              f"The toolkit lists {len(ss)} substations in Valencia.",
              {"call_id": cfg["inputs"]["substations"]["call_id"], "path": "payload.count"}),
        entry("energy.substations_in_zone", len(in_zone), "substations",
              f"{len(in_zone)} of {len(ss)} substations stand in a counted hazard zone and get a replacement site on safe ground.",
              {"script": SCRIPT, "inputs": [cfg["inputs"]["substations"]["call_id"]] + sorted({f['properties']['receipt'] for f in ss if f['properties'].get('receipt')}),
               "step": "read_sites zone_share > 0 at each substation point"}),
        entry("energy.power_plants_in_city", 0, "power plants",
              "The toolkit lists no power plant inside Valencia's boundary, so the city depends on the grid today.",
              {"call_id": cfg["inputs"]["power_plants"]["call_id"], "path": "payload.count"}),
        entry("energy.sites_verified", receipts_count["verified"], "sites",
              f"{receipts_count['verified']} of {receipts_count['sites']} new energy sites have a read_sites receipt showing zone share 0 for every counted hazard.",
              {"script": SCRIPT, "inputs": ["data/calllog.jsonl"], "step": "match each site's geometry to a read_sites call and check zone_share"}),
    ]
    return out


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
        "demand": dem, "rooftop_solar": roof, "ground_solar": ground, "wind": wnd,
        "grid": {"substations": len(ss_feats), "substations_in_zone": sum(1 for f in ss_feats if f["properties"]["in_zone"]),
                 "replacements": len(repl_feats), "power_lines": n_lines, "power_plants_in_city": n_plants},
        "totals": totals, "receipts": rc,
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
    entries, ids, extra = to_register(
        numbers(cfg, dem, roof, ground, wnd, ss_feats, repl_feats, totals, rc),
        city="valencia", area="energy", script=SCRIPT,
        command="uv run python -m twin_api.systems.energy (from backend/)",
        outputs=[str(OUT_GEOJSON.relative_to(ROOT)), str(OUT_META.relative_to(ROOT))],
        fallback=(str(OUT_META.relative_to(ROOT)), "register_values"))
    meta["register_values"] = extra
    write_json(OUT_META, meta)
    write_json(OUT_NUMBERS, {"area": "energy", "numbers": entries})
    if "--requests" in sys.argv:
        write_json(Path(sys.argv[sys.argv.index("--requests") + 1]), receipt_requests(feats))
    print(json.dumps({"demand": dem, "rooftop": roof, "ground": ground, "wind": wnd,
                      "substations_in_zone": meta["grid"]["substations_in_zone"], "totals": totals, "receipts": rc}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
