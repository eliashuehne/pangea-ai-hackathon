"""The 20 m cut of plan v1 on the 10 m lattice, as a library.

Plan v1 (PR #23, branch claude/housing-plan-v1-113445, scripts/build_plan.py)
split 100 m cells along the hazard zones instead of moving whole cells. This
module ports the part of v1 that decides which 10 m sub-cells are allowed land,
so that other analyses can use it without changing the plan on main:

* Zone masks: river and coast zones from the 50 m and 100 m exports as the
  native 30 m zone pixels that may hold zone (a superset), wildfire from the
  two 20 m exports, liquefaction and landslide from the 100 m export. Cells
  whose zone count the mask cannot reach are blocked whole (safety net).
* Margin: 20 m around river, coast and wildfire zones, 100 m around
  liquefaction and landslide (neither has a zone in Valencia today).
* Boundary: a sub-cell is deep inside the city if its 50 m cell and the eight
  neighbours of that cell carry data.
* Footprint: OSM building footprints sampled on 2 x 2 points per sub-cell.

The read_sites calibration and the lattice evidence of v1 are not ported; v1
recorded them in its plan_meta.json. Tests compare the zone counts with v1.
"""
from __future__ import annotations

import json
import math
import re
import sys
import zlib
from array import array
from pathlib import Path

from ..grid import COMPARED, num, read_grid, read_tags
from ..paths import REPO_ROOT as ROOT
from .build import GREEN, GRID_A, GRID_B

RAW = ROOT / "data/raw"
GRID_50 = RAW / "b208de52e1b9ee72_export-grid-flood-coast-flood-river-elev.tif"
GRID_20N = RAW / "f918acca8b8e9845_export-grid-land-cover-wildfire.tif"
GRID_20S = RAW / "3196f065595ece15_export-grid-land-cover-wildfire.tif"
BUILDINGS = RAW / "1c93ea29099c3ea4_export-features-buildings.geojson"
CALLS = {"people": "6b9539797ece4388", "land": "28b471bd4bc88dc6", "flood_50m": "b208de52e1b9ee72",
         "wildfire_20m_north": "f918acca8b8e9845", "wildfire_20m_south": "3196f065595ece15",
         "buildings": "1c93ea29099c3ea4"}
SUB = 10  # sub-cells per 100 m cell edge
NATIVE = {"flood_river:in_zone": 3, "flood_coast": 3}  # zone pixel edge in sub-cells (30 m)
MARGIN_SUB = {"flood_river:in_zone": 2, "flood_coast": 2, "wildfire:in_zone": 2,
              "liquefaction:in_zone": 10, "landslide:in_zone": 10}
MIN_KEPT_TO_RECEIVE = 50  # v1: a cut cell receives only if it keeps >= 50 of 100 sub-cells


def read_bands(path: str, wanted: list[str]):
    """Only the named bands of an export_grid GeoTIFF, as array('f'); for the large 20 m tiles."""
    data = open(path, "rb").read()
    bo, t = read_tags(data)
    width, height = t[256][0], t[257][0]
    spp = t[277][0]
    assert t[259][0] == 8 and t[284][0] == 1 and t.get(317, (1,))[0] == 1
    assert set(t[339]) == {3} and set(t[258]) == {32}
    tw, th = t[322][0], t[323][0]
    names = dict((int(s), n) for s, n in re.findall(
        r'<Item name="DESCRIPTION" sample="(\d+)" role="description">([^<]*)</Item>', t.get(42112, "")))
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
            band = vals[index[w]::spp]
            dst = out[w]
            for r in range(th):
                y = ty * th + r
                if y >= height:
                    break
                dst[y * width + tx * tw: y * width + tx * tw + ncol] = band[r * tw: r * tw + ncol]
    scale, tie = t[33550], t[33922]
    return out, {"width": width, "height": height, "pixel_deg": scale[0], "west": tie[3], "north": tie[4]}


class Lattice:
    """10 x 10 sub-cells per 100 m cell; other grids nest by integer offsets."""

    def __init__(self, meta100):
        self.W, self.H = meta100["width"], meta100["height"]
        self.px, self.west, self.north = meta100["pixel_deg"], meta100["west"], meta100["north"]
        self.ps = self.px / SUB
        self.SX, self.SY = self.W * SUB, self.H * SUB

    def nest(self, meta):
        k = meta["pixel_deg"] / self.ps
        oy = (self.north - meta["north"]) / self.ps
        ox = (meta["west"] - self.west) / self.ps
        for v in (k, oy, ox):
            assert abs(v - round(v)) < 1e-3, f"grid does not nest in the lattice: {meta}"
        return round(k), round(oy), round(ox)


def raster_rects(band, meta, nest):
    """Sub-cell rectangles (Y0, X0, Y1, X1) of raster cells with a share above 0, merged along rows."""
    k, oy, ox = nest
    w = meta["width"]
    rects, run = [], None
    for i, v in enumerate(band):
        hit = v == v and v > 0
        r, c = divmod(i, w)
        if run and (not hit or c == 0 or r != run[0]):
            rects.append((oy + k * run[0], ox + k * run[1], oy + k * run[0] + k - 1, ox + k * run[2] + k - 1))
            run = None
        if hit:
            run = (r, c, c) if run is None else (run[0], run[1], c)
    if run:
        rects.append((oy + k * run[0], ox + k * run[1], oy + k * run[0] + k - 1, ox + k * run[2] + k - 1))
    return rects


def possible_pixels(n, gy0, gx0, rasters):
    """Native n x n sub-cell pixels (on the global 10 m lattice) that may hold zone.

    A zone pixel puts a share above 0 into every raster cell it overlaps, so a
    pixel that overlaps any cell with share exactly 0 holds no zone.
    rasters: [(band, meta, nest)], the finest first. Returns sub-cell rectangles."""
    band, meta, (k, oy, ox) = rasters[0]
    w = meta["width"]
    cand = set()
    for i, v in enumerate(band):
        if v == v and v > 0:
            r, c = divmod(i, w)
            y0, x0 = oy + k * r, ox + k * c
            for gy in range((y0 + gy0) // n, (y0 + k - 1 + gy0) // n + 1):
                for gx in range((x0 + gx0) // n, (x0 + k - 1 + gx0) // n + 1):
                    cand.add((gy, gx))
    out = []
    for gy, gx in sorted(cand):
        y0, x0 = gy * n - gy0, gx * n - gx0
        y1, x1 = y0 + n - 1, x0 + n - 1
        ok = True
        for band_r, meta_r, (kr, oyr, oxr) in rasters:
            wr, hr = meta_r["width"], meta_r["height"]
            for r in range((y0 - oyr) // kr, (y1 - oyr) // kr + 1):
                for c in range((x0 - oxr) // kr, (x1 - oxr) // kr + 1):
                    if 0 <= r < hr and 0 <= c < wr:
                        v = band_r[r * wr + c]
                        if v == v and v <= 0:
                            ok = False
        if ok:
            out.append((y0, x0, y1, x1))
    return out


def paint(lat, arr: bytearray, rects, grow: int):
    SX, SY = lat.SX, lat.SY
    for y0, x0, y1, x1 in rects:
        xa, xb = max(0, x0 - grow), min(SX - 1, x1 + grow)
        if xa > xb:
            continue
        seg = b"\x01" * (xb - xa + 1)
        for yy in range(max(0, y0 - grow), min(SY - 1, y1 + grow) + 1):
            arr[yy * SX + xa: yy * SX + xb + 1] = seg


def count_in(lat, arr, y0, x0, y1, x1):
    SX = lat.SX
    y0, x0, y1, x1 = max(0, y0), max(0, x0), min(lat.SY - 1, y1), min(SX - 1, x1)
    if y0 > y1 or x0 > x1:
        return 0
    return sum(arr[yy * SX + x0: yy * SX + x1 + 1].count(1) for yy in range(y0, y1 + 1))


def footprint_samples(lat: Lattice, path: Path) -> bytearray:
    """OSM building footprint on a 2 x 2 point lattice per sub-cell (0..4 hits)."""
    foot = bytearray(lat.SX * lat.SY)
    feats = json.loads(path.read_text())["features"]
    for f in feats:
        g = f["geometry"]
        if not g or g["type"] not in ("Polygon", "MultiPolygon"):
            continue
        polys = [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]
        for poly in polys:
            rings = [[((lon - lat.west) / lat.ps, (lat.north - la) / lat.ps) for lon, la in ring]
                     for ring in poly]
            ys = [p[1] for ring in rings for p in ring]
            j0 = max(0, math.ceil(2 * min(ys) - 0.5))
            j1 = min(2 * lat.SY - 1, math.floor(2 * max(ys) - 0.5))
            edges = [(ring[n], ring[n + 1]) for ring in rings for n in range(len(ring) - 1)]
            for j in range(j0, j1 + 1):
                yc = (j + 0.5) / 2
                xs = []
                for (x1, y1), (x2, y2) in edges:
                    if (y1 <= yc < y2) or (y2 <= yc < y1):
                        xs.append(x1 + (yc - y1) * (x2 - x1) / (y2 - y1))
                xs.sort()
                row = (j // 2) * lat.SX
                for a, b in zip(xs[0::2], xs[1::2]):
                    i0 = max(0, math.ceil(2 * a - 0.5))
                    i1 = min(2 * lat.SX, math.ceil(2 * b - 0.5))
                    for i in range(i0, i1):
                        idx = row + i // 2
                        if foot[idx] < 255:
                            foot[idx] += 1
    return foot


def build() -> dict:
    """Masks of the v1 cut: blk (zone plus margin, bit per hazard), inb (deep inside), foot."""
    na, ba, ma = read_grid(str(GRID_A))
    nb, bb, mb = read_grid(str(GRID_B))
    lat = Lattice(ma)
    SX, SY = lat.SX, lat.SY
    A = {n: i for i, n in enumerate(na)}
    B = {n: i for i, n in enumerate(nb)}
    counted = [h for h in COMPARED if h in A]
    lc_bands = ["land_cover:built-up"] + ["land_cover:" + g for g in GREEN]
    f50, m50 = read_bands(str(GRID_50), ["flood_coast", "flood_river:in_zone"])
    f20n, m20n = read_bands(str(GRID_20N), ["wildfire:in_zone"] + lc_bands)
    f20s, m20s = read_bands(str(GRID_20S), ["wildfire:in_zone"] + lc_bands)

    gy0, gx0 = round(-lat.north / lat.ps), round(lat.west / lat.ps)
    assert abs(-lat.north / lat.ps - gy0) < 1e-3 and abs(lat.west / lat.ps - gx0) < 1e-3
    n50, n20n, n20s, n100 = lat.nest(m50), lat.nest(m20n), lat.nest(m20s), lat.nest(ma)
    zmask = {h: bytearray(SX * SY) for h in counted}
    dmask = {h: bytearray(SX * SY) for h in counted}
    info = {}
    for h in ("flood_river:in_zone", "flood_coast"):
        rects = possible_pixels(NATIVE[h], gy0, gx0, [(f50[h], m50, n50), (ba[A[h]], ma, n100)])
        paint(lat, zmask[h], rects, 0)
        info[h] = {"possible_zone_pixels": len(rects)}
    paint(lat, zmask["wildfire:in_zone"],
          raster_rects(f20n["wildfire:in_zone"], m20n, n20n) + raster_rects(f20s["wildfire:in_zone"], m20s, n20s), 0)
    info["wildfire:in_zone"] = {}
    for h in ("liquefaction:in_zone", "landslide:in_zone"):
        paint(lat, zmask[h], raster_rects(ba[A[h]], ma, n100), 0)
        info[h] = {}
    # safety net: every raster cell's zone count must fit in the mask, else the cell is blocked whole
    nets = {"flood_river:in_zone": [(f50["flood_river:in_zone"], m50, n50, 25),
                                    (ba[A["flood_river:in_zone"]], ma, n100, 100)],
            "flood_coast": [(f50["flood_coast"], m50, n50, 25), (ba[A["flood_coast"]], ma, n100, 100)],
            "wildfire:in_zone": [(f20n["wildfire:in_zone"], m20n, n20n, 4),
                                 (f20s["wildfire:in_zone"], m20s, n20s, 4),
                                 (ba[A["wildfire:in_zone"]], ma, n100, 100)]}
    for h, grids_h in nets.items():
        short = []
        for band, meta, (k, oy, ox), per in grids_h:
            w = meta["width"]
            for i, v in enumerate(band):
                if not (v == v and v > 0):
                    continue
                r, c = divmod(i, w)
                y0, x0 = oy + k * r, ox + k * c
                want = v * per
                if abs(want - round(want)) > 1e-3:
                    want = math.floor(want)
                if count_in(lat, zmask[h], y0, x0, y0 + k - 1, x0 + k - 1) < round(want):
                    short.append((y0, x0, y0 + k - 1, x0 + k - 1))
        paint(lat, zmask[h], short, 0)
        info[h]["cells_short_blocked_whole"] = len(short)
    for h in counted:
        info[h]["zone_subcells"] = zmask[h].count(1)
        zm, rows = zmask[h], []
        for yy in range(SY):
            row = zm[yy * SX:(yy + 1) * SX]
            x = row.find(1)
            while x != -1:
                e = row.find(0, x)
                e = SX if e == -1 else e
                rows.append((yy, x, yy, e - 1))
                x = row.find(1, e) if e < SX else -1
        paint(lat, dmask[h], rows, MARGIN_SUB[h])
    acc = 0
    for bit_i, h in enumerate(counted):
        acc |= int.from_bytes(dmask[h], "little") << bit_i
    blk = bytearray(acc.to_bytes(SX * SY, "little"))

    k50, oy50, ox50 = n50
    w50, h50 = m50["width"], m50["height"]
    valid50 = [v == v for v in f50["flood_river:in_zone"]]
    inb = bytearray(SX * SY)
    for i, ok in enumerate(valid50):
        if not ok:
            continue
        r, c = divmod(i, w50)
        if not all(0 <= r + dr < h50 and 0 <= c + dc < w50 and valid50[(r + dr) * w50 + c + dc]
                   for dr in (-1, 0, 1) for dc in (-1, 0, 1)):
            continue
        y0, x0 = oy50 + k50 * r, ox50 + k50 * c
        for yy in range(max(0, y0), min(SY, y0 + k50)):
            a, b = yy * SX + max(0, x0), yy * SX + min(SX, x0 + k50)
            if a < b:
                inb[a:b] = b"\x01" * (b - a)

    lc20 = [(f20, m20) + lat.nest(m20) for f20, m20 in ((f20n, m20n), (f20s, m20s))]

    def lc_at(s):
        """(built-up share, green share) of the 20 m land-cover pixel under sub-cell s, or None."""
        yy, xx = divmod(s, SX)
        for f20, m20, k, oy, ox in lc20:
            r, c = (yy - oy) // k, (xx - ox) // k
            if 0 <= r < m20["height"] and 0 <= c < m20["width"]:
                j = r * m20["width"] + c
                v = f20["land_cover:built-up"][j]
                if v == v:
                    return v, sum(num(f20["land_cover:" + g][j]) for g in GREEN)
        return None

    return {"lat": lat, "blk": blk, "inb": inb, "foot": footprint_samples(lat, BUILDINGS),
            "lc_at": lc_at, "zone_info": info, "ba": ba, "A": A, "bb": bb, "B": B, "meta": ma}


def kept_subcells(cut: dict, i: int) -> list:
    """Sub-cells of 100 m cell i that v1 keeps: outside every zone and margin, deep inside."""
    lat, blk, inb = cut["lat"], cut["blk"], cut["inb"]
    y, x = divmod(i, lat.W)
    out = []
    for yy in range(y * SUB, y * SUB + SUB):
        base = yy * lat.SX
        for xx in range(x * SUB, x * SUB + SUB):
            s = base + xx
            if blk[s] == 0 and inb[s]:
                out.append(s)
    return out
