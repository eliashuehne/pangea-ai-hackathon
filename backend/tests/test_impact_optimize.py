"""Tests of the impact optimizer (docs/impact-model.md, section 5)."""
import base64
import json
import math
import random

import pytest
from fastapi.testclient import TestClient

from twin_api.impact import kpis as K
from twin_api.impact import models as M
from twin_api.impact.actions import Scenario, apply_action, build_scenario, relocate
from twin_api.impact.engine import evaluate
from twin_api.impact.optimize import Search, footprint_cells, optimize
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
