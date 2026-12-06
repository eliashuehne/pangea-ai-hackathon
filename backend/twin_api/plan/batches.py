"""Split plan/districts.geojson into save_shapes batches (at most 50 features
and 2,000 vertices per call) and print one batch as compact JSON, with only
the properties save_shapes needs: id, residents, built_m2.

Usage: uv run python -m twin_api.plan.batches (from backend/)            # list the batches
       uv run python -m twin_api.plan.batches (from backend/) <n>        # print batch n (1-based)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from ..paths import REPO_ROOT as ROOT
MAX_FEATURES, MAX_VERTICES = 50, 2000


def vertices(geom) -> int:
    return sum(len(ring) for poly in geom["coordinates"] for ring in poly)


def batches(features):
    out, cur, verts = [], [], 0
    for f in features:
        v = vertices(f["geometry"])
        if cur and (len(cur) == MAX_FEATURES or verts + v > MAX_VERTICES):
            out.append(cur)
            cur, verts = [], 0
        cur.append(f)
        verts += v
    if cur:
        out.append(cur)
    return out


def main() -> int:
    feats = json.load(open(ROOT / "plan/districts.geojson"))["features"]
    bs = batches(feats)
    if len(sys.argv) == 1:
        for k, b in enumerate(bs, 1):
            print(f"batch {k}: {len(b)} features, {sum(vertices(f['geometry']) for f in b)} vertices,"
                  f" {b[0]['id']} .. {b[-1]['id']}")
        return 0
    b = bs[int(sys.argv[1]) - 1]
    slim = [{"id": f["id"], "type": "Feature", "geometry": f["geometry"],
             "properties": {"residents": f["properties"]["residents"],
                            "built_m2": f["properties"]["built_m2"]}} for f in b]
    print(json.dumps(slim, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
