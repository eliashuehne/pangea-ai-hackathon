import json

import pytest

from twin_api.paths import REPO_ROOT
from twin_api.plan import phases

PLAN_META = json.loads((REPO_ROOT / "plan/plan_meta.json").read_text())


@pytest.fixture(scope="module")
def computed():
    inp = phases.load_inputs()
    rp = phases.replay(inp)
    return inp, rp, phases.build(inp, rp)


def test_replay_reproduces_plan_v0e(computed):
    inp, rp, _ = computed
    check = phases.check_replay(inp, rp, PLAN_META)  # raises if a cell or a total differs
    assert check["residents_moved"] == PLAN_META["residents_moved"]
    assert check["worst_cell_difference_residents"] <= 0.01


def test_phases_add_up_to_the_plan(computed):
    _, _, res = computed
    ph = res["phases"]
    assert [p["phase"] for p in ph] == [1, 2, 3]
    assert abs(sum(p["residents_moved"] for p in ph) - PLAN_META["residents_moved"]) <= 2
    assert abs(sum(p["cleared_area_m2"] for p in ph) - PLAN_META["freed_area_m2"]) <= 3
    assert abs(sum(p["cleared_built_m2"] for p in ph) - PLAN_META["freed_built_m2_before"]) <= 3
    # edge cells move residents but free no land, and they are never phase 1 or 2
    assert ph[0]["edge_cells"] == ph[1]["edge_cells"] == 0
    assert ph[2]["edge_residents"] == PLAN_META["residents_moved_from_safe_edge_cells"]


def test_phase_rule_matches_the_flood_park_stages(computed):
    _, _, res = computed
    park = REPO_ROOT / "features/flood_park.geojson"
    if not park.is_file():
        pytest.skip("features/flood_park.geojson not built")
    stages = {f["properties"]["id"]: f["properties"]["cells"]
              for f in json.loads(park.read_text())["features"] if f["properties"]["id"].startswith("FP-S")}
    assert res["flood_park_scope_cells"] == {1: stages["FP-S1"], 2: stages["FP-S2"], 3: stages["FP-S3"]}


def test_committed_output_is_current(computed):
    _, _, res = computed
    doc = json.loads((REPO_ROOT / "plan/phases.json").read_text())
    assert doc["phases"] == res["phases"]
    frag = json.loads((REPO_ROOT / "data/numbers.d/plan_phases.json").read_text())
    assert frag["area"] == "plan_phases"
    for e in frag["numbers"]:
        assert e["id"].startswith("valencia.plan_phases.phase")
        assert set(e["source"]["call_ids"]) >= {"6b9539797ece4388", "9c59901d217b616d"}
