"""Tests of the impact optimizer (docs/impact-model.md, section 5)."""
import base64
import itertools
import json
import math
import random

import pytest
from fastapi.testclient import TestClient

from twin_api.impact import kpis as K
from twin_api.impact import models as M
from twin_api.impact.actions import Scenario, apply_action, build_scenario, relocate
from twin_api.impact.engine import evaluate
from twin_api.impact.optimize import MAX_NEW_CELLS, Search, footprint_cells, optimize
from twin_api.impact.state import get_state
from twin_api.paths import REPO_ROOT

EXAMPLES = REPO_ROOT / "contracts/examples"
RING = [(dx, dy) for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dx or dy]


@pytest.fixture(scope="module")
def state():
    s = get_state("valencia")
    K.prepare(s)
    return s


@pytest.fixture(scope="module")
def park(state):
    return optimize(state, {"object_type": "park", "size": 10, "top_k": 4, "min_separation_m": 800})


def test_delta_equals_full_for_optimizer_footprints(state):
    """Compact park and solar footprints next to existing green (the merge-only path of the
    green access count) and on built land: delta evaluation equals the full pass."""
    rng = random.Random(5)
    se = Search(state, {"object_type": "park", "size": 6})
    near_green = [i for i in state.cells if se.allowed[i] and state.plan["green"][i] < 0.5
                  and any(state.plan["green"][j] >= 0.5 for j in state.neighbours(i, RING))]
    built = [i for i in state.cells if se.allowed[i] and state.plan["res"][i] > 50]
    for otype, pool in (("park", near_green), ("park", built), ("wetland", near_green), ("housing", built)):
        for _ in range(4):
            cells = se.compact(rng.choice(pool))
            scn = build_scenario(state, [{"id": "t", "kind": "place", "object_type": otype,
                                          "to_cells": cells, "size": 4}])
            fast, full = K.model_values(state, scn), K.model_values_full(state, scn)
            for key, (_t, p, sc) in full.items():
                assert fast[key][2] == pytest.approx(sc, rel=1e-9, abs=1e-6), (otype, key)
                assert fast[key][1] == pytest.approx(p, rel=1e-9, abs=1e-6), (otype, key)


def test_park_candidates_hold_on_full_evaluation(state, park):
    M.Optimization.model_validate(park)
    assert park["method"]["elapsed_ms"] < 10000
    cands = park["candidates"]
    assert len(cands) == 4 and [c["rank"] for c in cands] == [1, 2, 3, 4]
    assert all(cands[k]["score"] >= cands[k + 1]["score"] for k in range(3))
    for c in cands:
        assert c["locks_ok"] and c["verified"] is False and c["receipt"] is None
        out = evaluate(state, {"actions": [{"id": "c", "kind": "place", "object_type": "park",
                                            "to": c["geometry"], "size": 10}]})
        assert out["score"]["total"] == pytest.approx(c["score"], abs=1e-3)
        assert all(lk["ok"] for lk in out["locks"])
        assert any(k["key"] == "green.area_ha" and k["delta"] > 0 for k in out["kpis"])
    # candidates are at least min_separation_m apart (centre to centre)
    centres = []
    for c in cands:
        cells = state.rasterize(c["geometry"])
        assert len(cells) == footprint_cells(state, "park", 10)
        centres.append((sum(i % state.w for i in cells) / len(cells) * state.kx,
                        sum(i // state.w for i in cells) / len(cells) * state.ky))
    for a in range(len(centres)):
        for b in range(a + 1, len(centres)):
            assert math.dist(centres[a], centres[b]) >= 800


def test_suitability_surface_encoding(state, park):
    sur = park["suitability"]
    raw = base64.b64decode(sur["data"])
    assert len(raw) == sur["width"] * sur["height"] == state.n
    se = Search(state, {"object_type": "park", "size": 10})
    for i in range(state.n):
        if not se.allowed[i]:
            assert raw[i] == 0
    assert max(raw) == 255 and sur["encoding"]["score_max"] >= sur["encoding"]["score_min"]
    assert sur["extent"][0] < 0 < sur["extent"][2] and sur["extent"][1] < 0 < sur["extent"][3]


def test_exclude_and_zone_rules(state):
    se = Search(state, {"object_type": "housing", "size": 1000})
    assert not any(se.allowed[i] for i in state.cells if state.any_zone[i])
    se = Search(state, {"object_type": "park", "size": 5})
    assert any(se.allowed[i] for i in state.cells if state.any_zone[i])
    x0, y0 = state.west + 60 * state.px, state.north - 150 * state.px
    box = {"type": "Polygon", "coordinates": [[[x0, y0 - 0.05], [x0 + 0.05, y0 - 0.05], [x0 + 0.05, y0],
                                               [x0, y0], [x0, y0 - 0.05]]]}
    se = Search(state, {"object_type": "park", "size": 5, "exclude": box})
    assert not any(se.allowed[i] for i in state.rasterize(box))


def test_new_housing_is_never_proposed(state):
    out = optimize(state, {"object_type": "housing", "size": 500, "top_k": 2, "min_separation_m": 500})
    M.Optimization.model_validate(out)
    assert out["candidates"] == []
    assert any("everyone-stays" in n for n in out["notes"])


def test_housing_move_keeps_the_district_size(state):
    out = optimize(state, {"object_type": "housing", "size": 25338, "move_object_id": "district:D-06-10",
                           "top_k": 2, "min_separation_m": 1000})
    M.Optimization.model_validate(out)
    n = len(state.object_cells("district:D-06-10"))
    origin = set(state.object_cells("district:D-06-10"))
    for c in out["candidates"]:
        cells = state.rasterize(c["geometry"])
        assert len(cells) == n and not origin & set(cells)
        assert not any(state.any_zone[i] for i in cells)


@pytest.fixture
def client(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("TWIN_DATA_SOURCE", "fixture")
    from twin_api.main import app
    with TestClient(app) as c:
        yield c


def test_api_optimize(client):
    body = json.loads((EXAMPLES / "impact-optimize-request.json").read_text())
    r = client.post("/api/v1/projects/valencia/impact/optimize", json=body)
    assert r.status_code == 200, r.text
    out = M.Optimization.model_validate(r.json())
    assert out.candidates and out.method.elapsed_ms < 10000
    bad = dict(body, move_object_id="park:none")
    assert client.post("/api/v1/projects/valencia/impact/optimize", json=bad).status_code == 422


def test_solar_field_candidates_move_nobody(state):
    """Planner fields use the ground solar rule of systems/energy.py without its resident step."""
    free = [i for i in state.cells if state.solar_ok[i] and state.plan["use"][i] != "solar"]
    assert len(free) > 13
    out = optimize(state, {"object_type": "solar_field", "size": 10, "top_k": 3, "min_separation_m": 500})
    M.Optimization.model_validate(out)
    assert out["candidates"] and out["method"]["elapsed_ms"] < 10000
    for c in out["candidates"]:
        cells = state.rasterize(c["geometry"])
        assert cells and all(state.solar_ok[i] and state.plan["use"][i] != "solar" for i in cells)
        ev = evaluate(state, {"actions": [{"id": "s", "kind": "place", "object_type": "solar_field",
                                           "to": c["geometry"], "size": 10}]})
        assert ev["relocations"]["residents"] == 0
        assert next(k for k in ev["kpis"] if k["key"] == "relocation.residents")["scenario"] == 0
        assert all(lk["ok"] for lk in ev["locks"])
        assert next(k for k in ev["kpis"] if k["key"] == "energy.solar_yield_gwh")["delta"] > 0
        assert ev["score"]["total"] == pytest.approx(c["score"], abs=1e-3)


def test_solar_field_on_an_inhabited_cell_moves_nobody(state):
    """In the plan no eligible cell keeps residents (the free cells are edge cells the plan empties),
    so the scenario puts 50 residents on one first: the field stands there and they stay."""
    cell = next(i for i in state.cells if state.solar_ok[i] and state.plan["use"][i] != "solar")
    scn = Scenario(state)
    scn.set("res", cell, 50.0)
    apply_action(scn, {"id": "s", "kind": "place", "object_type": "solar_field", "to_cells": [cell], "size": 1})
    relocate(scn)
    assert scn.get("use", cell) == "solar" and scn.get("res", cell) == 50.0
    assert not any(v > 1e-9 for v in scn.displaced.values()) and scn.moves == [] and scn.rule_moved == 0
    gid = next(o for o in state.objects if o.startswith("solar:"))
    ev = evaluate(state, {"actions": [{"id": "r", "kind": "remove", "object_id": gid}]})
    row = next(k for k in ev["kpis"] if k["key"] == "energy.solar_yield_gwh")
    assert row["delta"] == pytest.approx(-state.objects[gid]["mwh"] / 1000, abs=0.06)
    assert ev["relocations"]["residents"] == 0


def test_every_optimize_call_is_under_10_s(state):
    for req in ({"object_type": "wetland", "size": 8}, {"object_type": "shelter", "size": 500},
                {"object_type": "housing", "size": 25338, "move_object_id": "district:D-06-10"}):
        out = optimize(state, dict(req, top_k=3, min_separation_m=500))
        assert out["method"]["elapsed_ms"] < 10000, req


class _SlowClock:
    """time.perf_counter of a machine on which every evaluation of the optimizer takes 50 ms,
    10 to 100 times longer than on the team's laptops."""

    def __init__(self):
        self.t = 0.0

    def perf_counter(self):
        return self.t


def test_same_request_same_result_on_a_slow_machine(state, monkeypatch):
    """No step of the search reads the clock: the same request gives the same surface, candidates
    and notes on a slow machine; only method.elapsed_ms differs. The previous version took the
    lattice stride and four cut-offs from the clock, and a quarter of the time budget gave five
    other candidates."""
    import twin_api.impact.optimize as O
    req = {"object_type": "park", "size": 5, "top_k": 3, "min_separation_m": 800}
    fast = optimize(state, req)
    clock = _SlowClock()
    score = O.Search.score

    def slow_score(self, cells):
        clock.t += 0.05
        return score(self, cells)

    monkeypatch.setattr(O, "time", clock)
    monkeypatch.setattr(O.Search, "score", slow_score)
    slow = optimize(state, req)
    slow_ms = slow["method"].pop("elapsed_ms")
    fast["method"].pop("elapsed_ms")
    assert slow == fast
    assert fast["candidates"]
    assert slow_ms >= 1000  # the clock ran slow: at least 20 evaluations of 50 ms


# ---------------------------------------------------------------- checks of 2026-12-06

def applied(state, req, geometry):
    """The action the planner sends when the player applies a candidate
    (web/src/twin/planner/store.ts, applyCandidate): a moved plan object goes from its own
    polygon to the candidate's, as a swap and without a size; a new object is placed with
    the size of the request."""
    oid = req.get("move_object_id")
    if oid:
        o = state.objects[oid]
        return {"id": "a1", "kind": "move", "object_type": o["type"], "object_id": oid, "from": o["geometry"],
                "to": geometry, "fill_origin": "swap", "size": None}
    return {"id": "a1", "kind": "place", "object_type": req["object_type"], "to": geometry, "size": req["size"]}


def test_move_score_does_not_depend_on_the_order_of_the_cells(state):
    """Two of these four cells are equally near the footprint's centroid. Before the fix the
    centre cell was the first of them in the list, so the same cells gave a total of 0.3171 in
    one order and 0.3241 in another, and a candidate could show a score the planner did not
    reproduce."""
    oid = "wetland:SH-W-11-10"
    se = Search(state, {"object_type": "wetland", "size": state.objects[oid]["size"], "move_object_id": oid})
    cells = [y * state.w + x for x, y in ((48, 112), (49, 113), (48, 114), (49, 115))]
    assert all(se.allowed[i] for i in cells)
    totals = {round(se.full(list(order))[0], 9) for order in itertools.permutations(cells)}
    assert len(totals) == 1


@pytest.mark.parametrize("oid, size", [("wetland:SH-W-11-10", None), ("district:D-12-00", None),
                                       ("solar:GS-01", 99.0)])
def test_move_candidates_score_as_the_planner_applies_them(state, oid, size):
    """Every candidate of a move shows the score, the locks and the parameter changes the
    planner gets when it applies it. A moved solar field keeps its own MWp: the size of the
    request (here 99) does not enter."""
    o = state.objects[oid]
    req = {"object_type": o["type"], "size": o["size"] if size is None else size, "move_object_id": oid,
           "top_k": 5, "min_separation_m": 500}
    out = optimize(state, req)
    assert out["candidates"]
    for c in out["candidates"]:
        ev = evaluate(state, {"actions": [applied(state, req, c["geometry"])]})
        assert ev["score"]["total"] == pytest.approx(c["score"], abs=2e-4), c["rank"]
        assert all(lk["ok"] for lk in ev["locks"])
        deltas = {k["key"]: k["delta"] for k in ev["kpis"]}
        assert all(deltas[d["key"]] == pytest.approx(d["delta"]) for d in c["kpi_deltas"])


def test_candidates_hold_on_a_full_pass(state):
    """A new park, a moved wetland and a moved district: the scenario of every candidate, built
    as the planner applies it, gives the same values by a full pass over all cells as by delta
    evaluation, holds every lock, keeps all residents and puts nobody in a counted zone."""
    wet, dis = "wetland:SH-W-07-10", "district:D-12-00"
    for req in ({"object_type": "park", "size": 5},
                {"object_type": "wetland", "size": state.objects[wet]["size"], "move_object_id": wet},
                {"object_type": "housing", "size": state.objects[dis]["size"], "move_object_id": dis}):
        req = dict(req, top_k=3, min_separation_m=500)
        out = optimize(state, req)
        assert out["candidates"], req
        for c in out["candidates"]:
            scn = build_scenario(state, [applied(state, req, c["geometry"])])
            fast, full = K.model_values(state, scn), K.model_values_full(state, scn)
            for key, (_t, _p, sc) in full.items():
                assert fast[key][2] == pytest.approx(sc, rel=1e-9, abs=1e-6), (req, key)
            rows = K.report(state, scn, model=full)
            from twin_api.impact.locks import check
            assert all(lk["ok"] for lk in check(state, {r["key"]: r for r in rows}))
            assert sum(scn.get("res", i) for i in state.cells) == pytest.approx(
                sum(state.plan["res"][i] for i in state.cells), abs=0.5)
            assert sum(scn.get("res", i) for i in state.cells if state.any_zone[i]) < 0.5


def test_a_request_the_search_cannot_run_is_declined(state, client):
    """Before the fix: a size of 10 million ha took the server's memory until the system killed
    the process, 3,000 ha ran for more than 6 minutes with the state lock held, an exclude that
    is a point gave HTTP 500, and a size of 0 or below gave candidates."""
    out = optimize(state, {"object_type": "park", "size": 1e7, "top_k": 3, "min_separation_m": 500})
    M.Optimization.model_validate(out)
    assert out["candidates"] == [] and out["method"]["elapsed_ms"] < 2000
    assert f"up to {MAX_NEW_CELLS} cells" in out["notes"][0]
    out = optimize(state, {"object_type": "wetland", "size": 3000})
    assert out["candidates"] == [] and out["method"]["elapsed_ms"] < 2000
    # the largest new park the search takes still answers in time
    largest = MAX_NEW_CELLS * state.kx * state.ky / 1e4
    out = optimize(state, {"object_type": "park", "size": largest, "top_k": 5, "min_separation_m": 500})
    assert out["candidates"] and out["method"]["elapsed_ms"] < 10000
    url = "/api/v1/projects/valencia/impact/optimize"
    body = {"object_type": "park", "size": 5, "top_k": 2}
    for bad in (dict(body, size=0), dict(body, size=-5),
                dict(body, exclude={"type": "Point", "coordinates": [-0.37, 39.47]}),
                dict(body, exclude={"type": "Polygon", "coordinates": [[]]}),
                dict(body, exclude={"type": "Polygon", "coordinates": "x"})):
        assert client.post(url, json=bad).status_code == 422, bad
    for raw in ('{"object_type": "park", "size": Infinity}', '{"object_type": "park", "size": NaN}',
                '{"object_type": "park", "size": 5, "weights": {"green": NaN}}'):
        r = client.post(url, content=raw, headers={"content-type": "application/json"})
        assert r.status_code == 422, raw
    r = client.post("/api/v1/projects/valencia/impact/evaluate", content='{"actions": [], "weights": {"heat": Infinity}}',
                    headers={"content-type": "application/json"})
    assert r.status_code == 422
    r = client.post("/api/v1/projects/valencia/impact/evaluate", json={"actions": [
        {"id": "a1", "kind": "place", "object_type": "park", "to": {"type": "Point", "coordinates": [0, 0]}, "size": 5}]})
    assert r.status_code == 422


def test_small_district_at_a_large_green_space_is_searched_in_time(state):
    """District D-11-22 is one cell at the green space of 2,892 cells; every evaluation of its
    move recomputes that green space. Before Search.work counted it, the search took 39 s."""
    oid = "district:D-11-22"
    out = optimize(state, {"object_type": "housing", "size": state.objects[oid]["size"], "move_object_id": oid,
                           "top_k": 5, "min_separation_m": 500})
    M.Optimization.model_validate(out)
    assert out["method"]["elapsed_ms"] < 10000


def test_drawn_surface_leaves_no_allowed_cell_blank_next_to_a_scored_one(state, park):
    """With a lattice, a cell whose own lattice cell has no score takes the nearest scored one.
    Before, 7 % of the allowed cells of a new 5 ha park and up to 44 % for a moved flood park
    were drawn as 0, the value for not allowed."""
    raw = base64.b64decode(park["suitability"]["data"])
    se = Search(state, {"object_type": "park", "size": 10})
    allowed = [i for i in state.cells if se.allowed[i]]
    assert sum(1 for i in allowed if raw[i]) >= 0.995 * len(allowed)
    assert not any(raw[i] for i in range(state.n) if not se.allowed[i])


def test_notes_say_when_no_place_improves_on_the_plan(state):
    """In the plan the 500 m reach of the shelter sites already covers the residents, so no place
    for another shelter changes a parameter; and every place for district D-06-10 scores below
    the plan. The answer says so instead of ranking such places without a word."""
    out = optimize(state, {"object_type": "shelter", "size": 2000, "top_k": 3, "min_separation_m": 500})
    assert all(c["score"] == 0 and not c["kpi_deltas"] for c in out["candidates"])
    assert any("changes a parameter" in n for n in out["notes"])
    out = optimize(state, {"object_type": "housing", "size": 25338, "move_object_id": "district:D-06-10",
                           "top_k": 2, "min_separation_m": 1000})
    assert out["candidates"][0]["score"] < 0
    assert any("below the 0 of the unchanged plan" in n for n in out["notes"])


def test_second_swap_search_raises_the_best_score_and_loses_no_place(state, monkeypatch):
    """The swap search over the whole frontier (Search.polish). Without it the best place for a new
    10 ha park scored 1.9174 and a search without budget found 3.3047. A footprint it improves is
    added next to the one it started from, so the best candidate never scores lower than before,
    and the search stays within its budget of cell evaluations."""
    import twin_api.impact.optimize as O
    wet = "wetland:SH-W-07-10"
    for req, gain in (({"object_type": "park", "size": 10}, 0.5),
                      ({"object_type": "wetland", "size": state.objects[wet]["size"], "move_object_id": wet}, 0.2),
                      ({"object_type": "park", "size": 1}, 0.0),
                      ({"object_type": "shelter", "size": 2000}, 0.0)):
        req = dict(req, top_k=5, min_separation_m=500)
        with monkeypatch.context() as m:
            m.setattr(O, "POLISH_WORK", 0)
            before = optimize(state, req)
        after = optimize(state, req)
        assert after["method"]["elapsed_ms"] < 10000
        assert len(after["candidates"]) >= len(before["candidates"])
        assert after["candidates"][0]["score"] >= before["candidates"][0]["score"] + gain, req
        assert (sum(c["score"] for c in after["candidates"])
                >= sum(c["score"] for c in before["candidates"]) - 1e-9), req
    # the budget holds: no more evaluations than it pays for, plus the full pass of one last cell
    se = Search(state, {"object_type": "park", "size": 5})
    fp = se.compact(next(i for i in state.cells if se.allowed[i] and state.plan["res"][i] > 50))
    start, cur = se.evaluations, se.score(fp)
    fp2, cur2 = se.polish(fp, cur, se.evaluations + 40)
    assert se.evaluations - start <= 41 and cur2 >= cur and len(fp2) == len(fp) == len(set(fp2))
