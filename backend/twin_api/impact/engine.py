"""Assemble the impact API answers: model, objects and evaluate."""
from __future__ import annotations

import time

from . import kpis as K
from .actions import build_scenario
from .locks import check, kpi_lock_ok, lock_info
from . import phase2 as P2
from .score import group_weights, scale, score
from .state import C_GRID, C_LAND, USES, CityState

OBJECT_TYPES = [
    {"key": "park", "label": "Park", "size_unit": "ha", "default_size": 5, "min_size": 1, "allowed_in_zone": True},
    {"key": "housing", "label": "Housing block", "size_unit": "residents", "default_size": 5000, "min_size": 100,
     "allowed_in_zone": False},
    {"key": "shelter", "label": "Shelter", "size_unit": "places", "default_size": 2000, "min_size": 100,
     "allowed_in_zone": False},
    {"key": "solar_field", "label": "Solar field", "size_unit": "MWp", "default_size": 10, "min_size": 1,
     "allowed_in_zone": False,
     "note": ("An overlay on the land the ground solar rule of systems/energy.py allows: residents stay and "
              "nobody moves. Planner fields may also stand on bare land and paved yards in inhabited cells; "
              "the plan's energy system uses only cells with at most 1 resident.")},
    {"key": "wetland", "label": "Retention wetland", "size_unit": "ha", "default_size": 10, "min_size": 1,
     "allowed_in_zone": True},
]
BASELINE = {"key": "plan_v0e", "label": "Housing plan v0e", "reference": "today"}


def model_doc(state: CityState) -> dict:
    K.prepare(state)
    rows = K.report(state, _empty(state))
    by_key = {r["key"]: r for r in rows}
    kpis = []
    for sp in state._specs:
        r = by_key[sp["key"]]
        kpis.append({
            "key": sp["key"], "group": sp["group"], "label": sp["label"], "unit": sp["unit"],
            "better": sp["better"], "phase": sp["phase"], "lock": sp["lock"],
            "receipt_ids": sp["receipt_ids"], "assumption_keys": sp["assumption_keys"],
            "available": r["available"], "unavailable_reason": r["reason"],
            "calibration": r["calibration"],
            "scale": scale(state, r) if r["available"] and sp.get("scored", True) else None,
            "definition": sp.get("definition"),
            "scored": sp.get("scored", True),
        })
    return {
        "project_id": state.project_id,
        "baseline": BASELINE,
        "grid": {"cell_m": 100, "cells": len(state.cells), "receipt_ids": [C_GRID, C_LAND],
                 "west": state.west, "north": state.north, "px_deg": state.px,
                 "width": state.w, "height": state.h, "cell_ha": round(cell_ha(state), 4)},
        "object_types": [dict(o, ha_per_unit=round(ha_per_unit(state, o["key"]), 6)) for o in OBJECT_TYPES],
        "action_kinds": ["place", "move", "convert", "remove"],
        "uses": USES,
        "groups": [{"key": g, "label": label, "weighted": w, "default_weight": 1.0 if w else None}
                   for g, label, w in K.GROUPS],
        "kpis": kpis,
        "locks": lock_info(state),
        "assumptions": P2.assumption_docs(),
    }


def cell_ha(state: CityState) -> float:
    """Area of one cell at the grid's middle latitude (cells are px_deg square in degrees)."""
    return state.kx * state.ky / 1e4


def ha_per_unit(state: CityState, otype: str) -> float:
    """Footprint per unit of size: parks and wetlands in ha; housing at the plan's density cap
    (plan/plan_meta.json); ground solar at systems/config.json kwp_per_m2_land per MWp; a shelter
    is one cell."""
    if otype in ("park", "wetland"):
        return 1.0
    if otype == "housing":
        return 1.0 / state.cap
    if otype == "solar_field":
        return 1000.0 / state.solar_kwp_per_m2_land / 1e4
    return cell_ha(state)


def objects_doc(state: CityState) -> dict:
    return {"project_id": state.project_id, "objects": [
        {"id": oid, "type": o["type"], "label": o["label"], "size": o["size"], "size_unit": o["size_unit"],
         "movable": True, "source": o["source"], "geometry": o["geometry"]}
        for oid, o in state.objects.items()]}


def _empty(state):
    from .actions import Scenario
    return Scenario(state)


def kpi_rows(state: CityState, scn) -> list[dict]:
    return K.report(state, scn)


def evaluate(state: CityState, req: dict) -> dict:
    t0 = time.perf_counter()
    K.prepare(state)
    group_weights(req.get("weights"))  # a weight that is no finite number is an ActionError
    scn = build_scenario(state, req.get("actions") or [])
    rows = K.report(state, scn)
    by_key = {r["key"]: r for r in rows}
    locks = check(state, by_key)
    lock_ok = {lk["key"]: lk["ok"] for lk in locks}
    kpis = []
    for r in rows:
        sp = r["spec"]
        d = sp["decimals"]
        if not r["available"]:
            kpis.append({"key": r["key"], "today": None, "plan": None, "scenario": None, "delta": None,
                         "delta_pct": None, "effect": "unavailable", "lock_ok": True,
                         "unavailable_reason": r["reason"]})
            continue
        today, plan, scen = (K.rounded(r["today"], d), K.rounded(r["plan"], d), K.rounded(r["scenario"], d))
        delta = K.rounded(r["scenario"] - r["plan"], d)
        pct = round(100 * (r["scenario"] - r["plan"]) / r["plan"], 2) if r["plan"] else None
        kpis.append({"key": r["key"], "today": today, "plan": plan, "scenario": scen, "delta": delta,
                     "delta_pct": pct, "effect": K.effect(sp["better"], delta, d),
                     "lock_ok": kpi_lock_ok(r, lock_ok)})
    sc = score(state, rows, req.get("weights"))
    moved = sum(m[2] for m in scn.moves)
    dist = sum(m[2] * m[3] for m in scn.moves)
    from .actions import flows
    relocations = {"residents": round(moved),
                   "mean_distance_m": round(dist / moved) if moved > 0 else 0,
                   "max_distance_m": round(max((m[3] for m in scn.moves if m[2] > 0.5), default=0)),
                   "flows": flows(scn)}
    receipts = sorted({c for r in rows if r["available"] for c in r["spec"]["receipt_ids"]})
    assumptions = sorted({a for r in rows if r["available"] for a in r["spec"]["assumption_keys"]})
    return {
        "project_id": state.project_id,
        "baseline": req.get("baseline") or BASELINE["key"],
        "kpis": kpis,
        "locks": locks,
        "score": sc,
        "relocations": relocations,
        "changed_cells": changed_cells(state, scn) if req.get("include_cells", True) else None,
        "explanations": explain(state, scn, rows, locks, relocations),
        "receipt_ids": receipts,
        "assumption_keys": assumptions,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000),
    }


def changed_cells(state: CityState, scn, limit: int = 5000) -> dict:
    feats = []
    for i in sorted(scn.changed)[:limit]:
        y, x = divmod(i, state.w)
        feats.append({"type": "Feature", "geometry": state.cell_polygon(i), "properties": {
            "x": x, "y": y,
            "use_before": state.plan["use"][i], "use_after": scn.get("use", i),
            "residents_before": round(state.plan["res"][i], 1), "residents_after": round(scn.get("res", i), 1),
            "green_share_before": round(state.plan["green"][i], 2),
            "green_share_after": round(scn.get("green", i), 2),
        }})
    return {"type": "FeatureCollection", "features": feats}


def _fmt(v, d):
    if v is None:
        return "n/a"
    if d == 0:
        return f"{round(v):,}"
    return f"{v:,.{d}f}"


def explain(state: CityState, scn, rows, locks, relocations) -> list[str]:
    out = list(scn.warnings) + list(scn.notes)
    if relocations["residents"]:
        rule = scn.rule_moved
        txt = (f"{relocations['residents']:,} residents move, {relocations['mean_distance_m']:,} m on average and "
               f"{relocations['max_distance_m']:,} m at most")
        if rule > 0.5:
            txt += (f"; {round(rule):,} of them by the plan's rule to the nearest safe, built, not green cells "
                    f"below {state.cap} residents per ha")
        out.append(txt + ".")
    if scn.unplaced > 0.5:
        out.append(f"{round(scn.unplaced):,} residents find no cell with room under the density cap and drop out of "
                   "the city, so the everyone-stays lock breaks.")
    if scn.added > 0.5:
        out.append(f"The new housing block adds {round(scn.added):,} residents to the city. The brief keeps the "
                   f"city at {state.population:,}; move a block instead of adding one to keep that lock.")
    ranked = []
    for r in rows:
        if not r["available"] or r["spec"]["group"] == "safety" or r["key"].startswith("relocation"):
            continue
        sc = scale(state, r)
        if not sc:
            continue
        d = r["scenario"] - r["plan"]
        if abs(d) / sc >= 0.005:
            ranked.append((abs(d) / sc, r, d))
    ranked.sort(key=lambda t: -t[0])
    for _, r, d in ranked[:4]:
        sp = r["spec"]
        eff = K.effect(sp["better"], K.rounded(d, sp["decimals"]), sp["decimals"])
        verb = {"better": "improves", "worse": "gets worse", "changed": "changes"}.get(eff, "changes")
        unit = "" if sp["unit"] == "share" else f" {sp['unit']}"
        out.append(f"{sp['label']} {verb}: {_fmt(r['plan'], sp['decimals'])}{unit} in the plan, "
                   f"{_fmt(r['scenario'], sp['decimals'])}{unit} in the scenario.")
    for lk in locks:
        if not lk["ok"]:
            out.append(f"Lock {lk['key']} breaks: {lk['detail']}")
    if not out:
        out.append("The scenario changes no parameter against the plan.")
    return out
