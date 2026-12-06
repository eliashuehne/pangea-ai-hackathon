#!/usr/bin/env python3
"""Read selected bands of an export_grid GeoTIFF, standard library only.

grid_stats.read_grid loads every band into Python lists, which is too much
memory for the 20 m tiles (21 bands x 722,176 pixels each). read_bands
decompresses the same deflate-compressed, tiled, pixel-interleaved float32
layout but keeps only the named bands, as array('f') rows of width*height.

Usage as a library: read_bands(path, ["wildfire:in_zone"]) -> (bands, meta)
"""
from __future__ import annotations

import re
import sys
import zlib
from array import array

from grid_stats import read_tags


def read_bands(path: str, wanted: list[str]):
    data = open(path, "rb").read()
    bo, t = read_tags(data)
    width, height = t[256][0], t[257][0]
    spp = t[277][0]
    assert t[259][0] == 8, "expected deflate compression"
    assert t[284][0] == 1, "expected pixel-interleaved bands"
    assert t.get(317, (1,))[0] == 1, "expected no predictor"
    assert set(t[339]) == {3} and set(t[258]) == {32}, "expected float32"
    tw, th = t[322][0], t[323][0]
    names = dict((int(s), n) for s, n in re.findall(
        r'<Item name="DESCRIPTION" sample="(\d+)" role="description">([^<]*)</Item>',
        t.get(42112, "")))
    index = {n: s for s, n in names.items()}
    missing = [w for w in wanted if w not in index]
    if missing:
        raise KeyError(f"{path}: bands {missing} not in {sorted(index)}")
    out = {w: array("f", [float("nan")]) * (width * height) for w in wanted}
    swap = (bo == "<") != (sys.byteorder == "little")
    tiles_across = (width + tw - 1) // tw
    for k, (to, tb) in enumerate(zip(t[324], t[325])):
        vals = array("f")
        vals.frombytes(zlib.decompress(data[to:to + tb]))
        if swap:
            vals.byteswap()
        ty, tx = divmod(k, tiles_across)
        ncol = min(tw, width - tx * tw)
        for w in wanted:
            band = vals[index[w]::spp]  # tw*th values, row-major in the tile
            dst = out[w]
            for r in range(th):
                y = ty * th + r
                if y >= height:
                    break
                dst[y * width + tx * tw: y * width + tx * tw + ncol] = band[r * tw: r * tw + ncol]
    scale, tie = t[33550], t[33922]
    meta = {"width": width, "height": height, "pixel_deg": scale[0],
            "west": tie[3], "north": tie[4], "bands": [names[i] for i in sorted(names)]}
    return out, meta
