import json

import pytest

from twin_api.paths import REPO_ROOT
from twin_api.plan import capacity
from twin_api.systems.common import Grid, load_config

PLAN_META = json.loads((REPO_ROOT / "plan/plan_meta.json").read_text())
ENERGY = json.loads((REPO_ROOT / "systems/energy_meta.json").read_text())


@pytest.fixture(scope="module")
def result():
    cfg = load_config()
    grid = Grid(cfg)
    rows = capacity.load_cells(grid)
    fa = capacity.floor_area_with_height(cfg, grid)
    return capacity.analyse(cfg, grid, rows, PLAN_META, fa)


def test_cells_match_the_plan(result):
    assert result["receiving_cells"] == PLAN_META["receiving_cells_used"]
    assert result["eligible_cells"] == PLAN_META["receiving_cells_eligible"]
    assert result["residents_moved"] == PLAN_META["residents_moved"]


def test_floor_area_is_the_energy_systems_own(result):
    assert result["storey_height_m"] == ENERGY["register"]["storey_height_m"]
    assert result["all_uses_floor_area_per_resident_m2"] == ENERGY["register"]["floor_area_per_resident_m2"]


def test_added_storeys_follow_from_floor_area(result):
    for c in result["cells"]:
        a = c["added"]
        assert a["homes_newcomers"] == pytest.approx(c["moved_in"] * 39.89 / c["footprint_m2"])
        assert a["all_uses_newcomers"] >= a["homes_newcomers"] >= a["homes_all_residents"] - 1e-9
        assert c["storeys_today"] >= 1.0


def test_storey_limits_grow_with_the_limit(result):
    lim = result["movers_fit_with_storey_limit"]
    for name in ("homes", "all_uses"):
        fits = [lim[k][name]["movers_fit_all_eligible_cells"] for k in ("1", "2", "3")]
        assert fits == sorted(fits)
        assert all(lim[k][name]["movers_fit_receiving_cells"] <= lim[k][name]["movers_fit_all_eligible_cells"]
                   for k in ("1", "2", "3"))


def test_committed_output_is_current(result):
    doc = json.loads((REPO_ROOT / "plan/capacity.json").read_text())
    assert doc["variants"] == result["variants"]
    assert doc["cap_check"] == result["cap_check"]
    frag = json.loads((REPO_ROOT / "data/numbers.d/plan_capacity.json").read_text())
    assert frag["area"] == "plan_capacity"
    assert all(e["id"].startswith("valencia.plan_capacity.") for e in frag["numbers"])
