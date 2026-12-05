#!/usr/bin/env python3
"""Exposure statistics from an export_grid GeoTIFF, standard library only.

Reads the deflate-compressed, tiled, pixel-interleaved float32 GeoTIFFs that
export_grid returns and reports, for the compared hazards, the residents in
each zone (people band x in_zone band, summed: check_city's own measure at
100 m), the residents in at least one zone (lower and upper bound), and the
residents and built surface on cells outside every compared zone.

Usage: python3 -I scripts/grid_stats.py <grid_100m.tif> [--json out.json]
"""
from __future__ import annotations

import json
import math
import re
import struct
import sys
import zlib

COMPARED = ["flood_river:in_zone", "flood_coast", "liquefaction:in_zone",
            "landslide:in_zone", "wildfire:in_zone"]
TYPES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 11: 4, 12: 8, 16: 8}
FMT = {1: "B", 3: "H", 4: "I", 11: "f", 12: "d", 16: "Q"}


def read_tags(data: bytes):
    bo = "<" if data[:2] == b"II" else ">"
    off, = struct.unpack(bo + "I", data[4:8])
    n, = struct.unpack(bo + "H", data[off:off + 2])
    tags = {}
    for i in range(n):
        e = data[off + 2 + i * 12: off + 14 + i * 12]
        tag, typ, cnt = struct.unpack(bo + "HHI", e[:8])
        size = TYPES.get(typ, 1) * cnt
        if size <= 4:
            raw = e[8:8 + size]
        else:
            vo, = struct.unpack(bo + "I", e[8:12])
            raw = data[vo:vo + size]
        if typ == 2:
            tags[tag] = raw.rstrip(b"\0").decode(errors="replace")
        else:
            tags[tag] = struct.unpack(bo + FMT[typ] * cnt, raw)
    return bo, tags


def read_grid(path: str):
    data = open(path, "rb").read()
    bo, t = read_tags(data)
    width, height = t[256][0], t[257][0]
    spp = t[277][0]
    assert t[259][0] == 8, "expected deflate compression"
    assert t[284][0] == 1, "expected pixel-interleaved bands"
    assert t.get(317, (1,))[0] == 1, "expected no predictor"
    assert set(t[339]) == {3} and set(t[258]) == {32}, "expected float32"
    tw, th = t[322][0], t[323][0]
    names = re.findall(r'<Item name="DESCRIPTION" sample="(\d+)" role="description">([^<]*)</Item>',
                       t.get(42112, ""))
    band_names = [None] * spp
    for s, name in names:
        band_names[int(s)] = name
    bands = [[math.nan] * (width * height) for _ in range(spp)]
    tiles_across = (width + tw - 1) // tw
    for k, (to, tb) in enumerate(zip(t[324], t[325])):
        raw = zlib.decompress(data[to:to + tb])
        vals = struct.unpack(f"{bo}{tw * th * spp}f", raw)
        ty, tx = divmod(k, tiles_across)
        for r in range(th):
            y = ty * th + r
            if y >= height:
                break
            for c in range(tw):
                x = tx * tw + c
                if x >= width:
                    break
                base = (r * tw + c) * spp
                idx = y * width + x
                for b in range(spp):
                    bands[b][idx] = vals[base + b]
    scale = t[33550]
    tie = t[33922]
    meta = {"width": width, "height": height, "pixel_deg": scale[0],
            "west": tie[3], "north": tie[4]}
    return band_names, bands, meta


def num(v: float) -> float:
    return 0.0 if (v is None or math.isnan(v)) else v


def main() -> int:
    path = sys.argv[1]
    out = sys.argv[sys.argv.index("--json") + 1] if "--json" in sys.argv else None
    names, bands, meta = read_grid(path)
    col = {n: i for i, n in enumerate(names)}
    pop = bands[col["population"]]
    built = bands[col["built_surface"]]
    present = [h for h in COMPARED if h in col]
    res = {"file": path, "grid": meta, "bands_used": ["population", "built_surface"] + present}
    total_pop = sum(num(v) for v in pop)
    total_built = sum(num(v) for v in built)
    res["population_total"] = round(total_pop)
    res["built_m2_total"] = round(total_built)
    per = {}
    for h in present:
        z = bands[col[h]]
        per[h] = {
            "residents_in_zone": round(sum(num(p) * num(s) for p, s in zip(pop, z))),
            "built_m2_in_zone": round(sum(num(b) * num(s) for b, s in zip(built, z))),
        }
    res["per_hazard"] = per
    lo = hi = safe_pop = safe_built = 0.0
    safe_cells = built_safe_cells = 0
    for i in range(len(pop)):
        shares = [num(bands[col[h]][i]) for h in present]
        p, b = num(pop[i]), num(built[i])
        mx, sm = max(shares), min(1.0, sum(shares))
        lo += p * mx
        hi += p * sm
        if mx == 0 and not math.isnan(pop[i]):
            safe_cells += 1
            safe_pop += p
            safe_built += b
            if b > 0:
                built_safe_cells += 1
    res["residents_in_any_zone_lower"] = round(lo)
    res["residents_in_any_zone_upper"] = round(hi)
    res["cells_outside_all_zones"] = safe_cells
    res["built_cells_outside_all_zones"] = built_safe_cells
    res["residents_outside_all_zones"] = round(safe_pop)
    res["built_m2_outside_all_zones"] = round(safe_built)
    print(json.dumps(res, indent=1))
    if out:
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(res, fh, indent=1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
