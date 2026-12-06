"""An aerial image of the project's ground from the Sentinel-2 scene PangeAI finds.

PangeAI's ``find_scenes`` returns one whole Sentinel-2 L2A scene: a Cloud-Optimized
GeoTIFF (``TCI.tif``, 3-band uint8 true colour, 10 m, in the UTM zone of the tile,
deflate compressed, tiled, with overviews). Its caveat says "clip it yourself", so
this module reads the COG header with an HTTP Range request, picks the overview
level whose resolution fits ``max_px`` across the bbox, fetches only the tiles that
cover the bbox (adjacent tiles in one Range request), resamples them by nearest
neighbour onto a north-up grid that is linear in longitude and latitude (the twin's
local equirectangular frame) and encodes a PNG.

The result is an ``ortho`` city part in the format of ``data/city/valencia/ortho.json``
(twin_api.city.models.CityOrtho) and its image, stored as the city part
``ortho/<file>``. The picture shows the ground; no number comes from it.

Every Range request goes through the open-data ``Fetcher`` and gets a source receipt;
the ortho part's ``receipt_ids`` list the find_scenes call id first, then those.

Standard library only.
"""

from __future__ import annotations

import itertools
import math
import struct
import sys
import zlib
from array import array
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from ..opendata.fetch import Fetcher, SourceReceipt

SOURCE = "sentinel-cogs"
TOOL = "cog_range"
LICENSE = "Copernicus Sentinel data, free and open (Copernicus licence)"
HEADER_BYTES = 65536
MAX_HEADER_BYTES = 16 * 1024 * 1024
MAX_DOWNLOAD_BYTES = 150 * 1024 * 1024
# Tiles closer than this in the file are fetched in one request.
COALESCE_GAP_BYTES = 1024 * 1024
ORTHO_FILE = "sentinel2.png"
SCENE_WINDOW_DAYS = 183
# Output pixels between exact UTM evaluations; positions in between are interpolated.
CONTROL_STEP = 32


class ImageryError(RuntimeError):
    """The scene cannot give an image for the bbox (format, coverage or size)."""


def scene_args(bbox: list[float], today: date) -> dict[str, Any]:
    """find_scenes arguments: the bbox centre and the last six months up to today."""
    west, south, east, north = bbox
    return {
        "point": [round((west + east) / 2, 4), round((south + north) / 2, 4)],
        "start": (today - timedelta(days=SCENE_WINDOW_DAYS)).isoformat(),
        "end": today.isoformat(),
    }


# --- WGS84 -> UTM (transverse Mercator, Krueger series to n^6) ---------------------

_A = 6378137.0
_F = 1 / 298.257223563
_K0 = 0.9996
_N = _F / (2 - _F)
_RECT = _A / (1 + _N) * (1 + _N**2 / 4 + _N**4 / 64 + _N**6 / 256)
_ALPHA = (
    _N / 2 - 2 * _N**2 / 3 + 5 * _N**3 / 16 + 41 * _N**4 / 180 - 127 * _N**5 / 288 + 7891 * _N**6 / 37800,
    13 * _N**2 / 48 - 3 * _N**3 / 5 + 557 * _N**4 / 1440 + 281 * _N**5 / 630 - 1983433 * _N**6 / 1935360,
    61 * _N**3 / 240 - 103 * _N**4 / 140 + 15061 * _N**5 / 26880 + 167603 * _N**6 / 181440,
    49561 * _N**4 / 161280 - 179 * _N**5 / 168 + 6601661 * _N**6 / 7257600,
    34729 * _N**5 / 80640 - 3418889 * _N**6 / 1995840,
    212378941 * _N**6 / 319334400,
)
_E2 = _F * (2 - _F)
_E = math.sqrt(_E2)


def utm_zone(lon: float) -> int:
    return min(60, max(1, int(math.floor((lon + 180) / 6)) + 1))


def lonlat_to_utm(lon: float, lat: float, zone: int, south: bool = False) -> tuple[float, float]:
    """Easting and northing in metres of a WGS84 point in the given UTM zone."""
    lam = math.radians(lon - (zone * 6 - 183))
    phi = math.radians(lat)
    s = math.sin(phi)
    # Conformal latitude.
    t = math.sinh(math.atanh(s) - _E * math.atanh(_E * s))
    xi_p = math.atan2(t, math.cos(lam))
    eta_p = math.atanh(math.sin(lam) / math.sqrt(1 + t * t))
    xi, eta = xi_p, eta_p
    for j, a in enumerate(_ALPHA, start=1):
        xi += a * math.sin(2 * j * xi_p) * math.cosh(2 * j * eta_p)
        eta += a * math.cos(2 * j * xi_p) * math.sinh(2 * j * eta_p)
    easting = 500000.0 + _K0 * _RECT * eta
    northing = _K0 * _RECT * xi + (10000000.0 if south else 0.0)
    return easting, northing


# --- COG header -------------------------------------------------------------------

_SIZES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8, 16: 8, 17: 8, 18: 8}
_FMTS = {1: "B", 3: "H", 4: "I", 6: "b", 7: "B", 8: "h", 9: "i", 11: "f", 12: "d", 16: "Q", 17: "q"}


class _NeedMore(Exception):
    def __init__(self, end: int) -> None:
        self.end = end


def _need(buf: bytes, start: int, size: int) -> bytes:
    if start + size > len(buf):
        raise _NeedMore(start + size)
    return buf[start:start + size]


def parse_ifds(buf: bytes) -> list[dict[int, Any]]:
    """All IFDs of a classic or Big TIFF whose header and tag data lie in ``buf``.

    Raises _NeedMore with the byte count needed when ``buf`` is too short.
    """
    if buf[:2] not in (b"II", b"MM"):
        raise ImageryError("scene is not a TIFF file")
    bo = "<" if buf[:2] == b"II" else ">"
    magic, = struct.unpack(bo + "H", _need(buf, 2, 2))
    if magic == 42:
        off, = struct.unpack(bo + "I", _need(buf, 4, 4))
        count_fmt, entry_size, inline, off_fmt = "H", 12, 4, "I"
    elif magic == 43:
        off, = struct.unpack(bo + "Q", _need(buf, 8, 8))
        count_fmt, entry_size, inline, off_fmt = "Q", 20, 8, "Q"
    else:
        raise ImageryError("scene is not a TIFF file")
    count_size = struct.calcsize(count_fmt)
    off_size = struct.calcsize(off_fmt)
    ifds = []
    seen = set()
    while off and off not in seen:
        seen.add(off)
        n, = struct.unpack(bo + count_fmt, _need(buf, off, count_size))
        table = _need(buf, off + count_size, n * entry_size + off_size)
        tags: dict[int, Any] = {}
        for i in range(n):
            e = table[i * entry_size:(i + 1) * entry_size]
            tag, typ = struct.unpack(bo + "HH", e[:4])
            cnt, = struct.unpack(bo + off_fmt, e[4:4 + off_size])
            size = _SIZES.get(typ, 1) * cnt
            if size <= inline:
                raw = e[4 + off_size:4 + off_size + size]
            else:
                vo, = struct.unpack(bo + off_fmt, e[4 + off_size:4 + 2 * off_size])
                if tag in (42112, 42113, 34737) and vo + size > len(buf):
                    continue  # metadata text that is not needed
                raw = _need(buf, vo, size)
            if typ == 2:
                tags[tag] = raw.rstrip(b"\0").decode(errors="replace")
            elif typ in (5, 10):
                tags[tag] = struct.unpack(bo + ("I" if typ == 5 else "i") * (2 * cnt), raw)
            elif typ in _FMTS:
                tags[tag] = struct.unpack(bo + _FMTS[typ] * cnt, raw)
        ifds.append(tags)
        off, = struct.unpack(bo + off_fmt, table[n * entry_size:n * entry_size + off_size])
    return ifds


def _epsg(tags: dict[int, Any]) -> int:
    keys = tags.get(34735)
    if not keys:
        raise ImageryError("scene has no GeoTIFF keys")
    for i in range(4, 4 + 4 * keys[3], 4):
        key, loc, _cnt, value = keys[i:i + 4]
        if key == 3072 and loc == 0:
            return value
    raise ImageryError("scene has no projected CRS code")


def _level(tags: dict[int, Any]) -> dict[str, Any]:
    for tag, name in ((322, "tile width"), (324, "tile offsets"), (325, "tile byte counts")):
        if tag not in tags:
            raise ImageryError(f"scene IFD has no {name}: not a tiled COG")
    if tags.get(259, (1,))[0] not in (1, 8, 32946):
        raise ImageryError(f"scene compression {tags[259][0]} is not supported (deflate only)")
    if tags.get(284, (1,))[0] != 1 or tags.get(277, (1,))[0] != 3 or set(tags.get(258, (8,))) != {8}:
        raise ImageryError("scene is not pixel-interleaved 3-band uint8")
    return {
        "width": tags[256][0], "height": tags[257][0],
        "tw": tags[322][0], "th": tags[323][0],
        "offsets": tags[324], "counts": tags[325],
        "compression": tags.get(259, (1,))[0], "predictor": tags.get(317, (1,))[0],
    }


def read_header(fetcher: Fetcher, href: str, license: str, attribution: str) -> tuple[dict[str, Any], list[SourceReceipt]]:
    """The scene's CRS, geotransform and tile index of every level, finest first."""
    size = HEADER_BYTES
    receipts = []
    while True:
        buf, receipt = fetcher.fetch(SOURCE, TOOL, href, headers={"Range": f"bytes=0-{size - 1}"},
                                     license=license, attribution=attribution, name="cog_header",
                                     summary=f"first {size} bytes (TIFF header and tile index) of {href}")
        receipts.append(receipt)
        try:
            ifds = parse_ifds(buf)
            break
        except _NeedMore as more:
            if len(buf) < size or more.end > MAX_HEADER_BYTES:
                raise ImageryError("scene header is cut off or larger than 16 MB") from None
            size = max(more.end, size * 2)
    full = [t for t in ifds if not (t.get(254, (0,))[0] & 1)] or ifds[:1]
    first = full[0]
    epsg = _epsg(first)
    if not (32601 <= epsg <= 32660 or 32701 <= epsg <= 32760):
        raise ImageryError(f"scene CRS EPSG:{epsg} is not WGS84 UTM")
    scale, tie = first.get(33550), first.get(33922)
    if not scale or not tie:
        raise ImageryError("scene has no pixel scale or tie point")
    x0 = tie[3] - tie[0] * scale[0]
    y0 = tie[4] + tie[1] * scale[1]
    # Overviews: reduced-resolution images (NewSubfileType bit 1) that are not masks (bit 4).
    levels = [_level(first)] + [_level(t) for t in ifds if t.get(254, (0,))[0] & 5 == 1]
    levels.sort(key=lambda lv: -lv["width"])
    for lv in levels:
        lv["rx"] = scale[0] * levels[0]["width"] / lv["width"]
        lv["ry"] = scale[1] * levels[0]["height"] / lv["height"]
    header = {"epsg": epsg, "zone": epsg % 100, "south": epsg > 32700, "x0": x0, "y0": y0,
              "levels": levels}
    return header, receipts


# --- Tiles ------------------------------------------------------------------------

def _undo_predictor(raw: bytearray, row_bytes: int, spp: int) -> bytearray:
    """Undo TIFF horizontal differencing (predictor 2) of uint8 samples in place."""
    little = sys.byteorder == "little"
    for start in range(0, len(raw), row_bytes):
        for c in range(spp):
            sl = slice(start + c, start + row_bytes, spp)
            acc = array("I", itertools.accumulate(raw[sl])).tobytes()
            raw[sl] = acc[0::4] if little else acc[3::4]
    return raw


def _decode_tile(data: bytes, lv: dict[str, Any]) -> bytearray:
    size = lv["tw"] * lv["th"] * 3
    if not data:
        return bytearray(size)
    raw = bytearray(zlib.decompress(data) if lv["compression"] != 1 else data)
    if len(raw) < size:
        raw.extend(bytes(size - len(raw)))
    if lv["predictor"] == 2:
        _undo_predictor(raw, lv["tw"] * 3, 3)
    elif lv["predictor"] != 1:
        raise ImageryError(f"scene predictor {lv['predictor']} is not supported")
    return raw


def _coalesce(ranges: list[tuple[int, int]], gap: int) -> list[tuple[int, int]]:
    """Merge (start, end) byte ranges, end exclusive, that are at most ``gap`` apart."""
    out: list[list[int]] = []
    for start, end in sorted(ranges):
        if out and start - out[-1][1] <= gap:
            out[-1][1] = max(out[-1][1], end)
        else:
            out.append([start, end])
    return [(s, e) for s, e in out]


# --- PNG --------------------------------------------------------------------------

def _chunk(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def encode_png(width: int, height: int, rgb_rows: list[bytes]) -> bytes:
    """An 8-bit RGB PNG of the rows (each width*3 bytes), filter type 0."""
    comp = zlib.compressobj(6)
    parts = [comp.compress(b"\x00" + bytes(row)) for row in rgb_rows]
    parts.append(comp.flush())
    return (b"\x89PNG\r\n\x1a\n"
            + _chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + _chunk(b"IDAT", b"".join(parts))
            + _chunk(b"IEND", b""))


# --- Ortho ------------------------------------------------------------------------

def ortho_from_scene(scene_payload: dict[str, Any], scene_call_id: str, bbox: list[float],
                     frame_origin: dict[str, float], fetcher: Fetcher, workdir: Path,
                     max_px: int = 4096, max_bytes: int = MAX_DOWNLOAD_BYTES
                     ) -> tuple[dict[str, Any], dict[str, bytes], list[SourceReceipt]]:
    """The ortho city part, its image as {"ortho/<file>": PNG bytes}, and the source receipts.

    ``scene_payload`` is find_scenes' ``payload`` (or its ``scene``); ``bbox`` is west,
    south, east, north in degrees; ``frame_origin`` holds m_per_deg_lon and m_per_deg_lat
    of the city frame. Raises ImageryError, or FetchError when a request fails.
    """
    scene = scene_payload.get("scene", scene_payload)
    href = scene["href"]
    scene_date = scene.get("date") or ""
    year = scene_date[:4] or str(date.today().year)
    attribution = f"Contains modified Copernicus Sentinel data {year}"
    west, south, east, north = bbox
    if not (east > west and north > south):
        raise ImageryError(f"bbox {bbox} is empty")

    header, receipts = read_header(fetcher, href, LICENSE, attribution)
    zone, is_south = header["zone"], header["south"]

    w_m = (east - west) * frame_origin["m_per_deg_lon"]
    h_m = (north - south) * frame_origin["m_per_deg_lat"]
    need_res = max(w_m, h_m) / max_px
    levels = header["levels"]
    lv = next((lv for lv in levels if lv["rx"] >= need_res), levels[-1])
    res = max(lv["rx"], need_res)
    out_w = max(1, min(max_px, round(w_m / res)))
    out_h = max(1, min(max_px, round(h_m / res)))

    def src(x: float, y: float) -> tuple[float, float]:
        """Source column and row (floats) at output pixel coordinates (x, y)."""
        lon = west + (x + 0.5) * (east - west) / out_w
        lat = north - (y + 0.5) * (north - south) / out_h
        e, n = lonlat_to_utm(lon, lat, zone, is_south)
        return (e - header["x0"]) / lv["rx"], (header["y0"] - n) / lv["ry"]

    # Control grid of exact positions; the window of source pixels is their hull.
    nx = max(2, math.ceil((out_w - 1) / CONTROL_STEP) + 1)
    ny = max(2, math.ceil((out_h - 1) / CONTROL_STEP) + 1)
    grid = [[src(i * CONTROL_STEP, j * CONTROL_STEP) for i in range(nx)] for j in range(ny)]
    edge = [p for line in grid for p in line]
    c0 = max(0, int(math.floor(min(p[0] for p in edge))) - 1)
    c1 = min(lv["width"], int(math.ceil(max(p[0] for p in edge))) + 1)
    r0 = max(0, int(math.floor(min(p[1] for p in edge))) - 1)
    r1 = min(lv["height"], int(math.ceil(max(p[1] for p in edge))) + 1)
    if c0 >= c1 or r0 >= r1:
        raise ImageryError(f"scene {href} does not cover bbox {bbox}")

    tw, th = lv["tw"], lv["th"]
    across = (lv["width"] + tw - 1) // tw
    tx0, tx1 = c0 // tw, (c1 - 1) // tw
    ty0, ty1 = r0 // th, (r1 - 1) // th
    tiles = [(tx, ty) for ty in range(ty0, ty1 + 1) for tx in range(tx0, tx1 + 1)]
    spans = {}
    for tx, ty in tiles:
        k = ty * across + tx
        spans[(tx, ty)] = (lv["offsets"][k], lv["offsets"][k] + lv["counts"][k])
    wanted = [s for s in spans.values() if s[1] > s[0]]
    requests = _coalesce(wanted, COALESCE_GAP_BYTES)
    total = sum(e - s for s, e in requests)
    if total > max_bytes:
        raise ImageryError(f"the bbox needs {total / 1e6:.0f} MB of scene tiles, over the cap of "
                           f"{max_bytes / 1e6:.0f} MB")

    blobs: list[tuple[int, bytes]] = []
    for start, end in requests:
        data, receipt = fetcher.fetch(
            SOURCE, TOOL, href, headers={"Range": f"bytes={start}-{end - 1}"}, license=LICENSE,
            attribution=attribution, name="cog_tiles",
            summary=f"{end - start} bytes of scene tiles (overview level {levels.index(lv)}) of {href}")
        if len(data) != end - start:
            raise ImageryError(f"Range request for bytes {start}-{end - 1} of {href} returned "
                               f"{len(data)} bytes")
        receipts.append(receipt)
        blobs.append((start, data))

    def tile_bytes(span: tuple[int, int]) -> bytes:
        if span[1] <= span[0]:
            return b""
        for start, data in blobs:
            if start <= span[0] and span[1] <= start + len(data):
                return data[span[0] - start:span[1] - start]
        raise AssertionError("tile outside the fetched ranges")

    # Mosaic of the window, pixel-interleaved RGB.
    win_w, win_h = c1 - c0, r1 - r0
    mosaic = bytearray(win_w * win_h * 3)
    for tx, ty in tiles:
        tile = _decode_tile(tile_bytes(spans[(tx, ty)]), lv)
        xa, xb = max(c0, tx * tw), min(c1, (tx + 1) * tw)
        for row in range(max(r0, ty * th), min(r1, (ty + 1) * th)):
            t0 = ((row - ty * th) * tw + (xa - tx * tw)) * 3
            m0 = ((row - r0) * win_w + (xa - c0)) * 3
            mosaic[m0:m0 + (xb - xa) * 3] = tile[t0:t0 + (xb - xa) * 3]
    # One plane per band with a black pixel at the end for samples outside the window.
    planes = [bytes(mosaic[b::3]) + b"\x00" for b in range(3)]
    outside = win_w * win_h
    del mosaic

    rows = []
    for y in range(out_h):
        j = min(y // CONTROL_STEP, ny - 2)
        fy = (y - j * CONTROL_STEP) / CONTROL_STEP
        top, bot = grid[j], grid[j + 1]
        line = [(top[i][0] + (bot[i][0] - top[i][0]) * fy, top[i][1] + (bot[i][1] - top[i][1]) * fy)
                for i in range(nx)]
        idx = []
        for i in range(nx - 1):
            xa = i * CONTROL_STEP
            xb = min(out_w, xa + CONTROL_STEP)
            if xa >= out_w:
                break
            (ca, ra), (cb, rb) = line[i], line[i + 1]
            dc, dr = (cb - ca) / CONTROL_STEP, (rb - ra) / CONTROL_STEP
            for k in range(xb - xa):
                c = math.floor(ca + dc * k) - c0
                r = math.floor(ra + dr * k) - r0
                idx.append(r * win_w + c if 0 <= c < win_w and 0 <= r < win_h else outside)
        row = bytearray(out_w * 3)
        for b in range(3):
            row[b::3] = bytes(map(planes[b].__getitem__, idx))
        rows.append(bytes(row))
    png = encode_png(out_w, out_h, rows)

    out_dir = Path(workdir) / "ortho"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / ORTHO_FILE).write_bytes(png)

    part = {
        "schema": 1,
        "source": f"Sentinel-2 L2A true colour image (TCI) of {scene_date}, found by PangeAI find_scenes "
                  f"(call {scene_call_id}), read from {href}",
        "licence": LICENSE,
        "attribution": attribution,
        "fetched": date.today().isoformat(),
        "note": (f"Sentinel-2 scene of {scene_date} in EPSG:{header['epsg']}, overview level "
                 f"{levels.index(lv)} ({lv['rx']:g} m pixels), clipped to the project bbox and resampled "
                 "by nearest neighbour to a north-up grid in longitude and latitude. It is a picture of "
                 "the ground, not a data source: no number in the twin comes from it. Images are served "
                 "at /api/v1/projects/{id}/city/ortho/{file}, coarsest first."),
        "receipt_ids": [scene_call_id] + [r.call_id for r in receipts],
        "images": [{
            "file": ORTHO_FILE,
            "bounds_lonlat": [west, south, east, north],
            "width": out_w,
            "height": out_h,
            "m_per_px": round(w_m / out_w, 2),
            "request": href,
        }],
    }
    return part, {f"ortho/{ORTHO_FILE}": png}, receipts
