"""Exposure statistics from an export_grid GeoTIFF, standard library only.

Reads the deflate-compressed, tiled, pixel-interleaved float32 GeoTIFFs that
export_grid returns and reports, for the compared hazards, the residents in
each zone (people band x in_zone band, summed: check_city's own measure at
100 m), the residents in at least one zone (lower and upper bound), and the
residents and built surface on cells outside every compared zone.

Grid wraps one or more of these files on a shared cell layout for the analysis
modules (systems/, network), with bands addressed by name and cell lookups.

Usage (from backend/): uv run python -m twin_api.grid <grid_100m.tif> [--json out.json]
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


def read_grid(path: str, keep=None):
    """Band names, bands (flat row-major lists, NaN = no data) and grid metadata.

    keep: optional set of band names; other bands come back as None, which saves
    memory on large grids (a 20 m tile has about 15 million values)."""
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
    wanted = [b for b in range(spp) if keep is None or band_names[b] in keep]
    bands = [[math.nan] * (width * height) if b in wanted else None for b in range(spp)]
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
                for b in wanted:
                    bands[b][idx] = vals[base + b]
    scale = t[33550]
    tie = t[33922]
    meta = {"width": width, "height": height, "pixel_deg": scale[0],
            "west": tie[3], "north": tie[4]}
    return band_names, bands, meta


def num(v: float) -> float:
    return 0.0 if (v is None or math.isnan(v)) else v


LAYOUT_KEYS = ("width", "height", "pixel_deg", "west", "north")


class Grid:
    """export_grid GeoTIFFs on one cell layout, bands addressed by name.

    Cells are numbered row by row from the north-west corner (i = row * w + col).
    With several files, every file must have the layout of the first. A band name
    that occurs twice keeps the last band read, or the first with first_wins=True.
    """

    def __init__(self, *paths, first_wins: bool = False):
        self.bands = {}
        self.meta = None
        for path in paths:
            names, bands, meta = read_grid(str(path))
            if self.meta is None:
                self.meta = meta
            else:
                for k in LAYOUT_KEYS:
                    assert abs(meta[k] - self.meta[k]) < 1e-12, f"grid layout differs in {k}: {path}"
            for name, band in zip(names, bands):
                if first_wins:
                    self.bands.setdefault(name, band)
                else:
                    self.bands[name] = band
        m = self.meta
        self.w, self.h, self.px = m["width"], m["height"], m["pixel_deg"]
        self.west, self.north = m["west"], m["north"]
        self.n = self.w * self.h

    def band(self, name):
        return self.bands[name]

    def gxy(self, lon, lat):
        """Fractional column and row of the point (0, 0 is the north-west corner)."""
        return (lon - self.west) / self.px, (self.north - lat) / self.px

    def cell_of(self, lon, lat):
        """Index of the cell that holds the point, None outside the grid."""
        c = math.floor((lon - self.west) / self.px)
        r = math.floor((self.north - lat) / self.px)
        if 0 <= r < self.h and 0 <= c < self.w:
            return r * self.w + c
        return None

    def cell_trunc(self, lon, lat):
        """Like cell_of, but rounds toward zero as twin_api.network does: a point
        less than one cell west or north of the grid falls into the first column or row."""
        x, y = int((lon - self.west) / self.px), int((self.north - lat) / self.px)
        return y * self.w + x if 0 <= x < self.w and 0 <= y < self.h else None

    def centre(self, i):
        r, c = divmod(i, self.w)
        return self.west + (c + 0.5) * self.px, self.north - (r + 0.5) * self.px

    def cells(self, x0, y0, x1, y1, clamp=False):
        """Cells overlapping a lon/lat box. None if the box leaves the grid
        (unless clamp)."""
        c0 = math.floor((x0 - self.west) / self.px)
        c1 = math.floor((x1 - self.west) / self.px)
        r0 = math.floor((self.north - y1) / self.px)
        r1 = math.floor((self.north - y0) / self.px)
        if clamp:
            c0, r0 = max(c0, 0), max(r0, 0)
            c1, r1 = min(c1, self.w - 1), min(r1, self.h - 1)
        elif c0 < 0 or r0 < 0 or c1 >= self.w or r1 >= self.h:
            return None
        return [r * self.w + c for r in range(r0, r1 + 1) for c in range(c0, c1 + 1)]


def exposure(names, bands, compared=COMPARED) -> dict:
    """Exposure of one 100 m grid: totals, per compared zone, any zone and outside every zone.

    The one implementation of this measure: the command line below and
    twin_api.analyze.exposure both call it."""
    col = {n: i for i, n in enumerate(names)}
    pop = bands[col["population"]]
    built = bands[col["built_surface"]]
    present = [h for h in compared if h in col]
    res = {"bands_used": ["population", "built_surface"] + present}
    res["population_total"] = round(sum(num(v) for v in pop))
    res["built_m2_total"] = round(sum(num(v) for v in built))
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
        mx, sm = max(shares, default=0.0), min(1.0, sum(shares))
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
    return res


def main() -> int:
    path = sys.argv[1]
    out = sys.argv[sys.argv.index("--json") + 1] if "--json" in sys.argv else None
    names, bands, meta = read_grid(path)
    res = {"file": path, "grid": meta, **exposure(names, bands)}
    print(json.dumps(res, indent=1))
    if out:
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(res, fh, indent=1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
