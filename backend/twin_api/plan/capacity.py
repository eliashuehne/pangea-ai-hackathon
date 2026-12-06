"""Capacity in storeys: can the receiving cells of plan v0e take their newcomers by building up?

Plan v0e keeps today's built footprint ("new homes go up, not out") and fills
each receiving cell up to the density cap. This module asks how many storeys
that adds on today's footprint, per receiving cell.

Today's floor area per cell comes from ``twin_api.systems.energy.floor_area``:
GHSL built surface x max(1, GHSL building height / storey height), with the
storey height measured in the data (GHSL height against Overture num_floors).
New floor area is counted three ways:

* ``homes_newcomers``: every resident who moves in gets the useful home floor
  area per resident of Valencia (city indicator 02102360, 39.89 m2, 2020), as
  new storeys on today's footprint; today's residents keep their homes.
* ``all_uses_newcomers``: every newcomer gets today's floor area of all uses per
  resident in the city (homes, shops, offices, schools; the energy system uses
  the same figure for the new floor area it cools).
* ``homes_all_residents``: the reading of the task, all residents after the move
  x 39.89 m2 against all of today's floor area in the cell; it treats every
  existing square metre, shops and offices included, as homes and is the lowest
  of the three.

Assumptions, stated in plan/capacity.json: the 100 m GHSL height is one mean
height for all buildings of a cell; a cell with built surface and no height
counts one storey; 39.89 m2 is useful floor area, the GHSL product is gross,
so the homes figures are low by the ratio of gross to useful area (no source
for that ratio is in the repo).

Usage (from backend/): uv run python -m twin_api.plan.capacity
Writes plan/capacity.json and data/numbers.d/plan_capacity.json.
"""
from __future__ import annotations

import csv
import json
import math
import sys
from pathlib import Path

from ..datacheck.geo import in_port, south_of_channel, turia_line
from . import build as plan_build
from ..paths import REPO_ROOT as ROOT
from ..systems.common import Grid, load_config
from ..systems.energy import floor_area

PLAN = ROOT / "plan"
SCRIPT = "backend/twin_api/plan/capacity.py"
COMMAND = "cd backend && uv run python -m twin_api.plan.capacity"
HOME_M2 = {
    "value": 39.89,
    "year": 2020,
    "source": ("Ajuntament de Valencia, indicator 02102360 'Superficie util media de la vivienda por "
               "persona' (useful floor area of main dwellings per resident, from INE Encuesta "
               "Continua de Hogares microdata)"),
    "url": "https://www.valencia.es/estadistica/IndSoc/F02102360.pdf",
}
MANY_STOREYS = 2  # cells that need more than this many added storeys are counted
RECEIVE_ROLES = {"receive", "stay_receive"}


def rel(p: Path) -> str:
    return str(Path(p).resolve().relative_to(ROOT.resolve()))


def percentile(sorted_vals: list, q: float) -> float:
    """Nearest-rank on a sorted list, the rule plan.build uses for the density cap."""
    return sorted_vals[int(round(q / 100 * (len(sorted_vals) - 1)))]


def summary(vals: list) -> dict:
    v = sorted(vals)
    return {"median": round(percentile(v, 50), 2), "p90": round(percentile(v, 90), 2),
            "max": round(v[-1], 2), "mean": round(sum(v) / len(v), 2)}


def cell_area_m2(grid: Grid, i: int) -> float:
    lat = grid.north - (i // grid.w + 0.5) * grid.px
    return (grid.px * 111320 * math.cos(math.radians(lat))) * (grid.px * 110574)


_TURIA = []


def v0f_excluded(lon: float, lat: float) -> bool:
    """Plan v0f takes no receiving cell south of today's Turia channel or on port land."""
    if not plan_build.EXCLUDE_V0F:
        return False
    if not _TURIA:
        _TURIA.extend(turia_line())
    return south_of_channel(lon, lat, _TURIA) or in_port(lon, lat)


def load_cells(grid: Grid, plan_dir: Path = PLAN) -> dict:
    rows = {}
    with open(plan_dir / "cells.csv", newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            rows[int(r["y"]) * grid.w + int(r["x"])] = r
    return rows


def analyse(cfg: dict, grid: Grid, rows: dict, plan_meta: dict, fa: dict) -> dict:
    floor, storey = fa["floor"], fa["storey_m"]
    cap = plan_meta["density_cap_per_ha"]
    pop_total = sum(grid.v("population", i) for i in range(grid.n) if grid.valid[i])
    all_uses_m2 = sum(floor) / pop_total
    home_m2 = HOME_M2["value"]

    per_cell = []
    no_height = 0
    for i, r in rows.items():
        if r["role"] not in RECEIVE_ROLES:
            continue
        foot = grid.v("built_surface", i)
        s0 = floor[i] / foot  # storeys today
        no_height += fa["height"][i] <= 0
        moved, after = float(r["moved_in"]), float(r["residents_plan"])
        per_cell.append({
            "i": i, "x": int(r["x"]), "y": int(r["y"]),
            "footprint_m2": foot, "storeys_today": s0, "floor_today_m2": floor[i],
            "moved_in": moved, "residents_after": after,
            "area_m2": cell_area_m2(grid, i),
            "added": {
                "homes_newcomers": moved * home_m2 / foot,
                "all_uses_newcomers": moved * all_uses_m2 / foot,
                "homes_all_residents": max(0.0, after * home_m2 - floor[i]) / foot,
            },
        })
    variants = {}
    for k in ("homes_newcomers", "all_uses_newcomers", "homes_all_residents"):
        added = [c["added"][k] for c in per_cell]
        over = [c for c in per_cell if c["added"][k] > MANY_STOREYS]
        total = [c["storeys_today"] + c["added"][k] for c in per_cell]
        variants[k] = {
            "added_storeys": summary(added),
            "cells_over_2_added_storeys": len(over),
            "residents_moved_into_cells_over_2": round(sum(c["moved_in"] for c in over)),
            "cells_with_no_added_storey": sum(1 for a in added if a <= 1e-9),
            "storeys_after": summary(total),
            "cells_over_10_storeys_after": sum(1 for t in total if t > 10),
        }

    # The cap against the city today: floor area per hectare of land.
    lived = [i for i, r in rows.items() if float(r["population_today"]) > 0
             and r["role"] in {"stay", "stay_receive", "receive", "eligible_unused", "other"}
             and r["inside_share"] in ("", "1", "1.0")]
    far_today = sorted(floor[i] / cell_area_m2(grid, i) for i in lived)
    dens_today = sorted(grid.v("population", i) / (cell_area_m2(grid, i) / 1e4) for i in lived)
    cap_homes_far = cap * home_m2 / 1e4
    cap_all_far = cap * all_uses_m2 / 1e4
    after_far = sorted((c["floor_today_m2"] + c["moved_in"] * all_uses_m2) / c["area_m2"]
                       for c in per_cell)
    storeys_today_city = sorted(floor[i] / grid.v("built_surface", i) for i in lived
                                if grid.v("built_surface", i) > 0)
    cap_check = {
        "density_cap_per_ha": cap,
        "home_floor_at_cap_m2_per_ha": round(cap * home_m2),
        "all_uses_floor_at_cap_m2_per_ha": round(cap * all_uses_m2),
        "floor_area_ratio_at_cap_homes": round(cap_homes_far, 2),
        "floor_area_ratio_at_cap_all_uses": round(cap_all_far, 2),
        "lived_in_cells_today": len(lived),
        "floor_area_ratio_today": summary(far_today),
        "lived_in_cells_today_above_cap_all_uses_ratio": sum(1 for f in far_today if f > cap_all_far),
        "residents_per_ha_today": summary(dens_today),
        "storeys_today_lived_in_cells": summary(storeys_today_city),
        "floor_area_ratio_receiving_cells_after_all_uses": summary(after_far),
        "receiving_cells_after_above_city_max_today": sum(1 for f in after_far if f > far_today[-1]),
    }
    # How many movers fit if no cell gets more than k added storeys: each cell takes
    # min(room under the density cap, k x footprint / floor area per resident).
    stay_roles = {"stay", "stay_receive", "receive", "eligible_unused", "other"}
    eligible = [i for i, r in rows.items()
                if r["role"] in stay_roles and r["inside_share"] in ("", "1", "1.0")
                and grid.v("built_surface", i) > 0 and grid.v("land_cover:built-up", i) >= 0.5
                and grid.green_share(i) < 0.5
                and not v0f_excluded(float(r["lon"]), float(r["lat"]))]
    used = {c["i"] for c in per_cell}
    moved_total = sum(c["moved_in"] for c in per_cell)
    limits = {}
    for k in (1, 2, 3):
        entry = {}
        for name, m2 in (("homes", home_m2), ("all_uses", all_uses_m2)):
            fit_used = fit_all = 0.0
            for i in eligible:
                room = max(0.0, cap * cell_area_m2(grid, i) / 1e4 - grid.v("population", i))
                take = min(room, k * grid.v("built_surface", i) / m2)
                fit_all += take
                if i in used:
                    fit_used += take
            entry[name] = {"movers_fit_receiving_cells": round(fit_used),
                           "movers_fit_all_eligible_cells": round(fit_all),
                           "share_of_movers_all_eligible": round(min(1.0, fit_all / moved_total), 3)}
        limits[str(k)] = entry
    return {
        "storey_height_m": round(storey, 2),
        "storey_calibration_cells": fa["calibration_cells"],
        "home_floor_area_per_resident_m2": home_m2,
        "all_uses_floor_area_per_resident_m2": round(all_uses_m2, 1),
        "receiving_cells": len(per_cell),
        "receiving_cells_without_height": no_height,
        "footprint_m2": summary([c["footprint_m2"] for c in per_cell]),
        "storeys_today": summary([c["storeys_today"] for c in per_cell]),
        "variants": variants,
        "cap_check": cap_check,
        "eligible_cells": len(eligible),
        "residents_moved": round(moved_total),
        "movers_fit_with_storey_limit": limits,
        "receiving_cells_over_10_added_storeys_homes": sum(
            1 for c in per_cell if c["added"]["homes_newcomers"] > 10),
        "residents_moved_into_cells_over_10_homes": round(sum(
            c["moved_in"] for c in per_cell if c["added"]["homes_newcomers"] > 10)),
        "cells": per_cell,
    }


def floor_area_with_height(cfg: dict, grid: Grid) -> dict:
    """energy.floor_area plus the height band it read, to count cells without a height."""
    from ..grid import read_grid
    fa = floor_area(cfg, grid)
    names, bands, meta = read_grid(str(ROOT / cfg["inputs"]["grid_height"]["path"]))
    h = bands[0]
    fa["height"] = [0.0 if v is None or math.isnan(v) else float(v) for v in h]
    return fa


def register(res: dict, out: Path, cfg: dict) -> dict:
    ins = cfg["inputs"]
    inputs = [ins["grid_people_hazards"]["path"], ins["grid_height"]["path"],
              ins["buildings"]["path"], "plan/cells.csv", "plan/plan_meta.json"]
    calls = sorted({ins["grid_people_hazards"]["call_id"], ins["grid_height"]["call_id"],
                    ins["buildings"]["call_id"], ins["grid_land_energy"]["call_id"],
                    ins["grid_ghi_wind_speed"]["call_id"]})

    def script(path, step, rnd):
        return {"kind": "script", "script": SCRIPT, "command": COMMAND, "inputs": inputs,
                "call_ids": calls, "step": step, "output": rel(out), "path": path, "round": rnd}

    nums = [{
        "id": "valencia.plan_capacity.homes.floor_area_per_resident_m2",
        "value": HOME_M2["value"], "unit": "m2 per resident",
        "text": "Useful floor area of home per resident in Valencia (city indicator 02102360, 2020).",
        "source": {"kind": "external", "url": HOME_M2["url"],
                   "title": "Ajuntament de Valencia, indicator 02102360, useful floor area of main dwellings per resident"},
    }, {
        "id": "valencia.plan_capacity.all_uses.floor_area_per_resident_m2",
        "unit": "m2 per resident",
        "text": "Floor area of all uses in Valencia today per resident: GHSL built surface times storeys over all residents.",
        "source": script("all_uses_floor_area_per_resident_m2",
                         "sum of energy.floor_area over the 100 m grid / sum of population", 1),
    }, {
        "id": "valencia.plan_capacity.receiving.cells_count",
        "unit": "count",
        "text": "Receiving cells of plan v0e that take residents who move.",
        "source": script("receiving_cells", "cells.csv rows with role receive or stay_receive and moved_in > 0", 0),
    }]
    labels = {
        "homes_newcomers": ("homes_newcomers", "homes of 39.89 m2 per newcomer, new storeys on today's footprint"),
        "all_uses_newcomers": ("all_uses_newcomers", "floor area of all uses at today's city-wide ratio per newcomer"),
        "homes_all_residents": ("homes_all", "all residents after the move at 39.89 m2 against all of today's floor area"),
    }
    for key, (seg, what) in labels.items():
        for measure, path, unit, text, rnd in (
            ("added_storeys_median", "added_storeys.median", "storeys",
             "Median of the storeys added per receiving cell of plan v0e ({w}).", 1),
            ("added_storeys_p90", "added_storeys.p90", "storeys",
             "90th percentile of the storeys added per receiving cell of plan v0e ({w}).", 1),
            ("added_storeys_max", "added_storeys.max", "storeys",
             "Largest number of storeys added on one receiving cell of plan v0e ({w}).", 1),
            ("cells_over_2_storeys_count", "cells_over_2_added_storeys", "count",
             "Receiving cells of plan v0e that need more than two added storeys ({w}).", 0),
        ):
            nums.append({
                "id": f"valencia.plan_capacity.{seg}.{measure}",
                "unit": unit, "text": text.format(w=what),
                "source": script(f"variants.{key}.{path}",
                                 f"added storeys = new floor area / GHSL built surface of the cell; {what}", rnd),
            })
    cc = "cap_check."
    for measure, path, unit, text, rnd in (
        ("floor_area_ratio_homes", "floor_area_ratio_at_cap_homes", "ratio",
         "Home floor area per land area of a cell filled to the density cap, at 39.89 m2 per resident.", 2),
        ("floor_area_ratio_all_uses", "floor_area_ratio_at_cap_all_uses", "ratio",
         "Floor area of all uses per land area of a cell filled to the density cap, at today's ratio per resident.", 2),
        ("lived_in_floor_area_ratio_p90", "floor_area_ratio_today.p90", "ratio",
         "90th percentile of today's floor area per land area over the lived-in cells that stay.", 2),
        ("lived_in_floor_area_ratio_max", "floor_area_ratio_today.max", "ratio",
         "Largest floor area per land area today among the lived-in cells that stay.", 2),
        ("lived_in_above_cap_ratio_count", "lived_in_cells_today_above_cap_all_uses_ratio", "count",
         "Lived-in cells that stay and already have more floor area per land area than a cell at the cap needs.", 0),
    ):
        nums.append({
            "id": f"valencia.plan_capacity.cap.{measure}",
            "unit": unit, "text": text,
            "source": script(cc + path, "floor area from energy.floor_area; land area of the 100 m cell", rnd),
        })
    for k, name, what in (("2", "homes", "homes of 39.89 m2 per resident"),
                          ("2", "all_uses", "floor area of all uses at today's ratio per resident"),
                          ("3", "all_uses", "floor area of all uses at today's ratio per resident")):
        nums.append({
            "id": f"valencia.plan_capacity.limit_{k}_storeys.{name}_movers_fit",
            "unit": "residents",
            "text": (f"Movers that the eligible receiving cells of plan v0e could take with at most {k} added "
                     f"storeys per cell and the density cap ({what})."),
            "source": script(f"movers_fit_with_storey_limit.{k}.{name}.movers_fit_all_eligible_cells",
                             "sum over eligible cells of min(room under the cap, storeys x built surface / "
                             "floor area per resident)", -2),
        })
    nums.append({
        "id": "valencia.plan_capacity.homes_newcomers.cells_over_10_storeys_count",
        "unit": "count",
        "text": "Receiving cells of plan v0e whose newcomers need more than ten added storeys of homes on today's footprint.",
        "source": script("receiving_cells_over_10_added_storeys_homes",
                         "added storeys = newcomers x 39.89 m2 / GHSL built surface", 0),
    })
    nums.append({
        "id": "valencia.plan_capacity.homes_newcomers.residents_over_10_storeys",
        "unit": "residents",
        "text": "Residents that plan v0e moves into receiving cells that would need more than ten added storeys of homes.",
        "source": script("residents_moved_into_cells_over_10_homes",
                         "sum of moved_in over those cells", -1),
    })
    return {"area": "plan_capacity", "numbers": nums}


def main(argv) -> int:
    cfg = load_config()
    grid = Grid(cfg)
    rows = load_cells(grid)
    plan_meta = json.loads((PLAN / "plan_meta.json").read_text(encoding="utf-8"))
    fa = floor_area_with_height(cfg, grid)
    res = analyse(cfg, grid, rows, plan_meta, fa)
    out = PLAN / "capacity.json"
    ins = cfg["inputs"]
    doc = {
        "about": ("Storeys that plan v0e adds on today's built footprint of its receiving cells, and the "
                  "density cap against today's floor area per hectare."),
        "command": COMMAND,
        "inputs": {
            "grid_people_hazards": ins["grid_people_hazards"],
            "grid_height": ins["grid_height"],
            "buildings": ins["buildings"],
            "home_floor_area_per_resident": HOME_M2,
            "plan": ["plan/cells.csv", "plan/plan_meta.json"],
        },
        "assumptions": [
            "GHSL building height is a mean per 100 m cell (export aggregation mean); every building of a "
            "cell is taken to have that height, and storeys today = max(1, height / storey height).",
            "The storey height is energy.floor_area's calibration: GHSL height against Overture num_floors "
            "in the cells where at least 80 % of the footprint has num_floors.",
            "A receiving cell with built surface and no GHSL height counts one storey today.",
            "New floor area goes on top of today's GHSL built surface of the same cell; the plan builds no "
            "new footprint. Whether a building can carry the added storeys is not checked.",
            "39.89 m2 is useful floor area of main dwellings; GHSL floor area is gross. The homes variants "
            "are low by the gross-to-useful ratio, for which the repo has no source.",
        ],
        **{k: v for k, v in res.items() if k != "cells"},
        "cells": [{"x": c["x"], "y": c["y"], "footprint_m2": round(c["footprint_m2"]),
                   "storeys_today": round(c["storeys_today"], 2), "moved_in": round(c["moved_in"], 1),
                   "residents_after": round(c["residents_after"], 1),
                   "added_storeys": {k: round(v, 2) for k, v in c["added"].items()}}
                  for c in res["cells"]],
    }
    out.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    frag = ROOT / "data/numbers.d/plan_capacity.json"
    frag.write_text(json.dumps(register(res, out, cfg), indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in doc.items() if k not in ("cells", "inputs", "assumptions")}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
