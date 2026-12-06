"""Score of a scenario (docs/impact-model.md, section 5).

For each scored parameter k, d_k = sign_k * (scenario_k - plan_k) / scale_k.
scale_k is fixed: 1 % of the plan's city total for counts, areas and loads, 0.01 for
shares, one cell side (100 m) for distances, 1 % of the plan's receiving cells for the
cell count, and for the floor area to build 1 % of the city's whole floor area after the
plan (register id <project>.energy.floor_area.cooled_km2). A group's score is the mean of
its d_k; the total is the weighted sum of the group scores. Not scored: safety (its
parameters are locks), the locks with a fixed value (residents.total,
density.cells_over_cap) and relocation.mean_m (relocation.residents scores the move).
"""
from __future__ import annotations

import math

from .kpis import WEIGHTED, register_value

SIGN = {"higher": 1.0, "lower": -1.0}


def floor_area_scale(state) -> float:
    """1 % of the city's whole floor area after the plan, in m2 (systems/energy.py via the register)."""
    km2, _ = register_value(f"{state.project_id}.energy.floor_area.cooled_km2")
    return 0.01 * km2 * 1e6


def scale(state, row: dict) -> float | None:
    sp = row["spec"]
    key, unit = sp["key"], sp["unit"]
    if key == "build.new_floor_m2":
        return floor_area_scale(state)
    if unit == "share":
        return 0.01
    if unit == "m":
        return 100.0
    if unit == "cells":
        return max(1.0, 0.01 * state.plan_meta["receiving_cells_used"])
    if unit == "residents":
        return 0.01 * state.population
    plan = row.get("plan")
    if plan:
        return abs(0.01 * plan)
    return None


def d_k(state, row: dict) -> float | None:
    if not row["available"] or row["scenario"] is None or row["plan"] is None:
        return None
    sp = row["spec"]
    if not sp.get("scored", True):
        return None
    sc = scale(state, row)
    if not sc:
        return None
    diff = row["scenario"] - row["plan"]
    if sp["better"] == "equal":
        return -abs(diff) / sc
    if sp["better"] not in SIGN:
        return None
    return SIGN[sp["better"]] * diff / sc


def group_weights(weights: dict | None) -> dict:
    """Weight 1 for every scored group, replaced by the request's weights. A weight that is NaN
    or infinite is an ``ActionError`` (HTTP 422): it would make every score NaN. The request
    models leave such values to this check, because the API's own answer to a rejected NaN
    repeats the value and cannot be written as JSON."""
    from .actions import ActionError
    w = {g: 1.0 for g in WEIGHTED}
    for g, v in (weights or {}).items():
        if g in w and v is not None:
            if not math.isfinite(float(v)):
                raise ActionError(f"the weight of {g} is not a finite number")
            w[g] = float(v)
    return w


def score(state, rows: list[dict], weights: dict | None) -> dict:
    w = group_weights(weights)
    groups = {g: [] for g in WEIGHTED}
    for row in rows:
        g = row["spec"]["group"]
        if g not in groups:
            continue
        d = d_k(state, row)
        if d is not None:
            groups[g].append(d)
    by_group = {g: (round(sum(v) / len(v), 4) + 0.0 if v else None) for g, v in groups.items()}
    total = sum(w[g] * x for g, x in by_group.items() if x is not None)
    return {"total": round(total, 4), "by_group": by_group, "weights": w}


def total_fast(state, rows: list[dict], weights: dict) -> float:
    """Unrounded total for the optimizer."""
    groups = {}
    for row in rows:
        g = row["spec"]["group"]
        if g not in weights:
            continue
        d = d_k(state, row)
        if d is not None:
            groups.setdefault(g, []).append(d)
    return sum(weights[g] * sum(v) / len(v) for g, v in groups.items())
