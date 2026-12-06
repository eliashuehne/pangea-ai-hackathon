import itertools
import os
from pathlib import Path

import numpy as np
import pytest

from twin_api.db import create_database_engine
from twin_api.grid import write_geotiff
from twin_api.save_city.evaluate import evaluate_step
from twin_api.save_city.spatial import ReceivingCells
from twin_api.save_city.snapshot import RevisionSource
from twin_api.sources import AssetInfo, LayerInfo


def test_receiving_cell_search_preserves_nearest_order_on_non_square_grid():
    eligible = {2, 5, 7, 9, 11, 13, 14, 18}
    tree = ReceivingCells(eligible, 5, 2, 3)
    room = dict.fromkeys(eligible, 1)
    room[7] = 0
    for origin in range(20):
        y, x = divmod(origin, 5)
        candidates = [
            (((c - x) * 2) ** 2 + ((r - y) * 3) ** 2, i)
            for r, c in itertools.product(range(4), range(5)) if (i := r * 5 + c) in eligible
        ]
        assert list(tree.ordered(origin)) == sorted(candidates)
        assert list(tree.ordered(origin, room)) == sorted(row for row in candidates if room[row[1]])


class FloodLineFixture:
    def __init__(self, path: Path):
        self.path = path

    def asset_path(self, project, key):
        assert project == "any-city"
        if key != "grid.flood":
            return None
        return AssetInfo(
            key=key, kind="grid", title="River model", media_type="image/tiff", bytes=1,
            sha256="x", meta={}, receipt_ids=["flood-source"],
        ), self.path

    def list_layers(self, project):
        assert project == "any-city"
        return [LayerInfo(key="osm.power_lines", title="Power lines", available=True, receipt_ids=["line-source"])]

    def get_layer(self, project, key):
        assert project == "any-city"
        assert key == "osm.power_lines"
        return {"type": "FeatureCollection", "features": [{
            "type": "Feature",
            "geometry": {"type": "LineString", "coordinates": [[10.0005, 20.0025], [10.0025, 20.0025]]},
            "properties": {},
        }]}


@pytest.mark.parametrize("midpoint,expected_status", [(1, "limited"), (float("nan"), "skipped"), (0, "skipped")])
def test_transmission_never_claims_reliability_from_line_geometry(tmp_path, midpoint, expected_status):
    path = tmp_path / "flood.tif"
    values = np.zeros((3, 3, 1), dtype=np.float32)
    values[0, 1, 0] = midpoint
    write_geotiff(path, values, ["flood_river:in_zone"], 10, 20.003, 0.001)
    result = evaluate_step(FloodLineFixture(path), "any-city", 1, "transmission", prior={})
    assert result["status"] == expected_status
    assert result["receipt_ids"] == ["flood-source", "line-source"]
    if expected_status == "limited":
        assert "capacity checks are unavailable" in result["reason"]
        assert result["scene"]["features"]["features"][0]["properties"]["action"] == "harden_line"
        assert result["outputs"]["exposed_length_m"] > 0
    else:
        assert "scene" not in result


def test_pinned_reader_rejects_unknown_revision():
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("set TEST_DATABASE_URL to a seeded, disposable PostGIS database")
    source = RevisionSource(create_database_engine(url), "valencia", 1)
    try:
        assert source.get_city("valencia", "meta") is not None
        missing = RevisionSource(source.engine, "valencia", 1_000_000)
        assert missing.get_city("valencia", "meta") is None
        assert missing.list_layers("valencia") is None
        assert missing.asset_path("valencia", "grid.hazards") is None
    finally:
        source.close()
