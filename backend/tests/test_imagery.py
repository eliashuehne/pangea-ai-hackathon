"""The scene-to-ortho step: UTM transform, COG reading through Range requests, PNG output."""

from __future__ import annotations

import struct
import zlib
from datetime import date

import pytest

from twin_api.city.models import CityOrtho
from twin_api.opendata.fetch import Fetcher
from twin_api.workflow import imagery
from twin_api.workflow.imagery import ImageryError, lonlat_to_utm, ortho_from_scene
from twin_api.workflow.recipe import scene_args

# --- UTM ---------------------------------------------------------------------------


def test_utm_matches_published_values():
    # CN Tower, Toronto: 43 38' 33.24" N, 79 23' 13.70" W -> 17T 630084 4833438 (Wikipedia, UTM article).
    e, n = lonlat_to_utm(-(79 + 23 / 60 + 13.7 / 3600), 43 + 38 / 60 + 33.24 / 3600, 17)
    assert e == pytest.approx(630084, abs=1)
    assert n == pytest.approx(4833438, abs=1)
    assert lonlat_to_utm(3.0, 0.0, 31) == pytest.approx((500000.0, 0.0), abs=1e-6)
    assert lonlat_to_utm(3.0, -0.0000001, 31, south=True)[1] == pytest.approx(10000000.0, abs=0.1)


def test_utm_puts_the_scene_footprint_on_the_tile_edges():
    # find_scenes call ddcfed174bfed339 (data/calllog.jsonl): footprint of tile 31SBD, whose
    # COG has its upper left corner at 199980 E, 4400040 N and 10980 pixels of 10 m.
    corners = {
        (-0.49896480277672595, 39.69750082538408): (199980, 4400040),
        (-0.45024906258962005, 38.70992952974502): (199980, 4290240),
        (0.8113363003621146, 38.740378746353734): (309780, 4290240),
        (0.7803878365963612, 39.72903403736024): (309780, 4400040),
    }
    for (lon, lat), (e0, n0) in corners.items():
        e, n = lonlat_to_utm(lon, lat, 31)
        assert e == pytest.approx(e0, abs=2) and n == pytest.approx(n0, abs=2)


def test_scene_args_ask_for_the_bbox_centre_over_six_months():
    args = scene_args([-0.45, 39.27, -0.25, 39.57], date(2026, 12, 6))
    assert args == {"point": [-0.35, 39.42], "start": "2026-06-06", "end": "2026-12-06"}


# --- A synthetic COG ---------------------------------------------------------------

X0, Y0 = 725400.0, 4372530.0  # upper left corner, EPSG:32630
SIZE, TILE = 64, 16


def full_pixel(c: int, r: int) -> tuple[int, int, int]:
    return (c * 3 % 256, r * 3 % 256, 50)


def overview_pixel(c: int, r: int) -> tuple[int, int, int]:
    return (c * 5 % 256, r * 5 % 256, 200)


def _tiles(width: int, pixel, predictor: bool) -> list[bytes]:
    out = []
    for ty in range(width // TILE):
        for tx in range(width // TILE):
            raw = bytearray()
            for r in range(ty * TILE, ty * TILE + TILE):
                row = bytearray()
                for c in range(tx * TILE, tx * TILE + TILE):
                    row.extend(pixel(c, r))
                if predictor:
                    diff = bytearray(row)
                    for i in range(len(row) - 1, 2, -1):
                        diff[i] = (row[i] - row[i - 3]) % 256
                    row = diff
                raw.extend(row)
            out.append(zlib.compress(bytes(raw)))
    return out


def make_cog(predictor: bool = True) -> bytes:
    """A little-endian tiled deflate GeoTIFF of 64x64 RGB pixels of 10 m with one 2x overview."""
    levels = [(SIZE, _tiles(SIZE, full_pixel, predictor)), (SIZE // 2, _tiles(SIZE // 2, overview_pixel, predictor))]
    header_size = 4096
    data = bytearray()
    offsets = []
    for _, tiles in levels:
        offs = []
        for t in tiles:
            offs.append(header_size + len(data))
            data.extend(t)
        offsets.append(offs)

    head = bytearray(b"II*\x00" + struct.pack("<I", 8))
    extra = bytearray()  # out-of-line tag values, placed after the IFDs
    ifd_blobs = []
    for li, (width, tiles) in enumerate(levels):
        tags = [
            (254, 4, [1 if li else 0]),
            (256, 3, [width]), (257, 3, [width]), (258, 3, [8, 8, 8]), (259, 3, [8]),
            (262, 3, [2]), (277, 3, [3]), (284, 3, [1]), (317, 3, [2 if predictor else 1]),
            (322, 3, [TILE]), (323, 3, [TILE]),
            (324, 4, offsets[li]), (325, 4, [len(t) for t in tiles]), (339, 3, [1, 1, 1]),
        ]
        if li == 0:
            tags += [
                (33550, 12, [10.0, 10.0, 0.0]),
                (33922, 12, [0.0, 0.0, 0.0, X0, Y0, 0.0]),
                (34735, 3, [1, 1, 0, 2, 1024, 0, 1, 1, 3072, 0, 1, 32630]),
            ]
        ifd_blobs.append(sorted(tags))
    # Lay out: IFD0, IFD1, then values.
    ifd_sizes = [2 + 12 * len(t) + 4 for t in ifd_blobs]
    values_at = 8 + sum(ifd_sizes)
    fmt = {3: "H", 4: "I", 12: "d"}
    pos = 8
    for i, tags in enumerate(ifd_blobs):
        ifd = bytearray(struct.pack("<H", len(tags)))
        for tag, typ, vals in tags:
            raw = struct.pack("<" + fmt[typ] * len(vals), *vals)
            if len(raw) <= 4:
                ifd += struct.pack("<HHI", tag, typ, len(vals)) + raw.ljust(4, b"\0")
            else:
                ifd += struct.pack("<HHII", tag, typ, len(vals), values_at + len(extra))
                extra += raw
        nxt = pos + ifd_sizes[i] if i + 1 < len(ifd_blobs) else 0
        ifd += struct.pack("<I", nxt)
        head += ifd
        pos += ifd_sizes[i]
    head += extra
    assert len(head) <= header_size
    return bytes(head.ljust(header_size, b"\0") + data)


class RangeServer:
    def __init__(self, blob: bytes) -> None:
        self.blob = blob
        self.ranges: list[tuple[int, int]] = []

    def __call__(self, fetcher, source, method, url, params, body, headers):
        assert source == "sentinel-cogs" and method == "GET"
        start, end = (int(v) for v in headers["Range"].removeprefix("bytes=").split("-"))
        self.ranges.append((start, end))
        return self.blob[start:end + 1]


@pytest.fixture
def served(monkeypatch, tmp_path):
    def make(blob: bytes):
        server = RangeServer(blob)
        monkeypatch.setattr(Fetcher, "_http", lambda self, *a: server(self, *a))
        fetcher = Fetcher(tmp_path / "root", mode="live", replay_root=None, min_interval_s=0)
        return server, fetcher
    return make


def decode_png(png: bytes) -> tuple[int, int, list[bytes]]:
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    pos, idat, width = 8, b"", 0
    while pos < len(png):
        n, = struct.unpack(">I", png[pos:pos + 4])
        kind, body = png[pos + 4:pos + 8], png[pos + 8:pos + 8 + n]
        assert struct.unpack(">I", png[pos + 8 + n:pos + 12 + n])[0] == zlib.crc32(kind + body)
        if kind == b"IHDR":
            width, height, depth, colour = struct.unpack(">IIBB", body[:10])
            assert (depth, colour) == (8, 2)
        elif kind == b"IDAT":
            idat += body
        pos += 12 + n
    raw = zlib.decompress(idat)
    stride = width * 3 + 1
    rows = [raw[i * stride:(i + 1) * stride] for i in range(height)]
    assert all(r[0] == 0 for r in rows)
    return width, height, [r[1:] for r in rows]


SCENE = {"scene": {"href": "https://sentinel-cogs.example/30/S/YJ/TCI.tif", "date": "2026-09-08"}}
ORIGIN = {"lon": -0.3763, "lat": 39.4699, "m_per_deg_lon": 85992.91, "m_per_deg_lat": 110574.0}
BBOX = [-0.3763 - 0.002, 39.4699 - 0.0015, -0.3763 + 0.002, 39.4699 + 0.0015]


def _check_pixels(width, height, rows, pixel, res):
    west, south, east, north = BBOX
    for fx, fy in [(0.1, 0.1), (0.5, 0.5), (0.9, 0.2), (0.3, 0.85), (0.75, 0.6)]:
        x, y = int(fx * width), int(fy * height)
        lon = west + (x + 0.5) * (east - west) / width
        lat = north - (y + 0.5) * (north - south) / height
        e, n = lonlat_to_utm(lon, lat, 30)
        c, r = (e - X0) / res, (Y0 - n) / res
        got = tuple(rows[y][x * 3:x * 3 + 3])
        near = {pixel(int(c) + dc, int(r) + dr) for dc in (-1, 0, 1) for dr in (-1, 0, 1)}
        assert got == pixel(int(c), int(r)) or got in near, (x, y, got, c, r)


def test_ortho_from_a_synthetic_cog(served, tmp_path):
    server, fetcher = served(make_cog())
    part, images, receipts = ortho_from_scene(SCENE, "ddcfed174bfed339", BBOX, ORIGIN, fetcher, tmp_path / "job")

    model = CityOrtho.model_validate(part)
    image = model.images[0]
    assert image.file == "sentinel2.png" and image.bounds_lonlat == BBOX
    assert set(images) == {"ortho/sentinel2.png"}
    assert (tmp_path / "job/ortho/sentinel2.png").read_bytes() == images["ortho/sentinel2.png"]
    assert part["attribution"] == "Contains modified Copernicus Sentinel data 2026"
    assert part["receipt_ids"][0] == "ddcfed174bfed339"
    assert part["receipt_ids"][1:] == [r.call_id for r in receipts]
    assert all(r.source == "sentinel-cogs" and r.tool == "cog_range" for r in receipts)
    assert all(r.args["headers"]["Range"].startswith("bytes=") for r in receipts)
    # The header, then the needed tiles, which lie next to each other, in one request.
    assert len(server.ranges) == 2 and server.ranges[0] == (0, 65535)

    width, height, rows = decode_png(images["ortho/sentinel2.png"])
    assert (width, height) == (image.width, image.height)
    # 10 m pixels across about 344 m by 332 m.
    assert width == round(0.004 * ORIGIN["m_per_deg_lon"] / 10)
    assert height == round(0.003 * ORIGIN["m_per_deg_lat"] / 10)
    _check_pixels(width, height, rows, full_pixel, 10.0)


def test_small_max_px_reads_the_overview(served, tmp_path):
    _, fetcher = served(make_cog())
    part, images, _ = ortho_from_scene(SCENE, "ddcfed174bfed339", BBOX, ORIGIN, fetcher, tmp_path, max_px=20)
    width, height, rows = decode_png(images["ortho/sentinel2.png"])
    assert max(width, height) <= 20
    assert "overview level 1 (20 m pixels)" in part["note"]
    # Output pixels are coarser than 20 m here, so nearest neighbour skips some source pixels.
    for row in rows:
        for x in range(width):
            assert row[x * 3 + 2] == 200


def test_tiles_without_predictor(served, tmp_path):
    _, fetcher = served(make_cog(predictor=False))
    _, images, _ = ortho_from_scene(SCENE, "c", BBOX, ORIGIN, fetcher, tmp_path)
    width, height, rows = decode_png(images["ortho/sentinel2.png"])
    _check_pixels(width, height, rows, full_pixel, 10.0)


def test_pixels_outside_the_scene_are_black(served, tmp_path):
    _, fetcher = served(make_cog())
    # The scene ends 130 m east of the bbox centre; the bbox reaches 170 m east.
    bbox = [BBOX[0], BBOX[1], BBOX[2] + 0.004, BBOX[3]]
    _, images, _ = ortho_from_scene(SCENE, "c", bbox, ORIGIN, fetcher, tmp_path)
    width, _, rows = decode_png(images["ortho/sentinel2.png"])
    assert rows[5][(width - 1) * 3:] == b"\0\0\0"
    assert rows[5][2] == 50


def test_download_cap(served, tmp_path):
    _, fetcher = served(make_cog())
    with pytest.raises(ImageryError, match="over the cap"):
        ortho_from_scene(SCENE, "c", BBOX, ORIGIN, fetcher, tmp_path, max_bytes=100)


def test_bbox_outside_the_scene(served, tmp_path):
    _, fetcher = served(make_cog())
    with pytest.raises(ImageryError, match="does not cover"):
        ortho_from_scene(SCENE, "c", [2.0, 41.0, 2.01, 41.01], ORIGIN, fetcher, tmp_path)


def test_header_beyond_the_first_request_is_fetched(served, tmp_path, monkeypatch):
    monkeypatch.setattr(imagery, "HEADER_BYTES", 256)
    server, fetcher = served(make_cog())
    ortho_from_scene(SCENE, "c", BBOX, ORIGIN, fetcher, tmp_path)
    assert server.ranges[0] == (0, 255) and server.ranges[1][0] == 0 and server.ranges[1][1] > 255


def test_coalesce_merges_close_ranges():
    assert imagery._coalesce([(300, 400), (0, 100), (100, 200), (5000, 6000)], 150) == [(0, 400), (5000, 6000)]
