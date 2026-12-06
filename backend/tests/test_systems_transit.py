import json
import math
import random

from twin_api.paths import REPO_ROOT
from twin_api.systems import transit

LAT0 = 39.47  # Valencia


def _brute_distance(index, lon, lat):
    x, y = index.xy(lon, lat)
    best = math.inf
    for segs in index.buckets.values():
        for x1, y1, x2, y2 in segs:
            vx, vy = x2 - x1, y2 - y1
            length2 = vx * vx + vy * vy
            t = 0.0 if length2 == 0 else max(0.0, min(1.0, ((x - x1) * vx + (y - y1) * vy) / length2))
            best = min(best, math.hypot(x1 + t * vx - x, y1 + t * vy - y))
    return best


def test_line_distance_matches_brute_force():
    rng = random.Random(7)
    lines = [[(-0.40 + rng.random() * 0.1, LAT0 + rng.random() * 0.1) for _ in range(4)] for _ in range(6)]
    index = transit.LineIndex(lines, LAT0, 400.0)
    for _ in range(200):
        lon, lat = -0.42 + rng.random() * 0.14, LAT0 - 0.02 + rng.random() * 0.14
        expected = _brute_distance(index, lon, lat)
        got = index.distance(lon, lat, 50000.0)
        assert got is not None and abs(got - expected) < 1e-6
        assert index.near(lon, lat) == (expected <= 400.0)


def test_line_distance_beyond_limit_is_none():
    index = transit.LineIndex([[(-0.40, LAT0), (-0.39, LAT0)]], LAT0, 400.0)
    assert index.distance(-0.40, LAT0 + 0.05, 1000.0) is None  # about 5.5 km north


def test_reach_counts_residents_within_radius():
    line = [[(-0.40, LAT0), (-0.38, LAT0)]]
    one_degree_lat_m = transit.M_LAT
    samples = [(-0.39, LAT0 + 300 / one_degree_lat_m, 10.0), (-0.39, LAT0 + 500 / one_degree_lat_m, 30.0)]
    r = transit.reach(samples, line, LAT0, 400.0)
    assert r["residents_within"] == 10 and r["residents_total"] == 40 and r["share"] == 0.25


def test_demand_points_carry_near_line_fields():
    fc = json.loads((REPO_ROOT / "systems/demand_points.geojson").read_text(encoding="utf-8"))
    near = fc["near_lines"]["groups"]
    for key in ("metro_tram", "rail_any"):
        total = sum(f["properties"][f"residents_near_{key}"] for f in fc["features"])
        assert total == near[key]["residents_near_total"]
        for f in fc["features"]:
            p = f["properties"]
            assert 0 <= p[f"residents_near_{key}"] <= p["residents"]


def test_grow_deck_covers_the_deep_bed_next_to_a_named_deck():
    from twin_api.systems import transit_events as te

    kinds = ["grade", "grade", "deck", "grade", "grade", "grade"]
    depth = [0.1, 2.0, 5.0, 3.0, 0.4, 2.5]
    assert te.grow_deck(kinds, depth) == ["grade", "deck", "deck", "deck", "grade", "grade"]


def test_vehicle_limits_and_open_rule():
    from twin_api.systems import transit_events as te

    assert te.is_open(0.30, "car") and not te.is_open(0.31, "car")
    assert te.is_open(0.5, "bus") and not te.is_open(0.51, "bus")
    for limit in te.THRESHOLDS.values():
        assert limit["url"].startswith("https://") and limit["source"]


def test_weighted_median():
    from twin_api.systems import transit_events as te

    assert te.weighted_median([(100, 1), (300, 1), (900, 3)]) == 900
    assert te.weighted_median([(100, 3), (300, 1)]) == 100


def test_crossing_events_file_is_consistent():
    events = json.loads((REPO_ROOT / "systems/crossings_events.json").read_text(encoding="utf-8"))
    crossings = json.loads((REPO_ROOT / "systems/crossings.geojson").read_text(encoding="utf-8"))
    north_south = {f["properties"]["id"] for f in crossings["features"]
                   if {f["properties"]["side_a"], f["properties"]["side_b"]} == {"north", "south"}}
    assert {f["properties"]["id"] for f in events["features"]} == north_south
    assert events["plan"]["sha256"] == crossings["plan"]["sha256"]
    for event, by_vehicle in events["events"].items():
        for vehicle, r in by_vehicle.items():
            opened = [f for f in events["features"] if f["properties"]["events"][event].get(f"open_{vehicle}")]
            assert r["open"] == len(opened)
