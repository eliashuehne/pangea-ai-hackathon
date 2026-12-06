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
