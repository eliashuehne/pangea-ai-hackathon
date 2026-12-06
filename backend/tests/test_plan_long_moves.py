import json

from twin_api.paths import REPO_ROOT
from twin_api.plan import cut

PLAN_META = json.loads((REPO_ROOT / "plan/plan_meta.json").read_text())
DOC = json.loads((REPO_ROOT / "plan/long_moves.json").read_text())

# Zone sub-cells and blocked cells that plan v1 recorded in its plan_meta.json
# (PR #23, branch claude/housing-plan-v1-113445, commit c503b0c).
V1_ZONE_SUBCELLS = {"flood_river:in_zone": 601462, "flood_coast": 808482, "wildfire:in_zone": 1395124,
                    "liquefaction:in_zone": 0, "landslide:in_zone": 0}
V1_SHORT = {"flood_river:in_zone": 347, "flood_coast": 672, "wildfire:in_zone": 134}


def test_cut_port_reproduces_the_v1_zone_masks():
    for h, n in V1_ZONE_SUBCELLS.items():
        assert DOC["zone_mask"][h]["zone_subcells"] == n, h
    for h, n in V1_SHORT.items():
        assert DOC["zone_mask"][h]["cells_short_blocked_whole"] == n, h


def test_long_moves_are_the_v0e_residents_over_10_km():
    by = PLAN_META["long_moves"]["residents_by_distance_to_nearest_receiving_cell_m"]
    assert DOC["residents_by_nearest_v0e_receiving_m"]["10000-15000"] == by["10000-15000"]
    assert DOC["residents_by_nearest_v0e_receiving_m"]["15000+"] == by["15000+"]
    assert abs(DOC["residents"] - (by["10000-15000"] + by["15000+"])) <= 1
    assert sum(g["residents"] for g in DOC["groups"]) <= DOC["residents"] + len(DOC["groups"])


def test_figures_are_consistent():
    assert 0 <= DOC["residents_could_stay_v1_cut"] <= DOC["residents"]
    for key in ("residents_with_nearer_v1_receiving_cell", "residents_with_nearer_allowed_land"):
        assert 0 <= DOC[key] <= DOC["residents"]
    for r in DOC["rows"]:
        assert 0 <= r["stay_share"] <= 1
        # 0 m: allowed land lies inside the source cell itself (kept sub-cells), as for
        # a southern cell in plan v0f
        assert r["nearest_allowed_land_m"] >= 0 and r["nearest_v1_receiving_m"] > 0


def test_paint_and_count_on_a_small_lattice():
    lat = cut.Lattice({"width": 2, "height": 1, "pixel_deg": 0.001, "west": 0.0, "north": 0.0})
    arr = bytearray(lat.SX * lat.SY)
    cut.paint(lat, arr, [(4, 4, 5, 5)], 2)   # a 2 x 2 block grown by a 20 m margin
    assert cut.count_in(lat, arr, 0, 0, lat.SY - 1, lat.SX - 1) == 36
    assert cut.count_in(lat, arr, 2, 2, 7, 7) == 36
