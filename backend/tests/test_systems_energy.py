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


def test_sun_times_and_the_night_integral():
    sunrise, sunset = energy.sun_times(39.47, -0.37, "2023-08-10", 2)
    assert 21.0 < sunset < 21.2 and 7.0 < sunrise < 7.3
    rise, set_ = energy.sun_times(0.0, 0.0, "2023-03-20", 0)
    assert 12.0 < set_ - rise < 12.2
    line = [(0.0, 0.0), (2.0, 2.0), (4.0, 0.0)]
    assert energy.linear_integral(line, 0.0, 4.0) == 4.0
    assert energy.linear_integral(line, 1.0, 2.0) == 1.5


def test_district_balances_add_up_and_match_the_register():
    feats = [f["properties"] for f in json.loads(GEOJSON.read_text())["features"]
             if f["properties"]["kind"] == "district_balance"]
    entries = {e["id"]: e["value"] for e in json.loads(FRAGMENT.read_text())["numbers"]}
    assert len(feats) == entries["valencia.energy.districts.count"]
    for p in feats:
        assert abs(p["demand_gwh"] - p["cooling_gwh"] - p["other_gwh"]) <= 0.002
        if p["rooftop_pv_gwh"] != p["demand_gwh"]:  # equal after rounding: the unrounded values decide
            assert p["self_sufficient"] == (p["rooftop_pv_gwh"] > p["demand_gwh"])
        assert p["night_storage_mwh"] >= p["evening_peak_mw"]
    self_sufficient = sum(p["residents"] for p in feats if p["self_sufficient"])
    assert self_sufficient == entries["valencia.energy.districts.self_sufficient_residents"]


def test_ground_solar_supply_excludes_sites_outside_toolkit_boundary():
    ground = [f for f in json.loads(GEOJSON.read_text())["features"]
              if f["properties"]["kind"] == "ground_pv"]
    receipts = energy.read_sites_receipts()
    for feature in ground:
        receipt = energy.latest_receipt(receipts, feature["id"], feature["geometry"])
        assert receipt and energy.receipt_ok(receipt), feature["id"]
    meta = json.loads((GEOJSON.parent / "energy_meta.json").read_text())["ground_pv"]
    excluded = {site["id"]: site["receipt"] for site in meta["excluded_sites"]}
    assert excluded == dict.fromkeys(("GS-01", "GS-02", "GS-03", "GS-06", "GS-07"), "41d804a037997991")
    assert all(f["id"] not in excluded for f in ground)
    assert meta["kwp"] == round(sum(f["properties"]["kwp"] for f in ground), 1)
    assert meta["mwh_per_year"] == round(sum(f["properties"]["mwh_per_year"] for f in ground), 1)
