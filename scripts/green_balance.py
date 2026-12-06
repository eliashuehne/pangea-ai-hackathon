#!/usr/bin/env python3
"""Green land and above-ground carbon of Valencia: today against the plan.

Today: read_sites on the city boundary (call e53002a64899f76c): land-cover
shares, city area and the biomass total. Plan: every freed cell (plan/
freed_land.geojson) turns its built-up and bare share green (water stays
water) and holds at least the carbon density of Valencia's established parks
in the same biomass layer. Park density comes from read_sites receipts on the
park polygons when the call log has them, otherwise from the grid export.
Housing goes up on built land and energy sites sit on bare or paved land, so
no green land is lost. soil_carbon is not live in the toolkit and is not
counted.

Inputs: systems/config.json, data/calllog.jsonl, the 100 m grids in
data/raw, plan/freed_land.geojson.
Outputs: systems/green_balance.json, systems/parks.geojson,
data/numbers.d/green.json; with --requests PATH also the read_sites call
still needed for the park receipts.

Usage: python3 -I scripts/green_balance.py [--plan DIR] [--requests PATH]
Standard library only.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from systems_common import (  # noqa: E402
    ROOT, Grid, call_response, cells_to_multipolygon, distance_m, geom_key, get_path,
    inside_fractions, load_config, plan_cells, read_sites_receipts, write_json,
)

OUT = ROOT / "systems" / "green_balance.json"
OUT_PARKS = ROOT / "systems" / "parks.geojson"
OUT_NUMBERS = ROOT / "data" / "numbers.d" / "green.json"
SCRIPT = "scripts/green_balance.py"


def park_cells(cfg: dict, grid: Grid) -> dict:
    rule = cfg["green"]["park_rule"]
    out, taken = {}, set()
    for park in cfg["green"]["parks"]:
        i0 = grid.cell_of(park["lon"], park["lat"])
        r0, c0 = grid.rc(i0)
        rad = rule["radius_cells"]
        cells = set()
        for dr in range(-rad, rad + 1):
            for dc in range(-rad, rad + 1):
                r, c = r0 + dr, c0 + dc
                if not (0 <= r < grid.h and 0 <= c < grid.w):
                    continue
                j = grid.idx(r, c)
                if not grid.valid[j]:
                    continue
                tg = grid.v("land_cover:tree cover", j) + grid.v("land_cover:grassland", j)
                if tg >= rule["min_tree_grass_share"] and grid.v("land_cover:built-up", j) <= rule["max_built_share"] and j not in taken:
                    cells.add(j)
        taken |= cells  # a cell counts for one park only
        out[park["id"]] = cells
    return out


def latest(receipts: dict, sid: str, geom: dict):
    key = geom_key(geom)
    best = None
    for r in receipts.get(sid, []):
        if geom_key(r["geometry"]) == key and (best is None or (r["ts"] or "") > (best["ts"] or "")):
            best = r
    return best


def main() -> int:
    cfg = load_config()
    gcfg = cfg["green"]
    city_id = cfg["inputs"]["city_read"]["call_id"]
    city = call_response(city_id)
    site = get_path(city, "payload.sites[0]")
    shares = site["values"]["land_cover"]["shares"]
    area_city = site["area_m2"]
    green_classes = cfg["green_classes"]
    green_share_today = sum(shares.get(k, 0.0) for k in green_classes)
    green_today_m2 = area_city * green_share_today
    biomass_today = site["values"]["biomass"]["mean"]  # total over the site, unit in total_units
    assert get_path(city, "payload.total_units.biomass") == "Mg C"
    soil = site["values"].get("soil_carbon", {})

    grid = Grid(cfg)
    frac = inside_fractions(grid, cfg)
    receipts = read_sites_receipts()

    # Parks: density of established parks in the same biomass layer.
    parks = park_cells(cfg, grid)
    park_feats, park_rows, excluded = [], [], []
    for park in gcfg["parks"]:
        cells = parks[park["id"]]
        if not cells:
            continue
        geom = cells_to_multipolygon(grid, cells)
        grid_area = sum(grid.cell_area(i) * frac[i] for i in cells)
        grid_bio = sum(grid.v("biomass", i) for i in cells)
        rec = latest(receipts, park["id"], geom)
        if rec and rec["site"].get("outside_boundary") and gcfg["park_rule"].get("exclude_outside_boundary", True):
            excluded.append({"id": park["id"], "name": park["name"], "receipt": rec["call_id"], "reason": "read_sites reports the park cells reach outside the city boundary"})
            continue
        if rec:
            vals = rec["site"]["values"]
            area = rec["site"]["area_m2"]
            bio = vals["biomass"]["mean"]
            source = {"call_id": rec["call_id"], "path": f"payload.sites[id={park['id']}].values.biomass.mean and area_m2"}
        else:
            area, bio = grid_area, grid_bio
            source = {"script": SCRIPT, "inputs": [cfg["inputs"]["grid_land_energy"]["call_id"]], "step": "sum of the biomass band over the park cells"}
        tree = sum(grid.v("land_cover:tree cover", i) * grid.cell_area(i) for i in cells) / sum(grid.cell_area(i) for i in cells)
        row = {"id": park["id"], "name": park["name"], "cells": len(cells), "area_m2": round(area),
               "biomass_mg_c": round(bio, 2), "density_mg_c_per_ha": round(bio / (area / 1e4), 3),
               "tree_share": round(tree, 3), "receipt": rec["call_id"] if rec else None,
               "grid_biomass_mg_c": round(grid_bio, 2), "grid_area_m2": round(grid_area), "source": source}
        park_rows.append(row)
        park_feats.append({"type": "Feature", "id": park["id"], "geometry": geom,
                           "properties": {"id": park["id"], "kind": "park_reference", "name": park["name"],
                                          "cells": len(cells), "area_m2": row["area_m2"],
                                          "biomass_mg_c": row["biomass_mg_c"],
                                          "density_mg_c_per_ha": row["density_mg_c_per_ha"],
                                          "tree_share": row["tree_share"], "receipt": row["receipt"],
                                          "text": (f"{park['name']}: {row['density_mg_c_per_ha']:.2f} Mg of carbon per hectare above ground "
                                                   f"(2010 biomass map) on {row['area_m2'] / 1e4:.1f} ha of park cells; "
                                                   "one of the parks that set the carbon density of the freed land.")}})
    park_area = sum(r["area_m2"] for r in park_rows)
    park_bio = sum(r["biomass_mg_c"] for r in park_rows)
    park_density = park_bio / (park_area / 1e4)  # Mg C per ha, area-weighted over all park cells

    # Freed land: today against plan.
    freed_by_id = plan_cells(grid, ROOT / cfg["inputs"]["plan_freed_land"])
    with open(ROOT / cfg["inputs"]["plan_freed_land"], encoding="utf-8") as fh:
        freed_props = {f["properties"]["id"]: f["properties"] for f in json.load(fh)["features"]}
    by_use: dict = {}
    seen = set()
    tot = {"cells": 0, "area_m2": 0.0, "green_m2_today": 0.0, "water_m2": 0.0, "converted_m2": 0.0,
           "biomass_today": 0.0, "biomass_plan": 0.0}
    for fid, cells in freed_by_id.items():
        use = freed_props.get(fid, {}).get("new_use", "unknown")
        u = by_use.setdefault(use, {k: 0.0 for k in tot})
        for i in cells:
            if i in seen or not grid.valid[i]:
                continue
            seen.add(i)
            a = grid.cell_area(i) * frac[i]
            g = grid.green_share(i)
            wt = grid.v("land_cover:water", i)
            conv = max(0.0, 1.0 - g - wt) * a
            bio_t = grid.v("biomass", i)
            bio_p = max(bio_t, park_density * a * (1 - wt) / 1e4)
            for d in (tot, u):
                d["cells"] += 1
                d["area_m2"] += a
                d["green_m2_today"] += g * a
                d["water_m2"] += wt * a
                d["converted_m2"] += conv
                d["biomass_today"] += bio_t
                d["biomass_plan"] += bio_p
    green_plan_m2 = green_today_m2 + tot["converted_m2"]
    biomass_plan = biomass_today - tot["biomass_today"] + tot["biomass_plan"]

    def r(d):
        return {k: (round(v) if k.endswith("m2") or k == "cells" else round(v, 1)) for k, v in d.items()}

    result = {
        "system": "green", "data_version": cfg["data_version"], "script": SCRIPT,
        "today": {
            "receipt": city_id, "city_area_m2": round(area_city),
            "land_cover_shares": {k: round(v, 4) for k, v in shares.items()},
            "green_share": round(green_share_today, 4), "green_m2": round(green_today_m2),
            "biomass_mg_c": round(biomass_today, 1),
            "biomass_mg_c_per_ha": round(biomass_today / (area_city / 1e4), 3),
        },
        "parks": {"rule": gcfg["park_rule"], "note": gcfg["parks_note"], "parks": park_rows,
                  "area_m2": round(park_area), "biomass_mg_c": round(park_bio, 2),
                  "density_mg_c_per_ha": round(park_density, 3),
                  "receipts": sum(1 for p in park_rows if p["receipt"]), "excluded": excluded},
        "freed_land": {"rule": gcfg["freed_rule"], "features": len(freed_by_id), **r(tot),
                       "by_new_use": {k: r(v) for k, v in sorted(by_use.items())}},
        "plan": {
            "green_m2": round(green_plan_m2), "green_share": round(green_plan_m2 / area_city, 4),
            "green_gain_m2": round(green_plan_m2 - green_today_m2),
            "green_gain_pct": round(100 * (green_plan_m2 - green_today_m2) / green_today_m2, 1),
            "biomass_mg_c": round(biomass_plan, 1),
            "biomass_gain_mg_c": round(biomass_plan - biomass_today, 1),
            "biomass_gain_pct": round(100 * (biomass_plan - biomass_today) / biomass_today, 1),
            "green_lost_m2": 0,
            "green_lost_note": "housing goes up on built cells (plan rule: green share below 0.5, built-up at least 0.5), energy sites use bare or paved land, substations move to non-green cells",
        },
        "soil_carbon": {"counted": False, "toolkit_reason": soil.get("reason"), "receipt": city_id},
        "limits": [
            "The biomass map is from 2010 at 300 m, so parks smaller than a few hectares mix with streets around them; urban park densities are low.",
            "Freed cells keep today's biomass where it is higher than the park density (orchards, wetland, woods).",
            "Edge cells use the find_place preview boundary to estimate their inside share.",
        ],
    }
    write_json(OUT_PARKS, {"type": "FeatureCollection", "name": "valencia_reference_parks", "features": park_feats})
    todo = [f for f in park_feats if not f["properties"]["receipt"]]
    if "--requests" in sys.argv:
        write_json(Path(sys.argv[sys.argv.index("--requests") + 1]), [{"kind": "park_reference", "boundary_ref": "e39384d8b7900f24",
                               "layers": ["biomass", "land_cover", "tree_height", "greenness"],
                               "sites": [{"id": f["id"], "geometry": f["geometry"], "properties": {"kind": "park_reference"}} for f in todo]}] if todo else [])

    t, p, fl, pk = result["today"], result["plan"], result["freed_land"], result["parks"]
    reg = {
        "today_area_km2": round(t["green_m2"] / 1e6, 2),
        "today_share_pct": round(100 * t["green_share"], 1),
        "plan_area_km2": round(p["green_m2"] / 1e6, 2),
        "plan_share_pct": round(100 * p["green_share"], 1),
        "plan_gain_km2": round(p["green_gain_m2"] / 1e6, 2),
        "plan_gain_pct": p["green_gain_pct"],
        "freed_area_km2": round(fl["area_m2"] / 1e6, 2),
        "freed_converted_km2": round(fl["converted_m2"] / 1e6, 2),
        "biomass_plan_mg_c": round(p["biomass_mg_c"]),
        "biomass_gain_mg_c": round(p["biomass_gain_mg_c"]),
        "biomass_gain_pct": p["biomass_gain_pct"],
        "parks_density_mg_c_per_ha": pk["density_mg_c_per_ha"],
        "parks_area_ha": round(pk["area_m2"] / 1e4, 1),
        "parks_count": len(pk["parks"]),
        "green_lost_m2": 0,
        "soil_carbon_available_flag": 0,
    }
    result["register"] = reg
    write_json(OUT, result)
    grid_in = [cfg["inputs"]["grid_land_energy"]["path"], cfg["inputs"]["grid_people_hazards"]["path"], cfg["inputs"]["plan_freed_land"]]
    grid_ids = [cfg["inputs"]["grid_land_energy"]["call_id"], cfg["inputs"]["grid_people_hazards"]["call_id"], cfg["inputs"]["boundary"]["call_id"]]
    park_ids = sorted({x["receipt"] for x in park_rows if x["receipt"]})

    def E(eid, val, unit, text, src):
        return {"id": f"valencia.green.{eid}", "value": val, "unit": unit, "text": text, "source": src, "data_version": cfg["data_version"]}

    def S(key, step, inputs, call_ids):
        return {"kind": "script", "script": SCRIPT, "command": "python3 -I scripts/green_balance.py", "inputs": inputs,
                "call_ids": call_ids, "step": step, "output": "systems/green_balance.json", "path": f"register.{key}"}

    nums = [
        E("today.share_pct", reg["today_share_pct"], "% of the city area",
          f"Today {reg['today_share_pct']:.0f} % of Valencia is green (trees, shrubs, grass, crops, wetland): {reg['today_area_km2']} km2.",
          S("today_share_pct", "sum of the green classes' land_cover shares of the city", ["data/calllog.jsonl"], [city_id])),
        E("today.area_km2", reg["today_area_km2"], "km2",
          f"Green land today: {reg['today_area_km2']} km2.",
          S("today_area_km2", "green share x area_m2 of the city", ["data/calllog.jsonl"], [city_id])),
        E("plan.area_km2", reg["plan_area_km2"], "km2",
          f"After the plan {reg['plan_area_km2']} km2 of Valencia is green, {reg['plan_gain_km2']} km2 more than today (+{reg['plan_gain_pct']:.0f} %).",
          S("plan_area_km2", "today's green area + built-up and bare share of every freed cell x its area inside the city", grid_in, [city_id] + grid_ids)),
        E("plan.share_pct", reg["plan_share_pct"], "% of the city area",
          f"After the plan {reg['plan_share_pct']:.0f} % of the city is green.",
          S("plan_share_pct", "green area after the plan / city area x 100", grid_in, [city_id] + grid_ids)),
        E("freed_land.converted_km2", reg["freed_converted_km2"], "km2",
          f"{reg['freed_converted_km2']} km2 of built-up and bare land in the freed zones turns into parks, shorelines and orchards.",
          S("freed_converted_km2", "sum over freed cells of (1 - green share - water share) x cell area inside the city", grid_in, grid_ids)),
        E("biomass.today_mg_c", round(t["biomass_mg_c"]), "Mg C",
          f"Valencia holds {t['biomass_mg_c']:,.0f} tonnes of carbon in living plants above ground today (2010 biomass map).",
          {"kind": "toolkit", "tool": "read_sites", "call_id": city_id, "path": "payload.sites[0].values.biomass.mean", "round": 0}),
        E("parks.density_mg_c_per_ha", reg["parks_density_mg_c_per_ha"], "Mg C per ha",
          f"{reg['parks_count']} established Valencia parks hold {reg['parks_density_mg_c_per_ha']:.2f} tonnes of carbon per hectare in the same layer; freed land is planted to at least that.",
          S("parks_density_mg_c_per_ha", "sum of biomass over the park polygons / their area, from read_sites", ["data/calllog.jsonl", "systems/config.json"], park_ids)),
        E("biomass.plan_mg_c", reg["biomass_plan_mg_c"], "Mg C",
          f"After the plan the city holds {reg['biomass_plan_mg_c']:,} tonnes of above-ground carbon, {reg['biomass_gain_mg_c']:,} more than today (+{reg['biomass_gain_pct']:.1f} %).",
          S("biomass_plan_mg_c", "today's total - biomass of freed cells today + sum over freed cells of max(today, park density x land area)", grid_in, [city_id] + grid_ids + park_ids)),
        E("biomass.gain_pct", reg["biomass_gain_pct"], "%",
          f"Above-ground carbon rises by {reg['biomass_gain_pct']:.1f} % with the plan.",
          S("biomass_gain_pct", "(plan - today) / today x 100", grid_in, [city_id] + grid_ids + park_ids)),
        E("green_lost.area_m2", 0, "m2",
          "No green land is built on: new homes go up on built cells and solar uses roofs, bare land and paved yards.",
          S("green_lost_m2", "plan rule (receiving cells green share below 0.5) and energy site rules in systems/config.json", [cfg["inputs"]["plan_districts"], "systems/energy.geojson"], grid_ids)),
        E("soil_carbon.available_flag", 0, "flag (1 = available)",
          "Soil carbon is not counted: the toolkit's soil_carbon layer is not available yet.",
          S("soil_carbon_available_flag", "read_sites reports soil_carbon as not available yet", ["data/calllog.jsonl"], [city_id])),
    ]
    nums = {"area": "green", "numbers": nums}
    write_json(OUT_NUMBERS, nums)
    print(json.dumps({"today": t, "parks": {k: pk[k] for k in ("area_m2", "biomass_mg_c", "density_mg_c_per_ha", "receipts")},
                      "park_rows": [(x["id"], x["cells"], x["density_mg_c_per_ha"], x["tree_share"]) for x in park_rows],
                      "freed": {k: fl[k] for k in ("features", "cells", "area_m2", "green_m2_today", "water_m2", "converted_m2", "biomass_today", "biomass_plan")},
                      "plan": p}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
