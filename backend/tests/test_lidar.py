"""LiDAR products: 3D Tiles point cloud and terrain grid from a synthetic LAZ tile."""

import base64
import json

import pytest

np = pytest.importorskip("numpy")
laspy = pytest.importorskip("laspy")
pytest.importorskip("py3dtiles")

from twin_api.lidar.dtm import ground_grid  # noqa: E402
from twin_api.lidar.tiles import build_tileset, store_tileset  # noqa: E402
from twin_api.storage import LocalStorage  # noqa: E402

# 200 m x 200 m around Valencia's town hall in EPSG:25830 (UTM 30N).
E0, N0 = 725600.0, 4372500.0
ORIGIN = {"lon": -0.3763, "lat": 39.4699, "m_per_deg_lon": 85972.0, "m_per_deg_lat": 110574.0}


def make_laz(path):
    rng = np.random.default_rng(1)
    n = 20000
    header = laspy.LasHeader(point_format=7, version="1.4")
    header.offsets = [E0, N0, 0]
    header.scales = [0.01, 0.01, 0.01]
    header.add_crs(__import__("pyproj").CRS.from_epsg(25830))
    las = laspy.LasData(header)
    x = E0 + rng.uniform(0, 200, n)
    y = N0 + rng.uniform(0, 200, n)
    ground = rng.uniform(0, 1, n) < 0.6
    las.x, las.y = x, y
    las.z = np.where(ground, 10.0 + (x - E0) * 0.01, 25.0)
    las.classification = np.where(ground, 2, 6).astype(np.uint8)
    las.red = las.green = las.blue = np.full(n, 30000, dtype=np.uint16)
    las.write(path)
    return path


def test_ground_grid_reads_ground_points(tmp_path):
    laz = make_laz(tmp_path / "t.laz")
    extent = [-150.0, -150.0, 350.0, 350.0]
    grid = ground_grid([laz], "EPSG:25830", ORIGIN, extent, ["src_x"], "test")
    assert grid["key"] == "elevation" and grid["encoding"]["dtype"] == "uint16"
    assert grid["width"] * grid["height"] <= 4_000_000
    values = np.frombuffer(base64.b64decode(grid["data"]), dtype="<u2")
    heights = values * grid["encoding"]["scale"] + grid["encoding"]["offset"]
    assert len(values) == grid["width"] * grid["height"]
    # Ground lies between 10 and 12 m; building returns at 25 m are not ground.
    assert 9.5 < heights.min() and heights.max() < 12.5


def test_tileset_is_built_and_stored(tmp_path):
    laz = make_laz(tmp_path / "t.laz")
    tileset = build_tileset([laz], tmp_path / "tiles", "EPSG:25830", jobs=1)
    body = json.loads(tileset.read_text())
    assert body["asset"]["version"] == "1.0" and "root" in body
    manifest = store_tileset(tmp_path / "tiles", LocalStorage(tmp_path / "store"))
    assert "tileset.json" in manifest["files"] and any(k.endswith(".pnts") for k in manifest["files"])
