"""Size limits of PangeAI exports: tile plans for any city, mosaic of grid parts, feature merge."""

import json
import math

import pytest

np = pytest.importorskip("numpy")

from twin_api.grid import read_array, read_grid, write_geotiff  # noqa: E402
from twin_api.paths import REPO_ROOT  # noqa: E402
from twin_api.workflow import tiling  # noqa: E402
from twin_api.workflow.assets import validate_grid  # noqa: E402

HAZARDS = next((REPO_ROOT / "data/raw").glob("6b9539797ece4388_*.tif"))
BBOXES = {
    "valencia": [-0.4325512, 39.2784496, -0.2725205, 39.566609],
    "karachi": [66.66, 24.75, 67.65, 25.64],
    "tokyo": [138.94, 35.50, 139.92, 35.90],
    "sao_paulo": [-46.83, -24.01, -46.36, -23.36],
    "small": [2.30, 48.84, 2.32, 48.86],
}


def test_refusal_message_is_parsed():
    msg = ("Hazard grid: 1444 x 1392 cells with 31 bands is over 1,000,000 cells or 16,000,000 "
           "across bands use a larger cell_m, a smaller area or fewer layers")
    assert tiling.refused_size(msg) == (1444, 1392, 31)
    assert tiling.is_size_refusal(msg)
    assert not tiling.is_size_refusal("boundary_ref not found")


@pytest.mark.parametrize("city", sorted(BBOXES))
@pytest.mark.parametrize("cell_m,layers", [(100, 9), (50, 3), (20, 2), (100, 10)])
def test_tiles_stay_under_both_limits_for_any_city(city, cell_m, layers):
    bbox = BBOXES[city]
    width, height, bands = tiling.estimate_size(bbox, cell_m, layers)
    tiles = tiling.grid_tiles(bbox, width, height, bands)
    for tile in tiles:
        w, h, _ = tiling.estimate_size(tile, cell_m, layers)
        assert w * h <= tiling.MAX_CELLS and w * h * bands <= tiling.MAX_CELL_BANDS
    # The tiles cover the bbox exactly.
    area = sum((t[2] - t[0]) * (t[3] - t[1]) for t in tiles)
    assert math.isclose(area, (bbox[2] - bbox[0]) * (bbox[3] - bbox[1]), rel_tol=1e-4)
    if width * height * bands <= tiling.SAFETY * tiling.MAX_CELL_BANDS and width * height <= tiling.SAFETY * tiling.MAX_CELLS:
        assert len(tiles) == 1


def test_karachi_refusal_gives_tiles_under_the_limits():
    tiles = tiling.grid_tiles(BBOXES["karachi"], 1444, 1392, 31)
    assert 4 <= len(tiles) <= 8
    for t in tiles:
        w, h, _ = tiling.estimate_size(t, 100, 9)
        assert w * h * 31 <= tiling.MAX_CELL_BANDS


def test_write_then_read_matches_the_toolkit_format(tmp_path):
    names, array, lay = read_array(HAZARDS)
    ref_names, ref_bands, ref_meta = read_grid(str(HAZARDS))
    assert names == ref_names and array.shape == (ref_meta["height"], ref_meta["width"], len(names))
    k = names.index("population")
    assert np.allclose(np.nan_to_num(array[:, :, k].ravel()), np.nan_to_num(np.array(ref_bands[k])))
    out = tmp_path / "copy.tif"
    write_geotiff(out, array, names, lay["west"], lay["north"], lay["pixel_deg"], lay["pixel_deg_y"])
    names2, bands2, meta2 = read_grid(str(out))
    assert names2 == names and meta2["width"] == ref_meta["width"]
    assert np.allclose(np.nan_to_num(np.array(bands2[k])), np.nan_to_num(np.array(ref_bands[k])))
    payload = {"width": ref_meta["width"], "height": ref_meta["height"], "bands": [{"layer": n} for n in names]}
    assert validate_grid(out, payload)["crs"] == "EPSG:4326"


def test_mosaic_of_parts_restores_the_grid_and_clips_to_the_boundary(tmp_path):
    names, array, lay = read_array(HAZARDS)
    h, w, _ = array.shape
    px, py = lay["pixel_deg"], lay["pixel_deg_y"]
    parts = []
    for i, (r0, r1, c0, c1) in enumerate([(0, h // 2, 0, w // 3), (0, h // 2, w // 3, w),
                                          (h // 2, h, 0, w // 3), (h // 2, h, w // 3, w)]):
        path = tmp_path / f"part{i}.tif"
        write_geotiff(path, array[r0:r1, c0:c1], names, lay["west"] + c0 * px, lay["north"] - r0 * py, px, py)
        parts.append(path)
    boundary = json.loads((REPO_ROOT / "data/boundary.geojson").read_text())["features"][0]["geometry"]
    merged = tiling.mosaic(parts, tmp_path / "merged.tif", boundary)
    assert (merged["width"], merged["height"]) == (w, h)
    _, out, _ = read_array(tmp_path / "merged.tif")
    k = names.index("population")
    # The toolkit already cleared cells outside the boundary: clipping again keeps nearly all people.
    assert np.nansum(out[:, :, k]) == pytest.approx(np.nansum(array[:, :, k]), rel=0.02)


def test_feature_parts_are_merged_once(tmp_path):
    a = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"id": "1"}, "geometry": {"type": "Point", "coordinates": [0, 0]}},
        {"type": "Feature", "properties": {"id": "2"}, "geometry": {"type": "Point", "coordinates": [1, 1]}}]}
    b = {"type": "FeatureCollection", "features": [a["features"][1],
        {"type": "Feature", "properties": {"id": "3"}, "geometry": {"type": "Point", "coordinates": [2, 2]}}]}
    (tmp_path / "a.geojson").write_text(json.dumps(a))
    (tmp_path / "b.geojson").write_text(json.dumps(b))
    assert tiling.merge_features([tmp_path / "a.geojson", tmp_path / "b.geojson"], tmp_path / "m.geojson") == 3


class SizeLimitedToolkit:
    """Refuses export_grid over the limits like the toolkit; answers tiles from a real grid."""

    name = "fake"

    def __init__(self, tmp_path, max_cells):
        self.tmp = tmp_path
        self.names, self.array, self.lay = read_array(HAZARDS)
        self.max_cells = max_cells
        self.calls = []

    async def call(self, tool, args, *, session):
        from twin_api.pangeai.toolkit import ToolResult

        self.calls.append(args)
        h, w, b = self.array.shape
        px, py = self.lay["pixel_deg"], self.lay["pixel_deg_y"]
        if "bbox" in args["area"]:
            west, south, east, north = args["area"]["bbox"]
            c0 = max(0, int(np.floor((west - self.lay["west"]) / px)))
            c1 = min(w, int(np.ceil((east - self.lay["west"]) / px)))
            r0 = max(0, int(np.floor((self.lay["north"] - north) / py)))
            r1 = min(h, int(np.ceil((self.lay["north"] - south) / py)))
        else:
            r0, r1, c0, c1 = 0, h, 0, w
        cells = (r1 - r0) * (c1 - c0)
        if cells > self.max_cells:
            msg = (f"{c1 - c0} x {r1 - r0} cells with {b} bands is over 1,000,000 cells or 16,000,000 "
                   "across bands use a larger cell_m, a smaller area or fewer layers")
            return ToolResult(tool=tool, args=args, status="refused", call_id=None, data_version=None,
                              summary=None, payload=None, retry_after_s=None, message=msg)
        path = self.tmp / f"tile{len(self.calls)}.tif"
        write_geotiff(path, self.array[r0:r1, c0:c1], self.names, self.lay["west"] + c0 * px,
                      self.lay["north"] - r0 * py, px, py)
        return ToolResult(tool=tool, args=args, status="finished", call_id=f"c{len(self.calls):014d}",
                          data_version="v", summary="ok",
                          payload={"width": c1 - c0, "height": r1 - r0, "cell_m": 100,
                                   "bands": [{"layer": n} for n in self.names]},
                          retry_after_s=None, message=None, files=[path])

    async def aclose(self):
        pass


def test_refused_grid_is_fetched_in_tiles_and_merged(tmp_path):
    import asyncio

    from twin_api.workflow import recipe
    from twin_api.workflow.assets import validate_grid
    from twin_api.workflow.run import fetch_sized

    toolkit = SizeLimitedToolkit(tmp_path, max_cells=20_000)
    step = recipe.import_steps("e39384d8b7900f24", BBOXES["valencia"])[1]
    assert step.key == "grid.hazards"
    saved = []
    merged = asyncio.run(fetch_sized(toolkit, step, BBOXES["valencia"], session="t", boundary=None,
                                     workdir=tmp_path / "out", save=saved.append))
    assert merged.finished and len(merged.part_call_ids) > 2
    assert merged.receipt_ids == merged.part_call_ids
    assert validate_grid(merged.files[0], merged.payload)
    _, out, _ = read_array(merged.files[0])
    k = toolkit.names.index("population")
    assert np.nansum(out[:, :, k]) == pytest.approx(np.nansum(toolkit.array[:, :, k]), rel=1e-4)
