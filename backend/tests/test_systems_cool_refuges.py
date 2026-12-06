import json

from twin_api.paths import REPO_ROOT
from twin_api.systems import cool_refuges


def test_greedy_cover_takes_largest_gain_and_stops_below_min_gain():
    weight = {"a": 300, "b": 200, "c": 50, "d": 120}
    cover = [{"a": 1, "b": 1}, {"b": 1, "c": 1}, {"c": 1}, {"d": 1, "c": 1}]
    chosen = cool_refuges.greedy_cover(cover, weight, 100)
    # 0 adds 500; then 3 adds d + c = 170; 1 would add only c, already covered
    assert chosen == [0, 3]


def test_greedy_cover_breaks_ties_with_order_key():
    weight = {"a": 100, "b": 100}
    cover = [{"a": 1}, {"b": 1}, {"a": 1}]
    chosen = cool_refuges.greedy_cover(cover, weight, 100, order_key=lambda k: -k)
    assert chosen == [2, 1]


def test_nearest_walk_on_a_line():
    # nodes 0 - 1 - 2 - 3, 100 m apart; a seed at node 0 (label 7) and node 3 (label 9)
    adj = [[(1, 100.0)], [(0, 100.0), (2, 100.0)], [(1, 100.0), (3, 100.0)], [(2, 100.0)]]
    seeds = [(0, 10.0, 7), (3, 0.0, 9)]
    out = cool_refuges.nearest_walk(adj, seeds, {"x": [(1, 5.0)], "y": [(2, 20.0), (1, 0.0)]})
    assert out["x"] == (115.0, 7)
    assert out["y"] == (110.0, 7)


def test_spot_residents_add_up_to_the_heat_spot():
    cell_spot = {1: "H", 2: "H", 3: "H"}
    res = {1: 10.0, 2: 30.0, 3: 0.0}
    out = cool_refuges.spot_residents(cell_spot, res, {"H": {"residents_after": 101}})
    assert sum(out.values()) == 101 and out[3] == 0 and out[2] > out[1]


def test_outputs_agree_with_summary_and_register():
    fc = json.loads((REPO_ROOT / cool_refuges.OUT_GEOJSON).read_text(encoding="utf-8"))
    meta = json.loads((REPO_ROOT / cool_refuges.OUT_META).read_text(encoding="utf-8"))
    frag = json.loads((REPO_ROOT / cool_refuges.OUT_NUMBERS).read_text(encoding="utf-8"))
    s = meta["summary"]
    props = [f["properties"] for f in fc["features"]]
    assert all(p["system"] == "shelters" and p["kind"] == "cool_refuge" for p in props)
    assert len({p["id"] for p in props}) == len(props)
    assert sum(p["role"] == "shelter" for p in props) == s["refuges_from_shelters"]["count"]
    assert sum(p["role"] == "proposed" for p in props) == s["proposals"]["count"]
    assert sum(p["heat_residents_nearest"] for p in props) == s["with_proposals"]["residents_within"]
    assert all(p["building_footprint_m2"] >= cool_refuges.SETTINGS["min_footprint_m2"]
               for p in props if p["role"] == "proposed")
    assert all(p["walk_max_m"] <= cool_refuges.SETTINGS["refuge_m"] for p in props)
    shelters = json.loads((REPO_ROOT / "systems/shelters.geojson").read_text(encoding="utf-8"))
    ids = {f["properties"]["id"] for f in shelters["features"]}
    assert all(p["shelter_id"] in ids for p in props if p["role"] == "shelter")
    assert frag["area"] == "cool_refuges"
    for n in frag["numbers"]:
        subject, measure = n["id"].split(".")[2:4]
        src = n["source"]
        assert src["path"] == f"summary.{subject}.{measure}"
        assert n["value"] == cool_refuges.half_up(s[subject][measure] * src.get("scale", 1), src["round"])
