"""Impact model: contracts, the unchanged plan, scenarios, locks, delta evaluation, speed."""
import json
import random
import time

import pytest
from fastapi.testclient import TestClient

from twin_api.impact import kpis as K
from twin_api.impact import models as M
from twin_api.impact.actions import ActionError, Scenario, apply_action, build_scenario, relocate, room
from twin_api.impact.engine import evaluate, model_doc, objects_doc
from twin_api.impact.locks import check, kpi_lock_ok
from twin_api.impact.state import HAZARDS, get_state
from twin_api.paths import REPO_ROOT
from twin_api.plan.build import fill_nearest, serve_order

EXAMPLES = REPO_ROOT / "contracts/examples"


@pytest.fixture(scope="module")
def state():
    s = get_state("valencia")
    K.prepare(s)
    return s


def kpi(out, key):
    return next(k for k in out["kpis"] if k["key"] == key)


def lock(out, key):
    return next(lk for lk in out["locks"] if lk["key"] == key)


def rect(state, cells):
    """Polygon around a block of cells, a little inside the cell edges."""
    xs = [i % state.w for i in cells]
    ys = [i // state.w for i in cells]
    e = state.px * 0.01
    lon0, lon1 = state.west + min(xs) * state.px + e, state.west + (max(xs) + 1) * state.px - e
    lat1, lat0 = state.north - min(ys) * state.px - e, state.north - (max(ys) + 1) * state.px + e
    return {"type": "Polygon", "coordinates": [[[lon0, lat0], [lon1, lat0], [lon1, lat1], [lon0, lat1], [lon0, lat0]]]}


def find_block(state, ok, size=3, skip=0):
    """Top-left first block of size x size cells that all pass ok(i)."""
    found = 0
    for y in range(state.h - size):
        for x in range(state.w - size):
            cells = [(y + dy) * state.w + x + dx for dy in range(size) for dx in range(size)]
            if all(state.inside[i] and ok(i) for i in cells):
                if found == skip:
                    return cells
                found += 1
    raise AssertionError("no block found")


def residential(state):
    return lambda i: state.plan["res"][i] > 100 and not state.any_zone[i] and not state.edge[i]


# ---------------------------------------------------------------- contracts

@pytest.mark.parametrize("name,model", [
    ("impact-model.json", M.ImpactModel),
    ("impact-objects.json", M.ImpactObjects),
    ("impact-evaluate-request.json", M.EvaluateRequest),
    ("impact-evaluation.json", M.Evaluation),
    ("impact-optimize-request.json", M.OptimizeRequest),
    ("impact-optimization.json", M.Optimization),
])
def test_examples_validate(name, model):
    model.model_validate(json.loads((EXAMPLES / name).read_text(encoding="utf-8")))


def test_model_and_objects_validate(state):
    doc = M.ImpactModel.model_validate(model_doc(state))
    assert doc.grid.cells == 19219
    assert doc.grid.width * doc.grid.height >= doc.grid.cells
    by_type = {o.key: o for o in doc.object_types}
    assert by_type["housing"].ha_per_unit == pytest.approx(1 / 313.5, rel=1e-4)
    assert by_type["solar_field"].ha_per_unit == pytest.approx(1.156, rel=1e-3)
    calibrated = {k.key: k.calibration for k in doc.kpis if k.calibration}
    assert {"green.area_ha", "green_access.share", "transit.share_400m", "energy.cooling_peak_mw",
            "heat.residents_in_heat_cells"} <= set(calibrated)
    phase2 = [k for k in doc.kpis if k.phase == 2]
    computed = {"heat.residents_near_park_cooling", "services.school_share", "services.health_share",
                "build.embodied_co2_t"}
    assert {k.key for k in phase2 if k.available} == computed
    assert all(k.unavailable_reason for k in phase2 if not k.available)
    fire = next(k for k in phase2 if k.key == "services.fire_share")
    assert not fire.available and "fire_response_radius_m" in fire.unavailable_reason
    assert {a.key for a in doc.assumptions} >= {"school_walk_radius_m", "health_walk_radius_m",
                                                 "park_cooling_distance_m", "embodied_co2_kg_per_m2_new_residential"}
    objs = M.ImpactObjects.model_validate(objects_doc(state))
    types = {o.type for o in objs.objects}
    assert {"park", "housing", "shelter", "solar_field", "wetland"} <= types


def test_receipts_are_in_the_call_log(state):
    logged = set()
    for line in (REPO_ROOT / "data/calllog.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                logged.add(json.loads(line).get("call_id"))
            except ValueError:
                pass
    used = {c for sp in state._specs for c in sp["receipt_ids"]}
    assert used and used <= logged, sorted(used - logged)


# ---------------------------------------------------------------- the unchanged plan

def test_unchanged_plan_reproduces_the_repo(state):
    out = evaluate(state, {"actions": []})
    M.Evaluation.model_validate(out)
    assert kpi(out, "residents.total")["scenario"] == 860025
    for h in HAZARDS:
        assert kpi(out, f"zone_residents.{h}")["scenario"] == 0
        assert kpi(out, f"zone_built_m2.{h}")["scenario"] == 0
    gb = json.loads((REPO_ROOT / "plan/green_balance.json").read_text())["balance"]
    assert kpi(out, "green.area_ha")["plan"] == gb["green_plan_ha"] == 7859.9
    assert kpi(out, "green.area_ha")["today"] == gb["green_today_ha"]
    assert kpi(out, "green.biomass_t")["plan"] == gb["biomass_plan_mgc"]
    transit = {n["id"]: n["value"] for n in json.loads((REPO_ROOT / "data/numbers.d/transit.json").read_text())["numbers"]}
    assert kpi(out, "transit.share_400m")["plan"] == transit["valencia.transit.metro_and_tram_400m.plan_share"] == 0.633
    assert kpi(out, "transit.share_400m")["today"] == transit["valencia.transit.metro_and_tram_400m.today_share"]
    assert kpi(out, "energy.cooling_peak_mw")["plan"] == 1414.8
    shade = json.loads((REPO_ROOT / "data/numbers.d/shade.json").read_text())["numbers"]
    heat = next(row for row in shade if row["id"] == "valencia.shade.total.residents_in_heat_cells")
    assert kpi(out, "heat.residents_in_heat_cells")["plan"] == heat["value"]
    assert kpi(out, "shelter.share_500m")["plan"] == 1.0
    assert kpi(out, "green_access.share")["plan"] == round(610986 / 860025, 4)  # plan v0f: valencia.green_access.plan.residents_within_300m
    for k in out["kpis"]:
        if k["effect"] != "unavailable":
            assert k["delta"] == 0 and k["effect"] == "same", k
    assert all(lk["ok"] for lk in out["locks"])
    assert out["relocations"]["residents"] == 0
    assert out["changed_cells"]["features"] == []


def _shift(c, d):
    if isinstance(c[0], (int, float)):
        return [c[0] + d, c[1] + d]
    return [_shift(x, d) for x in c]


def test_score_of_the_fp_s1_move(state):
    """Move of flood_park:FP-S1 by +0.012 degrees in longitude and latitude (score rules of
    docs/impact-model.md, section 5: floor area scaled by the city's floor area after the
    plan, relocation.mean_m and the fixed-value locks not scored)."""
    g = state.objects["flood_park:FP-S1"]["geometry"]
    to = {"type": g["type"], "coordinates": _shift(g["coordinates"], 0.012)}
    out = evaluate(state, {"actions": [{"id": "a", "kind": "move", "object_type": "park",
                                        "object_id": "flood_park:FP-S1", "to": to}]})
    # phase 1 alone gave heat +1.00, energy +3.01, total -29.7 (orchestrator check, 5 December);
    # park cooling (+8.29), solar yield (-12.29), school (-5.62) and primary care (-2.25) join their groups
    # values on plan v0f (PR 157); on v0e they were population -16.16, green 1.23, heat 4.64,
    # mobility -4.83, services -3.93, total -37.6
    expected = {"population": -16.36, "construction": -13.90, "green": 1.42, "heat": 5.19,
                "energy": -4.64, "mobility": -6.78, "emergency": 0.0, "services": -6.53}
    for grp, v in expected.items():
        assert out["score"]["by_group"][grp] == pytest.approx(v, abs=0.1), grp
    assert out["score"]["total"] == pytest.approx(-41.6, abs=0.1)
    doc = {k["key"]: k for k in model_doc(state)["kpis"]}
    for key in ("relocation.mean_m", "residents.total", "density.cells_over_cap"):
        assert doc[key]["scored"] is False and doc[key]["scale"] is None
    for key in ("relocation.residents", "green.area_ha", "green.biomass_t", "build.new_floor_m2"):
        assert doc[key]["scored"] is True
    assert doc["build.new_floor_m2"]["scale"] == pytest.approx(866300)


def test_zone_today_equals_the_register(state):
    """Today in each counted zone is check_city's count (call 9924905561477caa) from the register;
    plan and scenario use the stricter cell rule, which the definition states."""
    reg = {e["id"]: e for e in json.loads((REPO_ROOT / "data/numbers.json").read_text())["numbers"]}
    out = evaluate(state, {"actions": []})
    doc = {k["key"]: k for k in model_doc(state)["kpis"]}
    for h in HAZARDS:
        for key, suffix in ((f"zone_residents.{h}", "residents_in_zone"), (f"zone_built_m2.{h}", "built_m2_in_zone")):
            e = reg[f"valencia.today.{h}.{suffix}"]
            assert e["call_id"] == "9924905561477caa"
            assert kpi(out, key)["today"] == e["value"], key
            assert "9924905561477caa" in doc[key]["receipt_ids"]
            assert "cells that touch" in doc[key]["label"] and "check_city" in doc[key]["definition"]
    assert kpi(out, "zone_residents.flood_river")["today"] == 83230
    assert kpi(out, "zone_built_m2.flood_river")["today"] == 2892620
    assert doc["zone_built_m2.flood_river"]["lock"]["max"] == 2892620


def test_model_calibration_against_modules(state):
    """The 100 m model reproduces the modules on the unchanged plan where it uses their rule exactly."""
    cal = {k["key"]: k["calibration"] for k in model_doc(state)["kpis"] if k["calibration"]}
    assert cal["energy.cooling_peak_mw"]["model_value"] == cal["energy.cooling_peak_mw"]["module_value"]
    assert abs(cal["green.area_ha"]["model_value"] - 7839.5) < 0.2  # grid basis; module plan - today = model plan - grid today
    assert abs(cal["heat.residents_in_heat_cells"]["model_value"] / 314398 - 1) < 0.03
    assert abs(cal["transit.share_400m"]["model_value"] - 0.633) < 0.02
    out = evaluate(state, {"actions": []})
    assert kpi(out, "transit.share_400m")["today"] == 0.5881


# ---------------------------------------------------------------- scenarios

def test_park_move_relocates_by_the_plan_rule(state):
    target = find_block(state, residential(state))
    req = {"actions": [{"id": "a1", "kind": "move", "object_type": "wetland",
                        "object_id": "wetland:SH-W-07-10", "to": rect(state, target)}]}
    out = evaluate(state, req)
    M.Evaluation.model_validate(out)
    assert kpi(out, "residents.total")["scenario"] == 860025
    displaced = sum(state.plan["res"][i] for i in target)
    assert out["relocations"]["residents"] == round(displaced)
    assert kpi(out, "relocation.residents")["effect"] == "worse"
    assert lock(out, "no_resident_in_zone")["ok"] and lock(out, "density_cap")["ok"]
    assert lock(out, "everyone_stays")["ok"]
    after = {f["properties"]["x"] + f["properties"]["y"] * state.w: f["properties"]
             for f in out["changed_cells"]["features"]}
    for i in target:
        assert after[i]["use_after"] == "wetland" and after[i]["residents_after"] == 0
    origin = state.object_cells("wetland:SH-W-07-10")
    assert all(after[i]["use_after"] == "bare" for i in origin)  # the origin is in the river zone
    assert out["explanations"]


def test_housing_move_swaps_and_keeps_everyone(state):
    district = "district:D-06-10"
    origin = state.object_cells(district)
    target = find_block(state, lambda i: (not state.any_zone[i] and not state.edge[i]
                                          and state.plan["res"][i] < 1 and i not in set(origin)), size=4)
    req = {"actions": [{"id": "h1", "kind": "move", "object_type": "housing", "object_id": district,
                        "to": rect(state, target)}]}
    out = evaluate(state, req)
    M.Evaluation.model_validate(out)
    assert kpi(out, "residents.total")["scenario"] == 860025
    assert lock(out, "everyone_stays")["ok"] and lock(out, "density_cap")["ok"]
    assert out["relocations"]["residents"] >= round(sum(state.plan["res"][i] for i in origin)) - 1
    assert kpi(out, "build.new_floor_m2")["delta"] > 0


def test_housing_into_the_river_zone_moves_nobody_into_the_zone(state):
    """Cells that touch a counted zone never get residents. The largest district of the plan in plan/,
    moved onto zone cells, leaves its homes, and its residents move once, by the plan's rule, to
    safe cells; before the fix they moved into the river zone."""
    target = find_block(state, lambda i: state.zone["flood_river"][i] and not state.edge[i])
    district = max((o for o in state.objects if o.startswith("district:")),
                   key=lambda o: (sum(state.plan["res"][i] for i in state.object_cells(o)), o))
    residents = sum(state.plan["res"][i] for i in state.object_cells(district))
    req = {"actions": [{"id": "h1", "kind": "move", "object_type": "housing", "object_id": district,
                        "to": rect(state, target)}]}
    out = evaluate(state, req)
    for h in HAZARDS:
        for pre in ("zone_residents", "zone_built_m2"):
            row = kpi(out, f"{pre}.{h}")
            assert row["scenario"] <= row["plan"], (pre, h)
    for key in ("no_resident_in_zone", "exposure_not_above_plan", "everyone_stays", "density_cap"):
        assert lock(out, key)["ok"], key
    assert kpi(out, "residents.total")["scenario"] == 860025
    assert out["relocations"]["residents"] == round(residents)
    assert any("counted zone" in e and "Nobody moves into those cells" in e for e in out["explanations"])
    after = {f["properties"]["x"] + f["properties"]["y"] * state.w: f["properties"]
             for f in out["changed_cells"]["features"]}
    assert all(after.get(i, {"residents_after": 0})["residents_after"] == 0 for i in target)


def _park_block_with_buildings(state, avoid):
    """First 3 x 3 block outside every counted zone and the edge whose cells are parks or huerta in
    the plan and hold at least 100 m2 of built area together."""
    for y in range(state.h - 3):
        for x in range(state.w - 3):
            cells = [(y + dy) * state.w + x + dx for dy in range(3) for dx in range(3)]
            if (all(state.inside[i] and not state.any_zone[i] and not state.edge[i] and i not in avoid
                    and state.plan["use"][i] in ("park", "huerta") for i in cells)
                    and sum(state.plan["built"][i] for i in cells) >= 100):
                return cells
    raise AssertionError("no block found")


def test_swap_builds_nothing_in_a_counted_zone(state):
    """Moving wetland SH-W-07-10 (the review's probe; with a later plan that lacks it, the first wetland
    that lies wholly in the river zone) onto parks with a little built area: the swap gives the
    origin the target's green but none of its buildings. Before the fix the target's built area
    went to the river zone (136 m2 for this block in plan v0e) and the lock against today stayed
    green."""
    wetlands = [o for o in sorted(state.objects) if o.startswith("wetland:")
                and all(state.zone["flood_river"][i] for i in state.object_cells(o))]
    oid = "wetland:SH-W-07-10" if "wetland:SH-W-07-10" in wetlands else wetlands[0]
    origin = state.object_cells(oid)
    target = _park_block_with_buildings(state, set(origin))
    req = {"actions": [{"id": "w", "kind": "move", "object_type": "wetland", "object_id": oid,
                        "to": rect(state, target)}]}
    out = evaluate(state, req)
    for h in HAZARDS:
        row = kpi(out, f"zone_built_m2.{h}")
        assert row["scenario"] <= row["plan"] and row["lock_ok"], h
    assert lock(out, "exposure_not_above_plan")["ok"] and lock(out, "built_not_more_exposed")["ok"]
    assert any("not rebuilt" in e for e in out["explanations"])
    scn = build_scenario(state, req["actions"])
    for i in origin:
        assert scn.get("built", i) <= state.plan["built"][i] and scn.get("res", i) <= state.plan["res"][i]
        assert scn.get("green", i) > 0  # the target's green does move to the origin


def test_plan_lock_catches_exposure_that_today_allows(state):
    """exposure_not_above_plan compares each zone with the housing plan in plan/ (named by its version
    in plan/plan_meta.json): 500 m2 more in the river zone stays far below today's 2,892,620 m2,
    so only the lock against the plan breaks."""
    rows = {r["key"]: r for r in K.report(state, Scenario(state))}
    key = "zone_built_m2.flood_river"
    plan = rows[key]["plan"]
    rows[key] = dict(rows[key], scenario=plan + 500)
    res = {lk["key"]: lk for lk in check(state, rows)}
    assert res["built_not_more_exposed"]["ok"]
    lk = res["exposure_not_above_plan"]
    assert not lk["ok"] and "river flood zone" in lk["detail"]
    assert lk["value"] == round(plan + 500) and lk["limit"] == round(plan)
    assert not kpi_lock_ok(rows[key], {k: r["ok"] for k, r in res.items()})
    name = f"plan {state.plan_meta['version']}"
    assert name in lk["detail"]
    info = {i["key"]: i for i in model_doc(state)["locks"]}
    assert name in info["exposure_not_above_plan"]["label"] and name in info["exposure_not_above_plan"]["rule"]


def test_no_action_puts_buildings_or_residents_into_a_zone(state):
    """Random places, moves and conversions anywhere in the city, zones included: no cell that touches
    a counted zone ends with more residents or built area than in the housing plan in plan/, and the
    lock against the plan holds."""
    rng = random.Random(23)
    cells = [i for i in state.cells if not state.edge[i]]
    zone_cells = [i for i in cells if state.any_zone[i]]
    movable = [o for o in state.objects if o.startswith(("wetland:", "district:", "flood_park:FP-OB"))]
    checked = 0
    for k in range(40):
        c = rng.choice(zone_cells if k % 2 else cells)
        y, x = divmod(c, state.w)
        size = rng.randint(1, 3)
        block = [(y + dy) * state.w + x + dx for dy in range(size) for dx in range(size)
                 if 0 <= y + dy < state.h and 0 <= x + dx < state.w and state.inside[(y + dy) * state.w + x + dx]]
        kind = rng.choice(["move", "move", "housing", "park", "wetland", "convert"])
        if kind == "move":
            oid = rng.choice(movable)
            act = {"id": "a", "kind": "move", "object_id": oid, "to_cells": block}
        elif kind == "convert":
            act = {"id": "a", "kind": "convert", "use": rng.choice(["park", "huerta", "facility", "residential"]),
                   "to": rect(state, block)}
        else:
            act = {"id": "a", "kind": "place", "object_type": kind, "to_cells": block, "size": 2000}
        try:
            scn = build_scenario(state, [act])
        except ActionError:
            continue
        for i in scn.changed:
            if state.any_zone[i]:
                assert scn.get("res", i) <= state.plan["res"][i] + 1e-9, (act, i)
                assert scn.get("built", i) <= state.plan["built"][i] + 1e-9, (act, i)
        rows = {r["key"]: r for r in K.report(state, scn)}
        assert next(lk for lk in check(state, rows) if lk["key"] == "exposure_not_above_plan")["ok"], act
        checked += 1
    assert checked >= 30


def test_new_housing_block_breaks_everyone_stays(state):
    target = find_block(state, lambda i: state.eligible[i] and room_plan(state, i) > 50)
    req = {"actions": [{"id": "h2", "kind": "place", "object_type": "housing", "size": 500,
                        "to": rect(state, target)}]}
    out = evaluate(state, req)
    assert not lock(out, "everyone_stays")["ok"]
    assert kpi(out, "residents.total")["scenario"] == 860525
    assert not kpi(out, "residents.total")["lock_ok"]


def room_plan(state, i):
    return state.cap * state.area_ha[i] - state.plan["res"][i]


def test_clearing_green_land_breaks_greener_than_today(state):
    s = state
    south = {"type": "Polygon", "coordinates": [[[s.west, s.north - s.h * s.px], [s.west + s.w * s.px, s.north - s.h * s.px],
                                                  [s.west + s.w * s.px, 39.36], [s.west, 39.36],
                                                  [s.west, s.north - s.h * s.px]]]}
    out = evaluate(state, {"actions": [{"id": "c1", "kind": "convert", "use": "bare", "to": south}],
                           "include_cells": False})
    assert not lock(out, "greener_than_today")["ok"]
    assert kpi(out, "green.area_ha")["scenario"] < kpi(out, "green.area_ha")["today"]
    assert not kpi(out, "green.area_ha")["lock_ok"]
    assert out["changed_cells"] is None


def test_density_and_exposure_locks_report(state):
    rows = {r["key"]: r for r in K.report(state, Scenario(state))}
    rows["density.cells_over_cap"] = dict(rows["density.cells_over_cap"], scenario=3.0)
    rows["zone_built_m2.wildfire"] = dict(rows["zone_built_m2.wildfire"],
                                          scenario=rows["zone_built_m2.wildfire"]["today"] + 1000)
    res = {lk["key"]: lk for lk in check(state, rows)}
    assert not res["density_cap"]["ok"] and "3 receiving cells" in res["density_cap"]["detail"]
    assert not res["built_not_more_exposed"]["ok"] and "wildfire" in res["built_not_more_exposed"]["detail"]


def test_shelter_place_and_remove(state):
    sid = next(iter(state.shelter_sites))
    out = evaluate(state, {"actions": [{"id": "s1", "kind": "remove", "object_type": "shelter",
                                        "object_id": f"shelter:{sid}"}]})
    assert kpi(out, "shelter.share_500m")["scenario"] <= 1.0
    assert kpi(out, "residents.total")["scenario"] == 860025


# ---------------------------------------------------------------- delta evaluation and the relocation rule

def random_actions(state, rng):
    cells = [i for i in state.cells if not state.edge[i]]
    acts = []
    for k in range(rng.randint(1, 3)):
        c = rng.choice(cells)
        size = rng.randint(1, 3)
        y, x = divmod(c, state.w)
        block = [(y + dy) * state.w + x + dx for dy in range(size) for dx in range(size)
                 if 0 <= y + dy < state.h and 0 <= x + dx < state.w and state.inside[(y + dy) * state.w + x + dx]]
        kind = rng.choice(["park", "wetland", "solar_field", "shelter", "housing_move", "convert", "remove_shelter"])
        poly = rect(state, block)
        if kind == "housing_move":
            did = rng.choice([o for o in state.objects if o.startswith("district:")])
            acts.append({"id": f"a{k}", "kind": "move", "object_type": "housing", "object_id": did, "to": poly})
        elif kind == "convert":
            acts.append({"id": f"a{k}", "kind": "convert", "use": rng.choice(["bare", "huerta", "park"]), "to": poly})
        elif kind == "remove_shelter":
            sid = rng.choice(list(state.shelter_sites))
            acts.append({"id": f"a{k}", "kind": "remove", "object_type": "shelter", "object_id": f"shelter:{sid}"})
        elif kind == "solar_field":  # fields stand only on the land systems/energy.py allows: remove one
            gid = rng.choice([o for o in state.objects if o.startswith("solar:")])
            acts.append({"id": f"a{k}", "kind": "remove", "object_type": "solar_field", "object_id": gid})
        else:
            acts.append({"id": f"a{k}", "kind": "place", "object_type": kind, "to": poly, "size": 1000})
    return acts


def test_delta_equals_full_evaluation(state):
    rng = random.Random(11)
    for _ in range(12):
        scn = build_scenario(state, random_actions(state, rng))
        fast, full = K.model_values(state, scn), K.model_values_full(state, scn)
        for key, (t, p, sc) in full.items():
            ft, fp, fsc = fast[key]
            assert fsc == pytest.approx(sc, rel=1e-9, abs=1e-6), key
            assert fp == pytest.approx(p, rel=1e-9, abs=1e-6), key


def test_relocation_matches_the_plan_rule_with_a_full_sort(state):
    target = find_block(state, residential(state), size=4, skip=3)
    scn = Scenario(state)
    apply_action(scn, {"id": "p", "kind": "place", "object_type": "park", "to": rect(state, target)})
    need = {i: v for i, v in scn.displaced.items() if v > 1e-9}
    assert need
    receive = [r for r in state.cells if state.eligible[r] and r not in scn.blocked
               and scn.get("green", r) < 0.5]
    rooms = {r: room(scn, r) for r in receive}
    order, _ = serve_order(sorted(need), need, receive, state.w, state.kx, state.ky)
    legs, left = fill_nearest(order, need, receive, rooms, state.w, state.kx, state.ky)
    relocate(scn)
    got = sorted((a, b, round(r, 6)) for a, b, r, _ in scn.moves)
    want = sorted((a, b, round(r, 6)) for a, b, r, _ in legs)
    assert got == want and not left


def test_evaluate_is_fast_on_the_full_grid(state):
    target = find_block(state, residential(state), skip=5)
    req = {"actions": [{"id": "a1", "kind": "move", "object_type": "park", "object_id": "flood_park:FP-OB",
                        "to": rect(state, target)}]}
    evaluate(state, req)  # rasterizes the park once
    best = min(_timed(state, req) for _ in range(3))
    assert best < 0.3, best


def _timed(state, req):
    t = time.perf_counter()
    evaluate(state, req)
    return time.perf_counter() - t


# ---------------------------------------------------------------- API

@pytest.fixture
def client(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("TWIN_DATA_SOURCE", "fixture")
    from twin_api.main import app
    with TestClient(app) as c:
        yield c


def test_api_endpoints(client, state):
    r = client.get("/api/v1/projects/valencia/impact/model")
    assert r.status_code == 200 and r.json()["grid"]["cells"] == 19219
    r = client.get("/api/v1/projects/valencia/impact/objects")
    assert r.status_code == 200 and r.json()["objects"]
    body = json.loads((EXAMPLES / "impact-evaluate-request.json").read_text())
    r = client.post("/api/v1/projects/valencia/impact/evaluate", json=body)
    assert r.status_code == 200, r.text
    M.Evaluation.model_validate(r.json())
    assert client.get("/api/v1/projects/nowhere/impact/model").status_code == 404
    bad = {"actions": [{"kind": "move", "object_id": "park:none", "to": body["actions"][0]["to"]}]}
    assert client.post("/api/v1/projects/valencia/impact/evaluate", json=bad).status_code == 422
