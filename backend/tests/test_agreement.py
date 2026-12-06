"""Source agreement: the grid_gap method, the import stage and the stored results."""

import base64
import json
import math
import struct
import zlib
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]

FRAME = {"lon": -0.4, "lat": 39.4, "m_per_deg_lon": 85_959.0, "m_per_deg_lat": 110_574.0}


def deg_grid(values, west=-0.4, north=39.45, step=0.00058):
    """An EPSG:4326 grid of about 50 m cells at Valencia's latitude."""
    from twin_api.agreement.methods import Grid

    return Grid(values=np.asarray(values, dtype=np.float64), west=west, north=north,
                step_x=step, step_y=step, crs="EPSG:4326")


def local_grid(values, west=0.0, north=10_000.0, step=10.0):
    from twin_api.agreement.methods import Grid

    return Grid(values=np.asarray(values, dtype=np.float64), west=west, north=north,
                step_x=step, step_y=step, crs="local")


def gap(a, b, **kw):
    from twin_api.agreement.methods import grid_gap

    return grid_gap(a, b, frame_origin=kw.pop("frame_origin", FRAME),
                    tolerance=kw.pop("tolerance", 2.0), agree_share=0.9, partial_share=0.7, **kw)


def test_identical_grids_agree():
    a = deg_grid(np.arange(1600, dtype=float).reshape(40, 40) / 10)
    verdict, metrics, worst, note = gap(a, deg_grid(a.values.copy()))
    assert verdict == "agree" and note is None
    assert metrics["share_within"] == 1.0 and metrics["median_abs_gap"] == 0
    assert metrics["bias"] == 0 and metrics["cells_compared"] == 1600


def test_constant_offset_disagrees_with_bias():
    a = deg_grid(np.full((40, 40), 15.0))
    verdict, metrics, _, _ = gap(a, deg_grid(a.values + 3.0))
    assert verdict == "disagree"
    assert metrics["bias"] == pytest.approx(3.0) and metrics["share_within"] == 0


def test_nan_cells_are_excluded():
    values = np.full((40, 40), 15.0)
    values[:20] = np.nan
    verdict, metrics, _, _ = gap(deg_grid(values), deg_grid(np.full((40, 40), 15.0)))
    assert metrics["cells_compared"] == 800
    assert metrics["coverage"] == pytest.approx(1.0)  # every cell the coarser grid has data for
    assert all(math.isfinite(v) for v in metrics.values())


def test_fine_local_grid_is_binned_into_coarse_degree_grid():
    # A 50 m PangeAI pixel holds 25 LiDAR cells of 10 m; the mean is known per pixel.
    from twin_api.agreement.methods import Grid

    step_x = 50.0 / FRAME["m_per_deg_lon"]
    step_y = 50.0 / FRAME["m_per_deg_lat"]
    height, width = 40, 40
    coarse_values = np.fromfunction(lambda r, c: 10.0 + (r + c) / 100, (height, width))
    a = Grid(values=coarse_values, west=FRAME["lon"], north=FRAME["lat"] + height * step_y,
             step_x=step_x, step_y=step_y, crs="EPSG:4326")
    fine = np.zeros((height * 5, width * 5))
    for r in range(height):
        for c in range(width):
            fine[r * 5:(r + 1) * 5, c * 5:(c + 1) * 5] = 10.0 + (r + c) / 100
    b = local_grid(fine, west=0.0, north=height * 50.0, step=10.0)
    # Coarse pixel (0,1) has data in only 10 of its 25 fine cells: not compared.
    b.values[0:5, 5:8] = np.nan
    verdict, metrics, _, _ = gap(a, b)
    assert metrics["cells_compared"] == height * width - 1
    assert metrics["coverage"] == pytest.approx(1599 / 1600, abs=0.001)
    assert metrics["median_abs_gap"] == pytest.approx(0.0, abs=0.001)
    assert verdict == "agree"


def test_low_coverage_is_not_comparable():
    values_a = np.full((40, 40), 15.0)
    values_a[36:] = np.nan  # the coarser grid has data on 90 % of its cells
    b_values = np.full((40, 40), np.nan)
    b_values.flat[:144] = 15.0  # 10 % of the cells the coarser grid has data for
    verdict, metrics, _, note = gap(deg_grid(values_a), deg_grid(b_values))
    assert verdict == "not_comparable" and "10%" in note.replace(" ", "")


def test_too_few_cells_is_not_comparable():
    verdict, metrics, _, note = gap(deg_grid(np.full((20, 20), 15.0)), deg_grid(np.full((20, 20), 15.0)))
    assert verdict == "not_comparable" and metrics["cells_compared"] == 400


def test_worst_spots_are_spaced():
    values = np.full((40, 40), 15.0)
    b = values.copy()
    # Two large gaps in adjacent cells: only the larger may be listed.
    b[20, 20] = 30.0
    b[20, 21] = 25.0
    b[5, 35] = 28.0
    _, _, worst, _ = gap(deg_grid(values), deg_grid(b))
    assert len(worst) <= 10
    gaps = sorted((w[4] for w in worst), reverse=True)
    assert gaps[0] == pytest.approx(15.0)
    assert pytest.approx(13.0) in gaps  # the far cell
    assert not any(w[4] == pytest.approx(10.0) for w in worst)  # the smaller adjacent cell


def test_lidar_grid_decodes_city_part_entry():
    from twin_api.agreement.methods import lidar_grid

    heights = (np.arange(12 * 15, dtype=float).reshape(12, 15) / 10) + 3.0
    heights[0, 0] = np.nan
    low = math.floor(np.nanmin(heights)) - 1.0
    encoded = np.clip(np.round((np.where(np.isnan(heights), 0, heights) - low) / 0.1) + 1, 1, 65535)
    encoded = encoded.astype("<u2")
    encoded[0, 0] = 0
    entry = {
        "key": "elevation", "width": 15, "height": 12, "extent": [100.0, 200.0, 250.0, 320.0],
        "encoding": {"dtype": "uint16", "scale": 0.1, "offset": low - 0.1, "nodata": 0},
        "receipt_ids": ["src_test"], "data": base64.b64encode(encoded.tobytes()).decode("ascii"),
    }
    grid = lidar_grid(entry)
    assert grid.crs == "local" and grid.step_x == pytest.approx(10.0)
    assert np.isnan(grid.values[0, 0])
    np.testing.assert_allclose(grid.values[1:], heights[1:], atol=0.05)


def write_grid_tif(path: Path, bands: dict[str, np.ndarray], west: float, north: float, step: float):
    """A minimal float32 tiled deflate GeoTIFF readable by twin_api.grid.read_grid."""
    names = list(bands)
    height, width = next(iter(bands.values())).shape
    spp = len(names)
    raw = bytearray()
    for r in range(height):
        for c in range(width):
            for name in names:
                raw += struct.pack("<f", float(bands[name][r, c]))
    blob = zlib.compress(bytes(raw))
    gdal_meta = ("<GDALMetadata>" + "".join(
        f'<Item name="DESCRIPTION" sample="{i}" role="description">{n}</Item>'
        for i, n in enumerate(names)) + "</GDALMetadata>").encode()

    def pack(fmt, vals):
        return struct.pack("<" + fmt * len(vals), *vals)

    # (tag, type, count, raw bytes); type 2 = ASCII, 3 = SHORT, 4 = LONG, 12 = DOUBLE.
    entries = [
        (256, 3, pack("H", [width])), (257, 3, pack("H", [height])),
        (258, 3, pack("H", [32] * spp)), (259, 3, pack("H", [8])),
        (277, 3, pack("H", [spp])), (284, 3, pack("H", [1])), (317, 3, pack("H", [1])),
        (322, 3, pack("H", [width])), (323, 3, pack("H", [height])),
        (325, 4, pack("I", [len(blob)])), (339, 3, pack("H", [3] * spp)),
        (33550, 12, pack("d", [step, step, 0.0])),
        (33922, 12, pack("d", [0.0, 0.0, 0.0, west, north, 0.0])),
        (42112, 2, gdal_meta + b"\0"),
    ]
    ifd_size = 2 + 12 * (len(entries) + 1) + 4
    extra_len = sum(len(rawv) for _, _, rawv in entries if len(rawv) > 4)
    values_at = 8 + ifd_size
    data_at = values_at + extra_len
    entries.append((324, 4, pack("I", [data_at])))
    entries.sort()
    head = bytearray(b"II*\x00" + struct.pack("<I", 8))
    ifd = bytearray(struct.pack("<H", len(entries)))
    extra = bytearray()
    for tag, typ, rawv in entries:
        count = {2: 1, 3: 2, 4: 4, 12: 8}[typ]
        n = len(rawv) // count
        if len(rawv) <= 4:
            ifd += struct.pack("<HHI", tag, typ, n) + rawv.ljust(4, b"\0")
        else:
            ifd += struct.pack("<HHII", tag, typ, n, values_at + len(extra))
            extra += rawv
    ifd += struct.pack("<I", 0)
    head += ifd + extra
    assert len(head) == data_at
    path.write_bytes(bytes(head) + blob)


def test_comparison_contract_example():
    from twin_api.agreement.models import Comparison

    Comparison.model_validate_json((REPO / "contracts/examples/comparison.json").read_text())


def lidar_entry(heights: np.ndarray, extent=(0.0, 0.0, 2000.0, 2000.0), cell=10.0,
                receipt_ids=("src_lidar_1",)):
    low = math.floor(float(np.nanmin(heights))) - 1.0
    encoded = np.clip(np.round((np.where(np.isnan(heights), 0, heights) - low) / 0.1) + 1, 1, 65535)
    encoded = encoded.astype("<u2")
    encoded[np.isnan(heights)] = 0
    return {
        "key": "elevation", "width": heights.shape[1], "height": heights.shape[0],
        "extent": list(extent),
        "encoding": {"dtype": "uint16", "scale": 0.1, "offset": low - 0.1, "nodata": 0},
        "receipt_ids": list(receipt_ids), "data": base64.b64encode(encoded.tobytes()).decode("ascii"),
    }


def stage_inputs(tmp_path, cells=60):
    """A grid.flood GeoTIFF and a LiDAR entry over the same extent, both mostly 10 m."""
    from twin_api.agreement.methods import Grid  # noqa: F401

    step_x = 50.0 / FRAME["m_per_deg_lon"]
    step_y = 50.0 / FRAME["m_per_deg_lat"]
    height = width = cells
    elevation = np.fromfunction(lambda r, c: 10.0 + (r + c) / 1000, (height, width))
    tif = tmp_path / "flood.tif"
    write_grid_tif(tif, {"elevation": elevation, "flood_river": np.zeros((height, width))},
                   west=FRAME["lon"], north=FRAME["lat"] + height * step_y, step=step_x)
    fine = np.zeros((height * 5, width * 5))
    for r in range(height):
        for c in range(width):
            fine[r * 5:(r + 1) * 5, c * 5:(c + 1) * 5] = 10.0 + (r + c) / 1000
    # The local grid covers x 0..3000 m, y 0..3000 m; the degree grid is wider in y.
    entry = lidar_entry(fine, extent=(0.0, 0.0, width * 50.0, height * 50.0))
    pangeai = {"grid.flood": (tif, ["call_flood_1"])}
    return pangeai, [entry], {"step_x": step_x, "step_y": step_y, "height": height}


def test_stage_skips_pair_without_lidar_silently(tmp_path):
    from twin_api.agreement.stage import compare_revision

    pangeai, _, _ = stage_inputs(tmp_path)
    assert compare_revision(pangeai_grids=pangeai, city_grids=[], frame_origin=FRAME) == ([], [])


def test_stage_turns_source_error_into_skip_line(tmp_path):
    from twin_api.agreement.stage import compare_revision

    pangeai, grids, _ = stage_inputs(tmp_path)
    tif = tmp_path / "no_elevation.tif"
    write_grid_tif(tif, {"flood_river": np.zeros((4, 4))}, west=FRAME["lon"], north=FRAME["lat"], step=0.001)
    comparisons, skipped = compare_revision(
        pangeai_grids={"grid.flood": (tif, ["call_flood_1"])}, city_grids=grids, frame_origin=FRAME)
    assert comparisons == []
    assert len(skipped) == 1 and skipped[0].startswith(
        "Agreement elevation.pangeai_lidar: KeyError")


def test_stage_turns_method_error_into_skip_line(tmp_path, monkeypatch):
    from twin_api.agreement import stage
    from twin_api.agreement.methods import Grid  # noqa: F401

    pangeai, grids, _ = stage_inputs(tmp_path, cells=40)
    monkeypatch.setattr(stage, "grid_gap", lambda *a, **k: (_ for _ in ()).throw(ValueError("x")))
    assert stage.compare_revision(pangeai_grids=pangeai, city_grids=grids, frame_origin=FRAME) == (
        [], ["Agreement elevation.pangeai_lidar: ValueError: x"])


def test_stage_builds_comparison_with_union_receipts(tmp_path):
    from twin_api.agreement.stage import compare_revision

    pangeai, grids, meta = stage_inputs(tmp_path)
    comparisons, skipped = compare_revision(
        pangeai_grids=pangeai, city_grids=grids, frame_origin=FRAME)
    assert skipped == []
    assert len(comparisons) == 1
    comparison = comparisons[0]
    assert comparison.key == "elevation.pangeai_lidar" and comparison.item == "elevation"
    assert comparison.verdict == "agree"
    assert set(comparison.receipt_ids) == {"call_flood_1", "src_lidar_1"}
    pangeai_source, lidar_source = comparison.sources
    assert (pangeai_source.role, pangeai_source.kind) == ("compared", "pangeai")
    assert (lidar_source.role, lidar_source.kind) == ("used", "lidar")
    assert lidar_source.resolution == "10 m cells"
