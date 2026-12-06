"""Long moves of plan v0e checked against the 20 m cut of plan v1.

Plan v0e moves whole 100 m cells. The residents of the southern cells have more
than 10 km to the nearest receiving cell. This module asks, with the 10 m
lattice and the 20 m margin of plan v1 (``twin_api.plan.cut``):

* how many of them could stay on the safe part of their own cell (v1 keeps a
  share of the residents by the building footprint on the kept sub-cells,
  capped at today's density or the density cap),
* whether a v1 receiving cell (at least 50 kept sub-cells, built surface, and
  land cover on the kept part at least half built-up and under half green)
  is nearer than the nearest v0e receiving cell,
* whether any allowed land is nearer: a kept 10 m sub-cell with an OSM
  building footprint whose 20 m land-cover pixel is at least half built-up
  and under half green.

Distances are between 100 m cell centres, the metric of plan.build. The plan
geometry on main is not changed; this is a report.

Usage (from backend/): uv run python -m twin_api.plan.long_moves
Writes plan/long_moves.json and data/numbers.d/plan_long_moves.json.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

from ..paths import REPO_ROOT as ROOT
from ..systems.common import point_in_multipolygon
from . import cut as cutmod
from . import phases

PLAN = ROOT / "plan"
SCRIPT = "backend/twin_api/plan/long_moves.py"
COMMAND = "cd backend && uv run python -m twin_api.plan.long_moves"
LONG_M = 10000.0
PROTECTED = ROOT / "data/raw/856950611c608c50_export-features-protected-areas.geojson"
PROTECTED_CALL = "856950611c608c50"


def protected_areas() -> list:
    """(name, multipolygon, bbox) of the protected areas in the city export."""
    out = []
    for f in json.loads(PROTECTED.read_text(encoding="utf-8"))["features"]:
        g = f["geometry"]
        mp = [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]
        xs = [p[0] for poly in mp for p in poly[0]]
        ys = [p[1] for poly in mp for p in poly[0]]
        out.append((f["properties"].get("name") or f["properties"].get("class") or "unnamed", mp,
                    (min(xs), min(ys), max(xs), max(ys))))
    return out
BUCKETS = [(0, 1000), (1000, 2000), (2000, 5000), (5000, 10000), (10000, 15000), (15000, None)]


def rel(p: Path) -> str:
    return str(Path(p).resolve().relative_to(ROOT.resolve()))


def bucket_of(d: float) -> str:
    for a, b in BUCKETS:
        if a <= d < (b or float("inf")):
            return f"{a}-{b}" if b else f"{a}+"
    raise ValueError(d)


def analyse(inp: dict, rp: dict, cut: dict) -> dict:
    W, n = inp["width"], inp["n"]
    pop, built, inside = inp["pop"], inp["built"], inp["inside"]
    lat = cut["lat"]
    cap = rp["cap"]
    m = inp["meta"]
    px = m["pixel_deg"]
    lat0 = math.radians(m["north"] - inp["height"] * px / 2)
    kx, ky = px * 111320 * math.cos(lat0), px * 110574

    def dist(a, b):
        (ay, ax), (by, bx) = divmod(a, W), divmod(b, W)
        return math.hypot((ax - bx) * kx, (ay - by) * ky)

    def lonlat(i):
        y, x = divmod(i, W)
        return [round(m["west"] + (x + 0.5) * px, 5), round(m["north"] - (y + 0.5) * px, 5)]

    sub_area_m2 = lambda i: phases.area_ha(inp, i) * 1e4 / cutmod.SUB ** 2  # noqa: E731
    foot = cut["foot"]
    v1_receive, allowed, allowed_subs = [], {}, {}
    n_kept, kept = [0] * n, {}
    for i in range(n):
        if not inside[i]:
            continue
        ks = cutmod.kept_subcells(cut, i)
        n_kept[i] = len(ks)
        if not ks:
            continue
        kept[i] = ks
        lcs = [cut["lc_at"](s) for s in ks]
        ok = [s for s, lc in zip(ks, lcs) if foot[s] and lc and lc[0] >= 0.5 and lc[1] < 0.5]
        if ok:
            allowed[i] = len(ok)
            allowed_subs[i] = ok
        if built[i] <= 0 or len(ks) < cutmod.MIN_KEPT_TO_RECEIVE:
            continue
        if len(ks) == cutmod.SUB ** 2:
            good = inp["builtup"][i] >= 0.5 and inp["green"][i] < 0.5
        else:
            have = [lc for lc in lcs if lc]
            bu = sum(lc[0] for lc in have) / len(have) if have else 0.0
            gr = sum(lc[1] for lc in have) / len(have) if have else 1.0
            good = bu >= 0.5 and gr < 0.5
        if good:
            v1_receive.append(i)

    long = sorted((s for s in rp["sources"] if rp["nearest_m"][s] > LONG_M), key=lambda s: -rp["nearest_m"][s])
    rows = []
    for s in long:
        ks = kept.get(s, [])
        if len(ks) == cutmod.SUB ** 2:
            share = 1.0
        elif not ks:
            share = 0.0
        else:
            y, x = divmod(s, W)
            total_f = sum(foot[yy * lat.SX + xx] for yy in range(y * 10, y * 10 + 10)
                          for xx in range(x * 10, x * 10 + 10))
            frac = len(ks) / 100
            f_foot = sum(foot[t] for t in ks) / total_f if total_f else frac
            ceiling = max(frac, cap * phases.area_ha(inp, s) * frac / pop[s])
            share = min(f_foot, ceiling)
        d_v1, r_v1 = min((dist(s, r), r) for r in v1_receive)
        d_al, r_al = min((dist(s, r), r) for r in allowed)
        rows.append({"cell": s, "lonlat": lonlat(s), "residents": pop[s],
                     "kept_subcells": len(ks), "stay_share": share,
                     "nearest_v0e_receiving_m": rp["nearest_m"][s],
                     "nearest_v1_receiving_m": d_v1, "nearest_v1_receiving_lonlat": lonlat(r_v1),
                     "nearest_allowed_land_m": d_al, "nearest_allowed_land_lonlat": lonlat(r_al),
                     "nearest_allowed_land_subcells": allowed[r_al]})

    total = sum(r["residents"] for r in rows)
    stay = sum(r["residents"] * r["stay_share"] for r in rows)
    nearer_v1 = [r for r in rows if r["nearest_v1_receiving_m"] < r["nearest_v0e_receiving_m"] - 1]
    nearer_al = [r for r in rows if r["nearest_allowed_land_m"] < r["nearest_v0e_receiving_m"] - 1]

    def by_bucket(key):
        out = {(f"{a}-{b}" if b else f"{a}+"): 0.0 for a, b in BUCKETS}
        for r in rows:
            out[bucket_of(r[key])] += r["residents"]
        return {k: round(v) for k, v in out.items()}

    # allowed land nearer than the v0e receiving cell of any long-move cell
    near_cells = {i for i in allowed if any(dist(r["cell"], i) < r["nearest_v0e_receiving_m"] - 1 for r in rows)}
    near_area = sum(allowed[i] * sub_area_m2(i) for i in near_cells)
    # safe land of any land cover (kept sub-cells) nearer than the v0e receiving cell
    near_safe = {i for i in kept if any(dist(r["cell"], i) < r["nearest_v0e_receiving_m"] - 1 for r in rows)}
    safe_area = sum(len(kept[i]) * sub_area_m2(i) for i in near_safe)
    safe_green = sum(len(kept[i]) * sub_area_m2(i) for i in near_safe if inp["green"][i] >= 0.5)
    for r in rows:
        r["nearest_safe_land_m"] = min(dist(r["cell"], i) for i in kept)
    # which of that land lies in a protected area (sub-cell centres)
    areas = protected_areas()
    def protected_m2(cells_subs: dict) -> dict:
        got = {}
        for i, subs in cells_subs.items():
            for t in subs:
                yy, xx = divmod(t, lat.SX)
                x, y = lat.west + (xx + 0.5) * lat.ps, lat.north - (yy + 0.5) * lat.ps
                for name, mp, (x0, y0, x1, y1) in areas:
                    if x0 <= x <= x1 and y0 <= y <= y1 and point_in_multipolygon(x, y, mp):
                        got[name] = got.get(name, 0.0) + sub_area_m2(i)
                        break
        return got

    prot = protected_m2({i: kept[i] for i in near_safe})
    prot_allowed = sum(protected_m2({i: allowed_subs[i] for i in near_cells}).values())
    groups = group_rows(rows, W)
    return {
        "long_move_threshold_m": LONG_M,
        "cells": len(rows),
        "residents": round(total),
        "residents_could_stay_v1_cut": round(stay),
        "cells_with_a_kept_part": sum(1 for r in rows if r["kept_subcells"] > 0),
        "kept_subcells": sum(r["kept_subcells"] for r in rows),
        "v1_receiving_cells_citywide": len(v1_receive),
        "cells_with_allowed_land_citywide": len(allowed),
        "residents_with_nearer_v1_receiving_cell": round(sum(r["residents"] for r in nearer_v1)),
        "residents_with_nearer_allowed_land": round(sum(r["residents"] for r in nearer_al)),
        "nearer_allowed_land": {
            "cells": len(near_cells),
            "area_m2": round(near_area),
            "residents_at_density_cap": round(near_area / 1e4 * cap),
            "area_in_protected_areas_m2": round(prot_allowed),
            "lonlat": [lonlat(i) for i in sorted(near_cells)][:50],
        },
        "nearer_safe_land": {
            "cells": len(near_safe),
            "area_m2": round(safe_area),
            "area_in_cells_at_least_half_green_m2": round(safe_green),
            "residents_at_density_cap": round(safe_area / 1e4 * cap),
            "area_in_protected_areas_m2": {k: round(v) for k, v in sorted(prot.items())},
            "area_outside_protected_areas_m2": round(safe_area - sum(prot.values())),
            "residents_at_density_cap_outside_protected_areas": round((safe_area - sum(prot.values())) / 1e4 * cap),
            "note": "kept sub-cells of any land cover; building there would need new footprint on green land",
        },
        "residents_by_nearest_safe_land_m": by_bucket("nearest_safe_land_m"),
        "residents_by_nearest_v0e_receiving_m": by_bucket("nearest_v0e_receiving_m"),
        "residents_by_nearest_v1_receiving_m": by_bucket("nearest_v1_receiving_m"),
        "residents_by_nearest_allowed_land_m": by_bucket("nearest_allowed_land_m"),
        "groups": groups,
        "rows": rows,
    }


def group_rows(rows: list, W: int) -> list:
    """Long-move cells joined into settlements: cells within 3 cells of each other."""
    left = {r["cell"]: r for r in rows}
    groups = []
    while left:
        seed = next(iter(left))
        todo, members = [seed], []
        while todo:
            c = todo.pop()
            if c not in left:
                continue
            members.append(left.pop(c))
            cy, cx = divmod(c, W)
            todo.extend(o for o in list(left) if abs(o // W - cy) <= 3 and abs(o % W - cx) <= 3)
        res = sum(r["residents"] for r in members)
        if res < 1:
            continue
        w = [(r["residents"], r) for r in members]
        groups.append({
            "cells": len(members),
            "residents": round(res),
            "lonlat": [round(sum(a * r["lonlat"][0] for a, r in w) / res, 5),
                       round(sum(a * r["lonlat"][1] for a, r in w) / res, 5)],
            "residents_could_stay_v1_cut": round(sum(r["residents"] * r["stay_share"] for r in members)),
            "nearest_v0e_receiving_m": [round(min(r["nearest_v0e_receiving_m"] for r in members)),
                                        round(max(r["nearest_v0e_receiving_m"] for r in members))],
            "nearest_v1_receiving_m": [round(min(r["nearest_v1_receiving_m"] for r in members)),
                                       round(max(r["nearest_v1_receiving_m"] for r in members))],
            "nearest_allowed_land_m": [round(min(r["nearest_allowed_land_m"] for r in members)),
                                       round(max(r["nearest_allowed_land_m"] for r in members))],
        })
    return sorted(groups, key=lambda g: -g["residents"])


def register(res: dict, out: Path) -> dict:
    inputs = sorted({rel(phases.GRID_A), rel(phases.GRID_B), rel(cutmod.GRID_50), rel(cutmod.GRID_20N),
                     rel(cutmod.GRID_20S), rel(cutmod.BUILDINGS), rel(PROTECTED), "plan/cells.csv", "plan/plan_meta.json"})
    calls = sorted(set(cutmod.CALLS.values()) | {phases.CALLS["bbox"], PROTECTED_CALL})

    def entry(seg, unit, text, path, step, rnd):
        return {"id": f"valencia.plan_long_moves.{seg}", "unit": unit, "text": text,
                "source": {"kind": "script", "script": SCRIPT, "command": COMMAND, "inputs": inputs,
                           "call_ids": calls, "step": step, "output": rel(out), "path": path, "round": rnd}}

    return {"area": "plan_long_moves", "numbers": [
        entry("over_10km.residents", "residents",
              "Residents of plan v0e whose nearest receiving cell is more than 10 km away.",
              "residents", "sum of population over v0e source cells with nearest receiving cell > 10 km", 0),
        entry("over_10km.stay_v1_residents", "residents",
              "Of those residents, the ones the 20 m cut of plan v1 would let stay on the safe part of their own cell.",
              "residents_could_stay_v1_cut", "population x v1 stay share (footprint on kept sub-cells, capped)", 0),
        entry("over_10km.nearer_v1_receiving_residents", "residents",
              "Of those residents, the ones with a plan v1 receiving cell nearer than their nearest v0e receiving cell.",
              "residents_with_nearer_v1_receiving_cell", "cell-centre distances; v1 receiving rule", 0),
        entry("over_10km.nearer_allowed_land_residents", "residents",
              "Of those residents, the ones with allowed built land nearer than their nearest v0e receiving cell.",
              "residents_with_nearer_allowed_land",
              "allowed = kept 10 m sub-cell with a building footprint, 20 m land cover >= 0.5 built-up, < 0.5 green", 0),
        entry("over_10km.nearer_allowed_area_m2", "m2",
              "Area of the allowed built land nearer to those residents than their nearest v0e receiving cell.",
              "nearer_allowed_land.area_m2", "kept sub-cells with footprint and built-up land cover", -2),
        entry("over_10km.nearer_allowed_capacity_residents", "residents",
              "Residents that the nearer allowed built land could hold at the density cap of plan v0e.",
              "nearer_allowed_land.residents_at_density_cap", "area x density cap", 0),
        entry("over_10km.nearer_safe_area_m2", "m2",
              "Safe land of any land cover nearer to those residents than their nearest v0e receiving cell.",
              "nearer_safe_land.area_m2", "kept sub-cells of the v1 cut, any land cover", -3),
        entry("over_10km.nearer_safe_unprotected_area_m2", "m2",
              "Part of that nearer safe land that lies outside the protected areas of the city export.",
              "nearer_safe_land.area_outside_protected_areas_m2", "sub-cell centres outside every protected area", -3),
        entry("over_10km.nearer_safe_capacity_residents", "residents",
              "Residents that the nearer safe land of any land cover could hold at the density cap of plan v0e.",
              "nearer_safe_land.residents_at_density_cap", "area x density cap", -1),
    ]}


def main(argv) -> int:
    inp = phases.load_inputs()
    rp = phases.replay(inp)
    phases.check_replay(inp, rp, json.loads((PLAN / "plan_meta.json").read_text(encoding="utf-8")))
    cut = cutmod.build()
    res = analyse(inp, rp, cut)
    out = PLAN / "long_moves.json"
    doc = {
        "about": ("Residents of plan v0e with more than 10 km to the nearest receiving cell, checked against "
                  "the 20 m cut of plan v1: who could stay, and whether receiving cells or allowed built land "
                  "lie nearer. A report; plan/districts.geojson is not changed."),
        "command": COMMAND,
        "inputs": {**cutmod.CALLS, "protected_areas": PROTECTED_CALL},
        "rules": {
            "stay": "v1: share of residents = footprint on the kept sub-cells / footprint of the cell, at most "
                    "max(kept share, density cap x kept area / residents)",
            "v1_receiving_cell": "built surface > 0, at least 50 of 100 sub-cells kept, land cover of the kept part "
                                 ">= 0.5 built-up and < 0.5 green (100 m values for whole cells)",
            "allowed_land": "kept sub-cell (outside every zone plus 20 m margin, deep inside the boundary) with an "
                            "OSM building footprint and a 20 m land-cover pixel >= 0.5 built-up and < 0.5 green",
            "distance": "between 100 m cell centres, as in plan.build",
        },
        "zone_mask": cut["zone_info"],
        **{k: v for k, v in res.items() if k != "rows"},
        "rows": [{k: (round(v, 3) if isinstance(v, float) else v) for k, v in r.items() if k != "cell"}
                 for r in res["rows"]],
    }
    out.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    (ROOT / "data/numbers.d/plan_long_moves.json").write_text(
        json.dumps(register(res, out), indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in doc.items() if k not in ("rows", "rules", "inputs")}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
