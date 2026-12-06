"""Green access (3-30-300, the 300): distance transform, green spaces and the written outputs."""
from __future__ import annotations

import json
import math
import random

import pytest

from twin_api.paths import REPO_ROOT
from twin_api.plan import green_access as ga


def test_dt1d_matches_brute_force():
    rng = random.Random(1)
    for _ in range(50):
        n = rng.randint(1, 30)
        f = [0.0 if rng.random() < 0.2 else ga.INF for _ in range(n)]
        step = rng.uniform(5, 25)
        got = ga.dt1d(f, step)
        for q in range(n):
            want = min((f[p] + (step * (q - p)) ** 2 for p in range(n) if f[p] < ga.INF), default=ga.INF)
            assert got[q] == pytest.approx(want)


def test_distance_sq_matches_brute_force_with_unequal_sides():
    rng = random.Random(2)
    width, height = 17, 11
    dy = 19.9
    dx = [15.4 + 0.01 * r for r in range(height)]
    target = bytearray(1 if rng.random() < 0.08 else 0 for _ in range(width * height))
    target[0] = 1
    got = ga.distance_sq(target, width, height, dx, dy)
    pts = [divmod(i, width) for i in range(width * height) if target[i]]
    for r in range(height):
        for c in range(width):
            want = min((dx[r] * (c - pc)) ** 2 + (dy * (r - pr)) ** 2 for pr, pc in pts)
            assert got[r * width + c] == pytest.approx(want)


def test_green_spaces_join_at_corners_and_sum_area():
    width, height = 4, 3
    green = bytearray([1, 0, 0, 0,
                       0, 1, 0, 1,
                       0, 0, 0, 1])
    labels, areas = ga.label_green(green, width, height, [10.0, 20.0, 30.0])
    assert labels[0] == labels[5] != labels[7] == labels[11]
    assert sorted(areas) == [30.0, 50.0]


def test_opening_drops_strips_narrower_than_three_cells():
    width, height = 9, 7
    m = bytearray(width * height)
    for r in range(1, 4):  # a 3 x 3 block stays
        for c in range(1, 4):
            m[r * width + c] = 1
    for r in range(0, 7):  # a strip two cells wide goes
        m[r * width + 6] = m[r * width + 7] = 1
    out = ga.open3x3(m, width, height)
    assert sum(out) == 9
    assert all(out[r * width + c] for r in range(1, 4) for c in range(1, 4))


@pytest.fixture(scope="module")
def outputs():
    path = REPO_ROOT / "plan/green_access.json"
    if not path.exists():
        pytest.skip("plan/green_access.json not built")
    out = json.loads(path.read_text(encoding="utf-8"))
    gaps = json.loads((REPO_ROOT / "plan/green_access_gaps.geojson").read_text(encoding="utf-8"))
    numbers = json.loads((REPO_ROOT / "data/numbers.d/green_access.json").read_text(encoding="utf-8"))
    return out, gaps, numbers


def test_counts_add_up(outputs):
    out, _, _ = outputs
    for when in ("today", "plan"):
        b = out[when]
        assert b["residents_within_300m"] + b["residents_beyond_300m"] == b["residents_total"]
        assert b["share_within_300m_pct"] == pytest.approx(100 * b["residents_within_300m"] / b["residents_total"], abs=0.06)
    assert out["today"]["residents_total"] == out["plan"]["residents_total"]
    ch = out["change"]
    assert ch["residents_within_300m"] == out["plan"]["residents_within_300m"] - out["today"]["residents_within_300m"]
    dec = ch["decomposition"]
    assert dec["from_residents_moving"] + dec["from_new_green"] == ch["residents_within_300m"]


def test_gaps_are_the_districts_with_most_residents_beyond_300m(outputs):
    out, gaps, _ = outputs
    feats = gaps["features"]
    assert len(feats) == ga.N_GAPS
    beyond = [f["properties"]["residents_beyond_300m_plan"] for f in feats]
    assert beyond == sorted(beyond, reverse=True)
    assert beyond[-1] >= max(r["residents_beyond_300m_plan"] for r in out["districts"][ga.N_GAPS:])
    districts = json.loads((REPO_ROOT / "plan/districts.geojson").read_text(encoding="utf-8"))
    ids = {f["properties"]["id"] for f in districts["features"]}
    assert all(f["properties"]["district"] in ids and f["geometry"]["type"] == "MultiPolygon" for f in feats)


def test_register_values_match_the_outputs(outputs):
    out, gaps, numbers = outputs
    assert numbers["area"] == "green_access"
    for e in numbers["numbers"]:
        assert e["id"].startswith("valencia.green_access.")
        assert e["source"]["call_ids"]
        assert "—" not in e["text"]
        assert e["value"] == ga._get(out, e["source"]["path"], gaps["features"])
        assert math.isfinite(float(e["value"]))
