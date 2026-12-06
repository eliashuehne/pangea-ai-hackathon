"""City Health: composite scoring, missing data, the Valencia fixture, the API and
the PostGIS commit/cache path (gated on TEST_DATABASE_URL like test_history.py)."""

import json
import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from twin_api.health import models as M
from twin_api.health import state_loader as sl
from twin_api.health.engine import RECIPE, evaluate_city_health
from twin_api.health.utopia import generate_utopia_proposal
from twin_api.main import app

EXAMPLES = Path(__file__).resolve().parents[2] / "contracts/examples"
PREFIX = "healthtest-"


@pytest.fixture(scope="module")
def baseline():
    return sl.load_from_fixture(None, "valencia", "baseline")


@pytest.fixture(scope="module")
def plan():
    return sl.load_from_fixture(None, "valencia", "proposals/utopia")


# ---------------------------------------------------------------- contracts


@pytest.mark.parametrize("name,model", [
    ("health-evaluation.json", M.CityHealthEvaluation),
    ("health-evaluate-request.json", M.EvaluateRequest),
    ("auto-utopia-request.json", M.AutoUtopiaRequest),
    ("auto-utopia-response.json", M.AutoUtopiaResponse),
])
def test_examples_validate(name, model):
    model.model_validate(json.loads((EXAMPLES / name).read_text(encoding="utf-8")))


# ---------------------------------------------------------------- scoring


def test_composite_formula():
    from twin_api.health.engine import PILLAR_WEIGHTS

    scores = {"life_safety": 100, "lifelines": 100, "energy_grid": 100, "climate_heat": 100,
              "livability_carbon": 10}
    w = sum(PILLAR_WEIGHTS.values())
    mean = sum(PILLAR_WEIGHTS[k] * s for k, s in scores.items()) / w
    overall = round(0.65 * mean + 0.35 * min(scores.values()), 1)
    # The spec's worked example says the cap is about 62; with its own weights
    # (livability 0.15) the exact value is 59.7.
    assert overall == 59.7
    assert overall < 70.0  # a collapsed pillar caps the score far below 100


def test_missing_layer_marks_metric_unavailable(baseline):
    snap = sl.load_from_fixture(None, "valencia", "baseline")
    snap.layers.pop("osm.railways", None)
    snap.layers.pop("osm.substations", None)
    ev = evaluate_city_health(snap)
    metrics = {mt.key: mt for p in ev.pillars for mt in p.metrics}
    assert metrics["livability.transit_400m"].available is False
    assert metrics["livability.transit_400m"].unavailable_reason
    assert metrics["energy.substations_safe"].available is False
    assert ev.data_coverage < 1.0
    assert all(mt.receipt_ids for p in ev.pillars for mt in p.metrics if mt.available)


# ---------------------------------------------------------------- Valencia fixture


def test_baseline_locks_fail_on_zones(baseline):
    ev = evaluate_city_health(baseline)
    lock = {l.key: l for l in ev.locks}
    assert lock["no_resident_in_zone"].ok is False
    assert lock["everyone_stays"].ok is True
    assert ev.locks_passed is False
    assert ev.compliant_score == 0.0
    assert ev.headline_impact.exposed_baseline > 0


def test_valencia_plan_passes_all_locks(baseline, plan):
    ev = evaluate_city_health(plan, baseline)
    assert ev.locks_passed, [(l.key, l.detail) for l in ev.locks if not l.ok]
    assert ev.compliant_score == ev.overall_score
    assert ev.headline_impact.people_saved > 0


def test_utopia_keeps_all_residents(baseline):
    state, features, stats = generate_utopia_proposal(baseline)
    assert round(sum(state.res)) == round(sum(snap_res(baseline)))
    assert stats["residents_moved"] + stats["unplaced_residents"] == stats["residents_exposed_today"]
    assert stats["unplaced_residents"] == 0
    assert stats["interventions"] == len(features)
    snap2 = sl.load_from_fixture(None, "valencia", "baseline")
    snap2.proposal_state = state
    ev = evaluate_city_health(snap2, baseline)
    zone_lock = {l.key: l for l in ev.locks}
    assert zone_lock["no_resident_in_zone"].ok
    assert zone_lock["everyone_stays"].ok


def snap_res(snap):
    import math

    return [v for v in snap.grids["grid.hazards"].bands["population"] if not math.isnan(v)]


# ---------------------------------------------------------------- API (fixture)


def test_health_api_fixture(monkeypatch):
    monkeypatch.setenv("TWIN_DATA_SOURCE", "fixture")
    with TestClient(app) as c:
        refs = c.get("/api/v1/projects/valencia/health/refs")
        assert refs.status_code == 200
        names = {r["name"] for r in refs.json()["refs"]}
        assert {"baseline", "proposals/utopia"} <= names

        got = c.get("/api/v1/projects/valencia/evaluations", params={"ref": "baseline"})
        assert got.status_code == 200
        ev = M.CityHealthEvaluation.model_validate(got.json())
        assert ev.project_id == "valencia" and not ev.locks_passed

        posted = c.post("/api/v1/projects/valencia/evaluations",
                        json={"ref": "proposals/utopia", "compare_to": "baseline"})
        assert posted.status_code == 200
        plan_ev = M.CityHealthEvaluation.model_validate(posted.json())
        assert plan_ev.locks_passed

        auto = c.post("/api/v1/projects/valencia/proposals/auto",
                      json={"source_ref": "baseline", "target_branch": "proposals/test-auto"})
        assert auto.status_code == 200
        out = M.AutoUtopiaResponse.model_validate(auto.json())
        assert out.stats["unplaced_residents"] == 0
        assert next(l.ok for l in out.evaluation.locks if l.key == "no_resident_in_zone")

        assert c.get("/api/v1/projects/nowhere/evaluations").status_code == 404


# ---------------------------------------------------------------- PostGIS


@pytest.fixture
def database(monkeypatch):
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("set TEST_DATABASE_URL to a disposable PostGIS database")
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.delenv("TWIN_DATA_SOURCE", raising=False)
    subprocess.run([sys.executable, "-m", "twin_api.init_db"], check=True, timeout=120)
    from twin_api.jobs import _engine

    engine = _engine()
    yield engine
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM projects WHERE id LIKE :p"), {"p": PREFIX + "%"})


def test_commit_state_and_derivation_cache(database, tmp_path):
    from twin_api.history import commits as write
    from twin_api.history import query
    from twin_api.workflow.store import publish_revision

    project_id = PREFIX + uuid.uuid4().hex[:8]
    with database.begin() as connection:
        connection.execute(text("INSERT INTO projects (id, name, status) VALUES (:id, 'Health test', 'ready')"),
                           {"id": project_id})
    layer = tmp_path / "osm.buildings.geojson"
    layer.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [
            [[0, 0], [0.001, 0], [0.001, 0.001], [0, 0.001], [0, 0]]]},
         "properties": {"id": "b1", "num_floors": 3}},
    ]}))
    publish_revision(database, project_id, None, data_version="test", receipt_ids=["call-a"],
                     feature_layers=[("osm.buildings", "Buildings", ["call-a"], layer)], numbers=[])

    with database.begin() as connection:
        base = query.resolve(connection, project_id, "baseline")
        square = {"type": "Polygon", "coordinates": [
            [[0.01, 0.01], [0.02, 0.01], [0.02, 0.02], [0.01, 0.02], [0.01, 0.01]]]}
        commit = write.commit_state(
            connection, project_id, "proposals/auto-test", base,
            layers={"proposal.interventions": [
                {"geometry": square, "properties": {"kind": "relocation_district", "cells": 1}}]},
            blobs={"blobs/proposal.state": (b'{"schema":1}', "application/json")},
            author=write.Author("agent", "test"), message="test proposal",
            receipt_ids=["call-a"])
        # A second commit on a stale base must fail.
        with pytest.raises(write.StaleBase):
            write.commit_state(connection, project_id, "proposals/auto-test", base,
                               layers={}, blobs={}, author=write.Author("agent", "test"),
                               message="stale")
        # The blob entry survives compare and state contents.
        diff = query.diff_trees(connection, project_id,
                                query.root_of(connection, project_id, base).hash,
                                query.root_of(connection, project_id, commit).hash)
        paths = {c.path for c in diff}
        assert {"layers/proposal.interventions", "blobs/proposal.state"} <= paths
        assert all(p == "blobs/proposal.state" or p.startswith("layers/proposal.interventions") for p in paths)
        query.state_contents(connection, project_id, commit)

        # The derivation cache stores an evaluation and returns it on the second call.
        from twin_api.health.derive import _lookup, _params_hash, _store

        ev = evaluate_city_health(sl.load_from_fixture(None, "valencia", "baseline"))
        tree_hash = query.root_of(connection, project_id, commit).hash
        params = {"compare_to_tree": tree_hash.hex()}
        _store(connection, project_id, bytes(tree_hash), bytes(commit), params, ev)
        cached = _lookup(connection, project_id, bytes(tree_hash), _params_hash(params))
        assert cached is not None
        back = M.CityHealthEvaluation.model_validate_json(cached)
        assert back.overall_score == ev.overall_score
        n_numbers = connection.scalar(
            text("SELECT count(*) FROM derived_numbers WHERE project_id = :p"), {"p": project_id})
        assert n_numbers > 0
