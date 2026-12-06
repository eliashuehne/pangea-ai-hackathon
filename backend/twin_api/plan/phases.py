"""Move phases of plan v0e by return period of the river flood.

Each cell the plan empties (residents move out, or the land is freed) gets a
phase, with the same rule as the flood park stages in
``twin_api.features.build`` (grid 9c59901d217b616d, aligned to the 100 m grid):

* phase 1: river-zone cells that are wet in the 1-in-10-year flood,
* phase 2: river-zone cells that are wet from the 1-in-100-year flood,
* phase 3: all other cells (river cells wet only in the 1-in-500-year flood,
  coast, wildfire, liquefaction, landslide, and edge cells that move only
  because they lie partly outside the boundary).

The move distances come from a replay of the allocation in
``twin_api.plan.build``: the same grids, eligibility, density cap and order
(farthest first). The replay must reproduce ``moved_in`` of every cell in
``plan/cells.csv`` and the totals in ``plan/plan_meta.json``; otherwise the
command stops. ``plan.build`` itself is not run, so the plan geometry and its
receipts stay as they are on main.

Usage (from backend/): uv run python -m twin_api.plan.phases
Writes plan/phases.json, plan/phases.geojson and data/numbers.d/plan_phases.json.
"""
from __future__ import annotations

import csv
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

from ..datacheck.geo import in_port, south_of_channel, turia_line
from . import build as plan_build

from ..grid import COMPARED, num, read_grid
from ..paths import REPO_ROOT as ROOT
from .build import CAP_PERCENTILE, GREEN, GRID_A, GRID_B, INSET, PARTIAL_BELOW, rectangles

PLAN = ROOT / "plan"
GRID_RP = ROOT / "data/raw/9c59901d217b616d_export-grid-flood-river-rp100-flood-rive.tif"
SCRIPT = "backend/twin_api/plan/phases.py"
COMMAND = "cd backend && uv run python -m twin_api.plan.phases"
CALLS = {"people": "6b9539797ece4388", "land": "28b471bd4bc88dc6",
         "return_periods": "9c59901d217b616d", "bbox": "f890881da240e2da"}
TITLES = {1: "wet in the 1-in-10-year river flood",
          2: "wet from the 1-in-100-year river flood",
          3: "wet only in the 1-in-500-year river flood, or in another zone, or an edge cell"}
SOURCE_ROLES = {"move_zone", "move_edge"}
OTHER_ZONES = ("flood_coast", "liquefaction", "landslide", "wildfire")


def rel(p: Path) -> str:
    return str(Path(p).resolve().relative_to(ROOT.resolve()))


def load_inputs(plan_dir: Path = PLAN) -> dict:
    """Grids and the plan's cell table, indexed by cell number y * width + x."""
    na, ba, ma = read_grid(str(GRID_A))
    nb, bb, mb = read_grid(str(GRID_B))
    nr, br, mr = read_grid(str(GRID_RP))
    for m in (mb, mr):
        assert all(abs(ma[k] - m[k]) < 1e-12 for k in ("width", "height", "pixel_deg", "west", "north"))
    A = {n: i for i, n in enumerate(na)}
    B = {n: i for i, n in enumerate(nb)}
    R = {n: i for i, n in enumerate(nr)}
    width, height = ma["width"], ma["height"]
    n = width * height
    rows = {}
    with open(plan_dir / "cells.csv", newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            rows[int(r["y"]) * width + int(r["x"])] = r
    counted = [h for h in COMPARED if h in A]
    return {
        "meta": ma, "width": width, "height": height, "n": n, "rows": rows,
        "pop": [num(v) for v in ba[A["population"]]],
        "inside": [not math.isnan(v) for v in ba[A["population"]]],
        "built": [num(v) for v in ba[A["built_surface"]]],
        "zone": [max(num(ba[A[h]][i]) for h in counted) for i in range(n)],
        "river": [num(v) > 0 for v in ba[A["flood_river:in_zone"]]],
        "builtup": [num(v) for v in bb[B["land_cover:built-up"]]],
        "green": [sum(num(bb[B["land_cover:" + g]][i]) for g in GREEN) for i in range(n)],
        "rp10": [num(v) for v in br[R["flood_river_rp10"]]],
        "rp100": [num(v) for v in br[R["flood_river_rp100"]]],
    }


def area_ha(inp: dict, i: int) -> float:
    m = inp["meta"]
    lat = m["north"] - (i // inp["width"] + 0.5) * m["pixel_deg"]
    px = m["pixel_deg"]
    return (px * 111320 * math.cos(math.radians(lat))) * (px * 110574) / 1e4


def edge_cells(inp: dict) -> list:
    """Cells partly outside the boundary, from the inside share in cells.csv (whole hundredths)."""
    out = [False] * inp["n"]
    for i, r in inp["rows"].items():
        if r["inside_share"] != "" and float(r["inside_share"]) < PARTIAL_BELOW:
            out[i] = True
    return out


def replay(inp: dict) -> dict:
    """The allocation of plan.build, step for step, with every single move kept."""
    n, width, height = inp["n"], inp["width"], inp["height"]
    pop, built, zone, inside = inp["pop"], inp["built"], inp["zone"], inp["inside"]
    edge = edge_cells(inp)
    dens = sorted(pop[i] / area_ha(inp, i) for i in range(n)
                  if inside[i] and not edge[i] and pop[i] > 0)
    cap = dens[int(round(CAP_PERCENTILE / 100 * (len(dens) - 1)))]
    stay = {i for i in range(n) if inside[i] and not edge[i] and zone[i] == 0 and pop[i] > 0}
    receive = [i for i in range(n)
               if inside[i] and not edge[i] and zone[i] == 0 and built[i] > 0
               and inp["builtup"][i] >= 0.5 and inp["green"][i] < 0.5]
    if plan_build.EXCLUDE_V0F:  # v0f: no move-ins south of the Turia channel or on port land
        line, m0 = turia_line(), inp["meta"]

        def centre(i):
            y, x = divmod(i, width)
            return m0["west"] + (x + 0.5) * m0["pixel_deg"], m0["north"] - (y + 0.5) * m0["pixel_deg"]
        receive = [i for i in receive
                   if not south_of_channel(*centre(i), line) and not in_port(*centre(i))]
    sources = [i for i in range(n) if inside[i] and pop[i] > 0 and (zone[i] > 0 or edge[i])]
    room = {i: max(0.0, cap * area_ha(inp, i) - pop[i]) for i in receive}
    rxy = {i: divmod(i, width) for i in receive}
    m = inp["meta"]
    px = m["pixel_deg"]
    lat0 = math.radians(m["north"] - height * px / 2)
    kx, ky = px * 111320 * math.cos(lat0), px * 110574

    def d2(a, b):
        (ay, ax), (by, bx) = divmod(a, width), divmod(b, width)
        return ((ax - bx) * kx) ** 2 + ((ay - by) * ky) ** 2

    nearest = {s: min((d2(s, r), r) for r in receive) for s in sources}
    order = sorted(sources, key=lambda s: (nearest[s][0], pop[s]), reverse=True)
    moves = defaultdict(list)  # source -> [(receiver, residents, metres)]
    moved_in = defaultdict(float)
    for s in order:
        need = pop[s]
        sy, sx = divmod(s, width)
        cand = sorted((((rxy[r][1] - sx) * kx) ** 2 + ((rxy[r][0] - sy) * ky) ** 2, r)
                      for r in receive if room[r] > 0)
        for dd, r in cand:
            if need <= 1e-9:
                break
            take = min(need, room[r])
            room[r] -= take
            need -= take
            moved_in[r] += take
            moves[s].append((r, take, math.sqrt(dd)))
        if need > 1e-6:
            raise SystemExit(f"capacity exhausted with {need:.0f} residents left")
    return {"cap": cap, "edge": edge, "stay": stay, "receive": receive, "sources": sources,
            "moves": dict(moves), "moved_in": dict(moved_in),
            "nearest_m": {s: math.sqrt(v[0]) for s, v in nearest.items()}}


def check_replay(inp: dict, rp: dict, plan_meta: dict) -> dict:
    """The replay against plan/cells.csv and plan/plan_meta.json; raises if they differ."""
    worst = 0.0
    for i, r in inp["rows"].items():
        worst = max(worst, abs(float(r["moved_in"]) - rp["moved_in"].get(i, 0.0)))
    moved = sum(t for ms in rp["moves"].values() for _, t, _ in ms)
    dist = sum(t * d for ms in rp["moves"].values() for _, t, d in ms)
    dmax = max(d for ms in rp["moves"].values() for _, _, d in ms)
    got = {"density_cap_per_ha": round(rp["cap"], 1), "residents_moved": round(moved),
           "move_distance_mean_m": round(dist / moved), "move_distance_max_m": round(dmax)}
    want = {k: plan_meta[k] for k in got}
    if worst > 0.01 or got != want:
        raise SystemExit(f"replay differs from plan v0e: worst cell {worst:.3f}, {got} != {want}")
    return {"worst_cell_difference_residents": round(worst, 4), **got}


def phase_of(inp: dict, i: int) -> int:
    if inp["river"][i] and inp["rp10"][i] > 0:
        return 1
    if inp["river"][i] and inp["rp100"][i] > 0:
        return 2
    return 3


def build(inp: dict, rp: dict) -> dict:
    rows = inp["rows"]
    emptied = [i for i, r in rows.items() if r["role"] in SOURCE_ROLES or r["freed"] == "1"]
    stats = {p: defaultdict(float) for p in (1, 2, 3)}
    cells = {p: [] for p in (1, 2, 3)}
    receivers = {p: set() for p in (1, 2, 3)}
    for i in emptied:
        p = phase_of(inp, i)
        s = stats[p]
        cells[p].append(i)
        s["cells"] += 1
        s["built_m2"] += inp["built"][i]
        if rows[i]["freed"] == "1":
            s["cleared_cells"] += 1
            s["cleared_area_m2"] += area_ha(inp, i) * 1e4
            s["cleared_built_m2"] += inp["built"][i]
        if rows[i]["role"] == "move_edge":
            s["edge_cells"] += 1
            s["edge_residents"] += inp["pop"][i]
        for r, take, d in rp["moves"].get(i, []):
            s["residents"] += take
            s["distance_sum"] += take * d
            s["distance_max"] = max(s["distance_max"], d)
            receivers[p].add(r)
            if d > 10000:
                s["residents_over_10km"] += take
    out = []
    for p in (1, 2, 3):
        s = stats[p]
        out.append({
            "phase": p,
            "title": TITLES[p],
            "cells": int(s["cells"]),
            "residents_moved": round(s["residents"]),
            "built_m2": round(s["built_m2"]),
            "cleared_cells": int(s["cleared_cells"]),
            "cleared_area_m2": round(s["cleared_area_m2"]),
            "cleared_built_m2": round(s["cleared_built_m2"]),
            "edge_cells": int(s["edge_cells"]),
            "edge_residents": round(s["edge_residents"]),
            "move_distance_mean_m": round(s["distance_sum"] / s["residents"]) if s["residents"] else None,
            "move_distance_max_m": round(s["distance_max"]),
            "residents_over_10km": round(s["residents_over_10km"]),
            "receiving_cells": len(receivers[p]),
        })
    odd = sum(1 for i in emptied if not inp["river"][i] and (inp["rp10"][i] > 0 or inp["rp100"][i] > 0))
    # The flood park stages use the same rule on a smaller set: freed cells whose
    # only zone is the river and that are interior, i.e. the cell and its eight
    # neighbours lie fully inside the boundary (Cells.interior in twin_api.features.build).
    width = inp["width"]

    def inside(r) -> bool:
        return r is not None and r["inside_share"] in ("", "1", "1.0")

    def interior(r) -> bool:
        x, y = int(r["x"]), int(r["y"])
        return all(inside(rows.get((y + dy) * width + x + dx)) if 0 <= x + dx < width else False
                   for dx in (-1, 0, 1) for dy in (-1, 0, 1))

    park = {1: 0, 2: 0, 3: 0}
    for i, r in rows.items():
        only_river = r["flood_river"] == "1" and all(r[h] == "0" for h in OTHER_ZONES)
        if r["freed"] == "1" and only_river and interior(r):
            park[phase_of(inp, i)] += 1
    return {"phases": out, "cells": cells, "flood_park_scope_cells": park,
            "wet_rp10_or_rp100_outside_river_zone": odd}


def geojson(inp: dict, res: dict) -> dict:
    m = inp["meta"]
    west, north, px, width = m["west"], m["north"], m["pixel_deg"], inp["width"]

    def ring(x0, y0, x1, y1):
        lon0, lon1 = west + x0 * px + INSET, west + (x1 + 1) * px - INSET
        lat1, lat0 = north - y0 * px - INSET, north - (y1 + 1) * px + INSET
        r = [[lon0, lat0], [lon1, lat0], [lon1, lat1], [lon0, lat1], [lon0, lat0]]
        return [[[round(a, 7), round(b, 7)] for a, b in r]]

    feats = []
    for ph in res["phases"]:
        cs = res["cells"][ph["phase"]]
        feats.append({
            "type": "Feature", "id": f"phase-{ph['phase']}",
            "geometry": {"type": "MultiPolygon",
                         "coordinates": [ring(*r) for r in rectangles(cs, width)]},
            "properties": {k: v for k, v in ph.items()},
        })
    return {"type": "FeatureCollection", "name": "valencia_plan_v0e_move_phases",
            "receipt_ids": sorted(CALLS.values()), "features": feats}


def register(res: dict, out: Path) -> dict:
    measures = [
        ("residents", "residents_moved", "residents", "Residents of plan v0e who move out in phase {p} ({t}).", 0),
        ("built_area_m2", "built_m2", "m2", "Built surface today on the cells that phase {p} empties ({t}).", -3),
        ("cleared_area_m2", "cleared_area_m2", "m2", "Land that phase {p} frees ({t}), whole 100 m cells.", -3),
        ("move_distance_mean_m", "move_distance_mean_m", "m",
         "Mean straight-line move of the residents who move in phase {p} ({t}).", -1),
    ]
    inputs = [rel(GRID_A), rel(GRID_B), rel(GRID_RP), "plan/cells.csv", "plan/plan_meta.json"]
    nums = []
    for ph in res["phases"]:
        p = ph["phase"]
        for measure, key, unit, text, rnd in measures:
            nums.append({
                "id": f"valencia.plan_phases.phase{p}.{measure}",
                "unit": unit,
                "text": text.format(p=p, t=ph["title"]),
                "source": {"kind": "script", "script": SCRIPT, "command": COMMAND,
                           "inputs": inputs, "call_ids": sorted(CALLS.values()),
                           "step": ("phase 1 if the river-zone cell has depth > 0 in flood_river_rp10, "
                                    "phase 2 if > 0 in flood_river_rp100, else phase 3; moves from the "
                                    "replayed v0e allocation"),
                           "output": rel(out), "path": f"phases[phase={p}].{key}", "round": rnd},
            })
    return {"area": "plan_phases", "numbers": nums}


def main(argv) -> int:
    inp = load_inputs()
    plan_meta = json.loads((PLAN / "plan_meta.json").read_text(encoding="utf-8"))
    rp = replay(inp)
    check = check_replay(inp, rp, plan_meta)
    res = build(inp, rp)
    out = PLAN / "phases.json"
    doc = {
        "about": ("Move phases of plan v0e by return period of the river flood, same rule as the "
                  "flood park stages. Move distances from a replay of the v0e allocation that "
                  "reproduces plan/cells.csv; plan.build is not re-run."),
        "command": COMMAND,
        "inputs": {"grid_people_hazards": {"call_id": CALLS["people"], "path": rel(GRID_A)},
                   "grid_land": {"call_id": CALLS["land"], "path": rel(GRID_B)},
                   "grid_return_periods": {"call_id": CALLS["return_periods"], "path": rel(GRID_RP)},
                   "edge_shares": {"call_id": CALLS["bbox"], "path": "plan/cells.csv (inside_share)"},
                   "plan": ["plan/cells.csv", "plan/plan_meta.json"]},
        "rule": {1: TITLES[1], 2: TITLES[2], 3: TITLES[3],
                 "note": ("A cell counts for phase 1 or 2 only if it is in the river zone "
                          "(flood_river in_zone > 0), as for the flood park stages. Edge cells move "
                          "their residents but are not freed, so they add residents and no cleared land.")},
        "replay_check": check,
        "wet_rp10_or_rp100_outside_river_zone": res["wet_rp10_or_rp100_outside_river_zone"],
        "flood_park_scope_cells": {
            "cells": res["flood_park_scope_cells"],
            "note": ("The same rule on the flood park's own set (freed, river zone only, fully inside) "
                     "gives the stage cell counts of features/flood_park.geojson."),
        },
        "phases": res["phases"],
    }
    out.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    (PLAN / "phases.geojson").write_text(json.dumps(geojson(inp, res)) + "\n", encoding="utf-8")
    frag = ROOT / "data/numbers.d/plan_phases.json"
    frag.write_text(json.dumps(register(res, out), indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"replay_check": check, "phases": res["phases"]}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
