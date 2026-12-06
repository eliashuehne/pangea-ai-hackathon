import json

from twin_api.paths import REPO_ROOT
from twin_api.systems import energy, sites

GEOJSON = REPO_ROOT / "systems/energy.geojson"
FRAGMENT = REPO_ROOT / "data/numbers.d/energy.json"


def test_energy_features_meet_the_contract():
    features = json.loads(GEOJSON.read_text())["features"]
    seen: dict[str, str] = {}
    for feature in features:
        assert sites.check_feature(feature, "energy.geojson", "energy", seen) == []
        props = feature["properties"]
        assert props["system"] == "energy"
        assert props["call_ids"], props["id"]
        assert "receipt" in props and isinstance(props["verified"], bool)


def test_power_lines_carry_their_length_in_a_zone_and_an_action():
    lines = [f["properties"] for f in json.loads(GEOJSON.read_text())["features"]
             if f["properties"]["kind"] == "power_line_today"]
    assert lines
    for p in lines:
        assert 0 <= p["length_in_zone_m"] <= p["length_in_city_m"] <= p["length_m"] + 1
        assert (p["action"] == "keep") == (p["length_in_zone_m"] == 0)


def test_derived_register_entries_name_the_calls_of_their_inputs():
    entries = {e["id"]: e for e in json.loads(FRAGMENT.read_text())["numbers"]}
    for key in ("local.supply_gwh", "local.cover_pct", "sites.verified_count"):
        src = entries[f"valencia.energy.{key}"]["source"]
        assert src["kind"] == "script" and src["call_ids"], key
    demand = set(entries["valencia.energy.demand.total_gwh"]["source"]["call_ids"])
    supply = set(entries["valencia.energy.local.supply_gwh"]["source"]["call_ids"])
    assert demand | supply <= set(entries["valencia.energy.local.cover_pct"]["source"]["call_ids"])
    record = entries["valencia.energy.peak.design_temperature_c"]
    assert record["source"]["kind"] == "external" and record["source"]["url"].startswith("https://")


def test_rasterize_counts_the_share_of_each_cell():
    class Toy:
        w, h, px, west, north = 4, 4, 0.001, 0.0, 0.004
    square = {"type": "Polygon", "coordinates": [[[0.0, 0.002], [0.002, 0.002], [0.002, 0.004],
                                                  [0.0, 0.004], [0.0, 0.002]]]}
    assert energy.rasterize(square, Toy) == {0: 1.0, 1: 1.0, 4: 1.0, 5: 1.0}
    half = {"type": "Polygon", "coordinates": [[[0.0, 0.003], [0.0005, 0.003], [0.0005, 0.004],
                                                [0.0, 0.004], [0.0, 0.003]]]}
    assert energy.rasterize(half, Toy) == {0: 0.5}
