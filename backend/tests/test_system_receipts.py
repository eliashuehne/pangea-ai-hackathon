"""twin_api.systems.receipts against fake read_sites answers (no toolkit call)."""
import copy
import json
import math

from twin_api.paths import REPO_ROOT
from twin_api.systems import receipts as R
from twin_api.systems.common import distance_m

LAT = 39.47
COUNTED = R.COUNTED


def line(lon0, length_m, lat=LAT):
    """An east-west line of about length_m metres starting at lon0."""
    dlon = length_m / distance_m(0.0, lat, 1.0, lat)
    return [[lon0, lat], [round(lon0 + dlon / 2, 7), lat], [round(lon0 + dlon, 7), lat]]


def crossing(cid, lon0, rank, length=500, river=250, depth=2.0):
    coords = line(lon0, length)
    return {"type": "Feature", "id": cid, "geometry": {"type": "LineString", "coordinates": coords},
            "properties": {"id": cid, "system": "transit", "kind": "crossing", "rank": rank,
                           "length_m": length, "length_in_zone_m": river,
                           **{f"length_in_{h}_m": (river if h == "flood_river" else 0) for h in COUNTED},
                           "max_depth_rp500_m": depth, "max_depth_rp100_m": depth - 0.5,
                           "max_depth_rp10_m": depth - 1.0, "receipt": None, "verified": False}}


def demand(n):
    return [{"type": "Feature", "id": f"DP-{k:03d}-000-north",
             "geometry": {"type": "Point", "coordinates": [round(-0.40 + k * 0.002, 6), 39.48]},
             "properties": {"id": f"DP-{k:03d}-000-north", "system": "transit", "kind": "demand_point",
                            "residents": 100, "receipt": None, "verified": False}} for k in range(n)]


def fc(features):
    return {"type": "FeatureCollection", "features": features}


def exposure(shares=None):
    shares = shares or {}
    return {h: {"modelled": True, "reason": None, "zone_share": shares.get(h, 0)} for h in COUNTED + ["hot_days"]}


def answer_rows(batches, make_site, call_prefix="fake"):
    """One finished read_sites row per request; make_site(request, site) returns the answer."""
    rows = []
    for req in batches["requests"]:
        rows.append({"tool": "read_sites", "status": "finished", "call_id": f"{call_prefix}{req['n']:03d}",
                     "ts_utc": f"2026-12-06T03:{req['n']:02d}:00Z", "data_version": "2026-12-02b",
                     "args": copy.deepcopy({"sites": req["sites"], "layers": req["layers"],
                                            "boundary_ref": R.BOUNDARY_REF}),
                     "response": {"ok": True, "payload": {"next_offset": None,
                                                          "sites": [make_site(req, s) for s in req["sites"]]}}})
    return rows


def good_answer(crossings_by_id):
    def make(req, s):
        site = {"id": s["id"], "outside_boundary": False, "exposure": exposure(), "values": {}}
        if req["kind"] == "crossing":
            p = crossings_by_id[s["id"]]["properties"]
            site["exposure"] = exposure({"flood_river": p["length_in_flood_river_m"] / p["length_m"]})
            site["values"] = {"flood_river": {"max": p["max_depth_rp500_m"]},
                              "flood_river_rp100": {"max": p["max_depth_rp100_m"]},
                              "flood_river_rp10": {"max": p["max_depth_rp10_m"]}}
        else:
            site["values"] = {"population": {"min": 10.0, "mean": 50.0, "max": 90.0}}
        return site
    return make


def setup(n_points=25):
    crossings = [crossing("X-road-aaaa0001", -0.38, 1), crossing("X-road-aaaa0002", -0.36, 2)]
    demand_fc, crossings_fc = fc(demand(n_points)), fc(crossings)
    batches = R.plan(fc([]), demand_fc, crossings_fc, {}, {})
    return demand_fc, crossings_fc, batches


def test_sample_line_cuts_equal_pieces():
    coords = line(-0.38, 1000)
    pts, length = R.sample_line(coords, 25.0)
    assert abs(length - 1000) < 1
    assert len(pts) == math.ceil(length / 25.0)
    first = distance_m(coords[0][0], coords[0][1], pts[0][0], pts[0][1])
    assert abs(first - 12.5) < 0.5
    gaps = [distance_m(*pts[k], *pts[k + 1]) for k in range(len(pts) - 1)]
    assert max(gaps) - min(gaps) < 0.5


def test_plan_groups_demand_points_and_stays_within_limits():
    demand_fc, crossings_fc, batches = setup(25)
    assert R.check_limits(batches["requests"]) == []
    groups = [s for r in batches["requests"] if r["kind"] == "demand_point" for s in r["sites"]]
    assert [len(s["geometry"]["coordinates"]) for s in groups] == [10, 10, 5]
    covered = [m for r in batches["requests"] if r["kind"] == "demand_point" for m in r["members"].values()]
    assert sorted(x for ms in covered for x in ms) == sorted(R.fid(f) for f in demand_fc["features"])
    xs = [s["id"] for r in batches["requests"] if r["kind"] == "crossing" for s in r["sites"]]
    assert xs == ["X-road-aaaa0001", "X-road-aaaa0002"]  # by rank


def test_check_limits_flags_breaches():
    _, _, batches = setup(5)
    req = copy.deepcopy(batches["requests"][0])
    req["sites"] = [{"id": f"S{k}", "geometry": {"type": "Point", "coordinates": [-0.37, 39.47]}} for k in range(51)]
    req["layers"] = ["population"] * 11
    req["vertices"] = 51
    big = {"n": 99, "kind": "crossing", "layers": ["flood_river"], "vertices": 2001,
           "sites": [{"id": "X", "geometry": {"type": "MultiPoint", "coordinates": [[-0.37, 39.47]] * 2001}}]}
    line_site = {"n": 98, "kind": "crossing", "layers": ["flood_river"], "vertices": 2,
                 "sites": [{"id": "L", "geometry": {"type": "LineString", "coordinates": [[-0.37, 39.47], [-0.36, 39.47]]}}]}
    problems = R.check_limits([req, big, line_site], {"population", "flood_river"})
    text = " ".join(problems)
    assert "51 sites" in text and "11 layers" in text and "2001 vertices" in text
    assert "LineString not tested" in text


def test_verify_passes_matching_answers_and_write_applies_receipts():
    demand_fc, crossings_fc, batches = setup(25)
    by_id = {R.fid(f): f for f in crossings_fc["features"]}
    rows = answer_rows(batches, good_answer(by_id))
    results, report = R.verify(batches, R.inline_receipts(rows), fc([]), demand_fc, crossings_fc)
    assert {r["state"] for r in report} == {"pass"}
    assert len(results) == 25 + 2
    ledger = {"sites": results}
    counts = R.apply_ledger(demand_fc["features"] + crossings_fc["features"], ledger)
    assert counts == {"features": 27, "receipt": 27, "verified": 27}
    x = by_id["X-road-aaaa0001"]["properties"]
    assert x["verified"] is True and x["receipt"].startswith("fake")
    assert abs(x["receipt_check"]["length_in_zone_m"]["flood_river"] - 250) <= 1
    assert all(f["properties"]["verified"] for f in demand_fc["features"])
    # a second batch has nothing left to read
    again = R.plan(fc([]), demand_fc, crossings_fc, ledger, {})
    assert again["requests"] == []


def test_verify_fails_loudly_when_a_value_disagrees():
    demand_fc, crossings_fc, batches = setup(25)
    by_id = {R.fid(f): f for f in crossings_fc["features"]}
    good = good_answer(by_id)
    first_group = next(s["id"] for r in batches["requests"] if r["kind"] == "demand_point" for s in r["sites"])

    def bad(req, s):
        site = good(req, s)
        if s["id"] == "X-road-aaaa0001":
            site["exposure"]["flood_river"]["zone_share"] = 0.1          # 50 m read, 250 m claimed
            site["values"]["flood_river"]["max"] = 4.0                   # 4.0 m read, 2.0 m claimed
        if s["id"] == first_group:
            site["exposure"]["flood_coast"]["zone_share"] = 0.1          # one point of ten in a zone
        return site

    rows = answer_rows(batches, bad)
    results, report = R.verify(batches, R.inline_receipts(rows), fc([]), demand_fc, crossings_fc)
    state = {r["id"]: r for r in report}
    x = state["X-road-aaaa0001"]
    assert x["state"] == "fail"
    assert any(p.startswith("length_in_flood_river_m") for p in x["problems"])
    assert any(p.startswith("max_depth_rp500_m") for p in x["problems"])
    assert state["X-road-aaaa0002"]["state"] == "pass"
    assert state[first_group]["state"] == "fail"
    members = next(r["members"][first_group] for r in batches["requests"] if first_group in r.get("members", {}))
    assert all(results[m]["pass"] is False for m in members)
    ledger = {"sites": results}
    R.apply_ledger(demand_fc["features"] + crossings_fc["features"], ledger)
    assert by_id["X-road-aaaa0001"]["properties"]["verified"] is False
    assert by_id["X-road-aaaa0001"]["properties"]["receipt_problems"]
    # next batch: the members of the failed group are read one by one, the failed crossing waits
    again = R.plan(fc([]), demand_fc, crossings_fc, ledger, {})
    sites = [s for r in again["requests"] for s in r["sites"]]
    assert sorted(s["id"] for s in sites) == sorted(members)
    assert all(s["geometry"]["type"] == "Point" for s in sites)


def test_no_answer_and_changed_sites_are_not_verified():
    demand_fc, crossings_fc, batches = setup(12)
    results, report = R.verify(batches, {}, fc([]), demand_fc, crossings_fc)
    assert results == {} and {r["state"] for r in report} == {"missing"}
    by_id = {R.fid(f): f for f in crossings_fc["features"]}
    rows = answer_rows(batches, good_answer(by_id))
    moved = copy.deepcopy(demand_fc)
    moved["features"][0]["geometry"]["coordinates"][0] += 0.001
    results, report = R.verify(batches, R.inline_receipts(rows), fc([]), moved, crossings_fc)
    assert "stale" in {r["state"] for r in report}
    assert R.fid(moved["features"][0]) not in results
    # a ledger entry for an older geometry does not verify the moved point
    good, _ = R.verify(batches, R.inline_receipts(rows), fc([]), demand_fc, crossings_fc)
    R.apply_ledger(moved["features"], {"sites": good})
    assert moved["features"][0]["properties"]["receipt"] is None
    assert moved["features"][0]["properties"]["verified"] is False
    assert moved["features"][1]["properties"]["verified"] is True


def test_answer_on_other_geometry_or_without_layers_is_ignored():
    demand_fc, crossings_fc, batches = setup(5)
    by_id = {R.fid(f): f for f in crossings_fc["features"]}
    rows = answer_rows(batches, good_answer(by_id))
    for row in rows:
        for s in row["args"]["sites"]:
            if s["id"] == "X-road-aaaa0002":
                s["geometry"] = {"type": "Point", "coordinates": [-0.36, LAT]}
        if row["args"]["sites"][0]["id"].startswith("DPG-"):
            row["args"]["layers"] = ["elevation"]
    results, report = R.verify(batches, R.inline_receipts(rows), fc([]), demand_fc, crossings_fc)
    state = {r["id"]: r["state"] for r in report}
    assert state["X-road-aaaa0002"] == "missing"
    assert state["X-road-aaaa0001"] == "pass"
    assert all(v == "missing" for k, v in state.items() if k.startswith("DPG-"))


def test_energy_values_must_match():
    props = {"kind": "ground_pv", "pvout_kwh_per_kwp_day": 4.5, "ghi_kwh_per_m2_day": 4.7}
    site = {"outside_boundary": False, "exposure": exposure(),
            "values": {"solar_pvout": {"mean": 4.52}, "solar_ghi": {"mean": 4.71}}}
    assert R.energy_check(props, site)[0] == []
    site["values"]["solar_pvout"]["mean"] = 4.62  # 2.7 % above the site's number
    assert any(p.startswith("pvout_kwh_per_kwp_day") for p in R.energy_check(props, site)[0])
    site["values"]["solar_pvout"]["mean"] = 4.5
    site["exposure"]["wildfire"]["zone_share"] = 0.2
    assert R.energy_check(props, site)[0] == ["wildfire: zone_share 0.2"]


def test_unmodelled_hazard_is_a_data_gap_not_a_failure():
    site = {"outside_boundary": False, "exposure": exposure()}
    site["exposure"]["liquefaction"] = {"modelled": False, "reason": "no data under the site"}
    problems, gaps, _ = R.zone_check(site)
    assert problems == [] and "liquefaction" in gaps


def test_audit_needs_a_logged_read_sites_call_for_every_verified_site():
    rows = [{"tool": "read_sites", "status": "finished", "call_id": "aaa",
             "response": {"payload": {"sites": [{"id": "S-1"}]}}},
            {"tool": "export_grid", "status": "finished", "call_id": "bbb", "response": {}}]
    pt = {"type": "Point", "coordinates": [-0.37, 39.47]}
    sites = fc([
        {"type": "Feature", "geometry": pt, "properties": {"id": "S-1", "system": "energy", "kind": "k", "receipt": "aaa", "verified": True}},
        {"type": "Feature", "geometry": pt, "properties": {"id": "S-2", "system": "energy", "kind": "k", "receipt": "zzz", "verified": True}},
        {"type": "Feature", "geometry": pt, "properties": {"id": "S-3", "system": "energy", "kind": "k", "receipt": "bbb", "verified": True}},
        {"type": "Feature", "geometry": pt, "properties": {"id": "S-4", "system": "energy", "kind": "k", "receipt": None, "verified": False}},
    ])
    table, problems = R.audit(sites, rows)
    assert table["energy.k"]["verified"] == 3 and table["energy.k"]["evidence"] == {"direct": 1}
    assert len(problems) == 2
    assert any("S-2" in p for p in problems) and any("S-3" in p and "export_grid" in p for p in problems)


def test_committed_batch_file_stays_within_toolkit_limits():
    path = REPO_ROOT / "systems" / "receipt_batches.json"
    batches = json.loads(path.read_text(encoding="utf-8"))
    assert R.check_limits(batches["requests"], R.known_layers()) == []
    ids = [s["id"] for r in batches["requests"] for s in r["sites"]]
    assert len(ids) == len(set(ids))
    assert batches["calls_expected"] == sum(r["expected_pages"] for r in batches["requests"])
