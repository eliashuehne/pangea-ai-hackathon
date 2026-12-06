import json
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from twin_api.grid import COMPARED, write_geotiff
from twin_api.main import app
from twin_api.plan.build import GREEN
from twin_api.sources import AssetInfo, LayerInfo
from twin_api.utopia.api import Utopia, _cache
from twin_api.utopia.build import build_utopia

REPO_ROOT = Path(__file__).resolve().parents[2]
W, H, PX, WEST, NORTH = 14, 14, 0.001, 10.0, 20.014


def _square(west, south, east, north):
    return {"type": "Polygon", "coordinates": [[[west, south], [east, south], [east, north], [west, north], [west, south]]]}


def _point(lon, lat, **props):
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]}, "properties": props}


def _cell_centre(row, col):
    return WEST + (col + 0.5) * PX, NORTH - (row + 0.5) * PX


class CityFixture:
    """A small inland city: a river zone in column 3, a park in the north-west corner, an office block without residents in the south-east."""

    def __init__(self, tmp_path: Path):
        population = np.full((H, W), 50.0, dtype=np.float32)
        population[:, W // 2:] = 120.0
        built = np.full((H, W), 3000.0, dtype=np.float32)
        river = np.zeros((H, W), dtype=np.float32)
        river[2:12, 3] = 1.0
        population[9:11, 10:12] = 0.0
        built[9:11, 10:12] = 5000.0
        bands = {
            "population": population, "built_surface": built, "quake_pga": np.full((H, W), 0.05, dtype=np.float32),
            "flood_river:in_zone": river, "flood_coast": np.full((H, W), np.nan, dtype=np.float32),
            "liquefaction:in_zone": np.zeros((H, W), dtype=np.float32),
            "landslide:in_zone": np.zeros((H, W), dtype=np.float32),
            "wildfire:in_zone": np.zeros((H, W), dtype=np.float32),
        }
        assert set(COMPARED) <= set(bands)
        self.hazards = tmp_path / "hazards.tif"
        write_geotiff(self.hazards, np.stack(list(bands.values()), axis=-1), list(bands), WEST, NORTH, PX)
        cover = {"land_cover:" + name: np.zeros((H, W), dtype=np.float32) for name in (*GREEN, "water")}
        cover["land_cover:built-up"] = np.full((H, W), 0.8, dtype=np.float32)
        cover["land_cover:tree cover"] = np.full((H, W), 0.1, dtype=np.float32)
        self.cover = tmp_path / "cover.tif"
        write_geotiff(self.cover, np.stack(list(cover.values()), axis=-1), list(cover), WEST, NORTH, PX)
        school, hospital = _cell_centre(7, 7), _cell_centre(6, 6)
        self.layers = {
            "boundary": [{"type": "Feature", "properties": {},
                          "geometry": _square(WEST, NORTH - H * PX, WEST + W * PX, NORTH)}],
            "osm.parks": [{"type": "Feature", "properties": {"name": "Corner park"},
                           "geometry": _square(WEST, NORTH - 2 * PX, WEST + 2 * PX, NORTH)}],
            "osm.amenities": [_point(*school, category="school"), _point(*hospital, category="hospital")],
            "osm.transit_stops": [_point(*_cell_centre(r, c)) for r in (2, 7, 12) for c in (2, 7, 12)],
        }

    def asset_path(self, project, key):
        assert project == "inland-city"
        path = {"grid.hazards": self.hazards, "grid.cover": self.cover}.get(key)
        if path is None:
            return None
        return AssetInfo(key=key, kind="grid", title=key, media_type="image/tiff", bytes=1, sha256="x", meta={},
                         receipt_ids=[f"{key}-receipt"]), path

    def list_layers(self, project):
        return [LayerInfo(key=key, title=key, available=True, receipt_ids=[f"{key}-receipt"]) for key in self.layers]

    def get_layer(self, project, key):
        features = self.layers.get(key)
        return {"type": "FeatureCollection", "features": features} if features else None


def test_utopia_moves_residents_out_of_zones_and_adds_parks(tmp_path):
    result = build_utopia(CityFixture(tmp_path), "inland-city")
    Utopia.model_validate(result)

    live, safe = result["livability"], result["resilience"]
    assert {p["key"] for p in live["parts"]} == {"park_300m", "green_cover", "school_1200m", "hospital_1200m",
                                                 "transit_500m"}
    river = next(p for p in safe["parts"] if p["key"] == "outside_flood_river")
    assert river["today"] < 100 and river["utopia"] == 100
    # The coastal band has no value in this city: no zone and no score part, named in the limitations.
    assert not any("coast" in p["key"] for p in safe["parts"])
    assert any("coastal flood grid has no value" in text for text in result["limitations"])
    assert safe["utopia"] > safe["today"]
    assert live["utopia"] > live["today"]

    parks = next(p for p in live["parts"] if p["key"] == "park_300m")
    assert parks["utopia"] > parks["today"]
    out = result["outputs"]
    assert out["residents_today"] == out["residents_utopia"]
    assert out["residents_moved"] > 0 and out["freed_parks"] > 0 and out["pocket_parks"] >= 1

    ids = [scene["id"] for scene in result["scenes"]]
    assert ids[-2:] == ["utopia-today", "utopia-after"]
    assert result["flight"]["utopia-after"]["in"] == "wipe"
    assert result["scenes"][-2]["mode"] == "today" and result["scenes"][-1]["mode"] == "plan"
    for scene in result["scenes"]:
        assert scene["receipt_ids"] == result["receipt_ids"]
    for part in live["parts"] + safe["parts"]:
        assert "grid.hazards-receipt" in part["receipt_ids"]


def test_utopia_route_serves_the_contract(tmp_path, monkeypatch):
    fixture = CityFixture(tmp_path)
    _cache.clear()
    with TestClient(app) as client:
        monkeypatch.setattr(app.state, "source", fixture)
        response = client.get("/api/v1/projects/inland-city/utopia")
    assert response.status_code == 200
    body = response.json()
    assert body["flight"]["utopia-after"] == {"duration_s": 12.0, "in": "wipe", "in_s": 4.0, "reveal_s": 0.0}
    assert body["scenes"][-1]["features"]["features"], "the scene after the wipe carries every park"
    example = json.loads((REPO_ROOT / "contracts/examples/utopia.json").read_text())
    Utopia.model_validate(example)
    assert set(example) == set(body)


def test_utopia_without_population_band_is_refused(tmp_path):
    class NoGrid(CityFixture):
        def asset_path(self, project, key):
            return None

    _cache.clear()
    with TestClient(app) as client, pytest.MonkeyPatch.context() as patch:
        patch.setattr(app.state, "source", NoGrid(tmp_path))
        response = client.get("/api/v1/projects/inland-city/utopia")
    assert response.status_code == 409


def test_utopia_without_mapped_parks_counts_green_land_cover(tmp_path):
    fixture = CityFixture(tmp_path)
    del fixture.layers["osm.parks"]
    result = build_utopia(fixture, "inland-city")
    parks = next(p for p in result["livability"]["parts"] if p["key"] == "park_300m")
    assert parks["label"] == "Residents within 300 m of green land cover of at least 0.5 ha"
    assert "grid.cover-receipt" in parks["receipt_ids"]
    assert any("green land cover counts as a park" in text for text in result["limitations"])
    assert "green space within 300 m" in result["scenes"][0]["caption"]
