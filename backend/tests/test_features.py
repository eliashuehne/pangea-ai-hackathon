"""Checks for the Utopia features (features/*.geojson, data/numbers.d/features.json).

Standard library only, so the file also runs without pytest:
python3 -I backend/tests/test_features.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from twin_api.features.build import split_loops, trace  # noqa: E402


class _Cells:
    west, north, px = 0.0, 1.0, 0.1

    def corner(self, i, j):
        return [round(self.west + i * self.px, 6), round(self.north - j * self.px, 6)]


def _ring_area(ring):
    return sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(ring, ring[1:])) / 2


def test_trace_hole_and_corner_touch():
    # a 3 x 3 block with its centre missing, plus one cell touching it at a corner only
    cells = {(x, y) for x in range(3) for y in range(3)} - {(1, 1)} | {(3, 3)}
    mp = trace(_Cells(), cells)
    assert len(mp) == 2, "the corner cell is a separate polygon"
    block = max(mp, key=lambda p: _ring_area(p[0]))
    assert len(block) == 2, "the block keeps its hole"
    assert _ring_area(block[0]) > 0 > _ring_area(block[1]), "exterior counter-clockwise, hole clockwise"
    for poly in mp:
        for ring in poly:
            pts = [tuple(p) for p in ring[:-1]]
            assert ring[0] == ring[-1] and len(set(pts)) == len(pts), "rings are closed and simple"


def test_split_loops():
    loops = split_loops([(0, 0), (1, 0), (1, 1), (0, 0), (-1, 0), (-1, -1)])
    assert sorted(len(loop) for loop in loops) == [3, 3]


def test_features_follow_the_contract():
    fc = json.loads((ROOT / "features" / "utopia.geojson").read_text())
    calls = {json.loads(line)["call_id"] for line in (ROOT / "data" / "calllog.jsonl").read_text().splitlines() if line.strip()}
    ids = [f["properties"]["id"] for f in fc["features"]]
    assert len(ids) == len(set(ids)), "feature ids are unique"
    for f in fc["features"]:
        p = f["properties"]
        assert p["feature"] in ("flood_park", "bridges", "metro_control", "early_warning")
        assert p["kind"] and p["title"] and p["text"] and p["why_here"]
        assert "—" not in p["text"] + p["why_here"] + p["title"], "no em dash"
        assert isinstance(p["verified"], bool)
        if p["verified"]:
            assert p["receipt"] in calls, f"{p['id']}: receipt {p['receipt']} is in the call log"


def test_fragment_ids_belong_to_the_area():
    frag = json.loads((ROOT / "data" / "numbers.d" / "features.json").read_text())
    assert frag["area"] == "features"
    for n in frag["numbers"]:
        assert n["id"].startswith("valencia.features.")
        assert n["source"]["kind"] in ("toolkit", "script", "calc", "external")


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
