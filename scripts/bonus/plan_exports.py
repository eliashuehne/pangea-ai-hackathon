#!/usr/bin/env python3
"""Print the toolkit calls the bonus model needs for a new city.

Reads the city's 100 m grid (the export_grid file the data head start makes
for every candidate city) and prints:
  - the find_scenes calls: the model's scene (least cloudy of the last six
    months) and an earlier scene about a year before (for building sites);
  - the export_grid calls for WorldCover 2021 and the wildfire zone at 20 m,
    cut into bbox tiles that respect the toolkit's caps (1,000,000 cells per
    call and 16,000,000 cells over all bands; the two layers give 21 bands).

Usage: python scripts/bonus/plan_exports.py --grid100-call <call_id> [--today 2026-12-05]
After the calls: log them with scripts/calllog.py sync, write
scripts/bonus/cities/<city>.json, then run the pipeline (README.md).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math

import numpy as np
import rasterio

import config

BANDS_20M = 21
MAX_CELLS = min(1_000_000, 16_000_000 // BANDS_20M) * 0.9   # keep 10 % headroom
CELL_DEG = 0.0001796630568239043                            # the toolkit's 20 m cell


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--grid100-call", required=True)
    ap.add_argument("--today", default=dt.date.today().isoformat())
    ap.add_argument("--populated", action="store_true",
                    help="plan for the bbox of cells with residents only (clip_to: populated)")
    ns = ap.parse_args()
    path = config.raw_file(ns.grid100_call)
    with rasterio.open(path) as src:
        w, s, e, n = src.bounds
        names = list(src.descriptions)
        pop = src.read(names.index("population") + 1, masked=True)
        if ns.populated:
            rr, cc = np.nonzero(pop.filled(0) > 0)
            w, n = src.xy(rr.min(), cc.min(), offset="ul")
            e, s = src.xy(rr.max(), cc.max(), offset="lr")
        rows, cols = np.nonzero(~np.ma.getmaskarray(pop) & (pop.filled(0) > 0))
        weights = pop.filled(0)[rows, cols]
        lon_c, lat_c = src.xy(int(np.average(rows, weights=weights)), int(np.average(cols, weights=weights)))
    today = dt.date.fromisoformat(ns.today)
    main_start = (today - dt.timedelta(days=183)).isoformat()
    before_start = dt.date(today.year - 1, 5, 1).isoformat()
    before_end = dt.date(today.year - 1, 10, 31).isoformat()
    print("# find_scenes (population-weighted centre of the city)")
    print(json.dumps({"point": [round(lon_c, 4), round(lat_c, 4)], "start": main_start, "end": ns.today}))
    print(json.dumps({"point": [round(lon_c, 4), round(lat_c, 4)], "start": before_start, "end": before_end}))

    nx = math.ceil((e - w) / CELL_DEG)
    ny = math.ceil((n - s) / CELL_DEG)
    tiles = math.ceil(nx * ny / MAX_CELLS)
    # cut along the longer side into equal strips
    if (n - s) >= (e - w):
        edges = np.linspace(s, n, tiles + 1)
        boxes = [[w, float(edges[i]), e, float(edges[i + 1])] for i in range(tiles)]
    else:
        edges = np.linspace(w, e, tiles + 1)
        boxes = [[float(edges[i]), s, float(edges[i + 1]), n] for i in range(tiles)]
    print(f"# export_grid, layers land_cover + wildfire at 20 m: {nx} x {ny} cells -> {tiles} call(s)")
    for b in boxes:
        print(json.dumps({"area": {"bbox": [round(v, 5) for v in b]},
                          "layers": ["land_cover", "wildfire"], "cell_m": 20}))


if __name__ == "__main__":
    main()
