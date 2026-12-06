import base64
import json

import pytest
from fastapi.testclient import TestClient

from twin_api.city.models import CITY_PARTS, MODELS
from twin_api.paths import REPO_ROOT


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("TWIN_DATA_SOURCE", "fixture")
    monkeypatch.delenv("TWIN_FIXTURE_ROOT", raising=False)
    from twin_api.main import app

    with TestClient(app) as test_client:
        yield test_client


@pytest.mark.parametrize("part", CITY_PARTS)
def test_contract_examples_match_the_models(part):
    example = json.loads((REPO_ROOT / f"contracts/examples/city-{part}.json").read_text())
    MODELS[part].model_validate(example)


@pytest.mark.parametrize("part", CITY_PARTS)
def test_city_parts_are_served_and_valid(client, part):
    response = client.get(f"/api/v1/projects/valencia/city/{part}")
    assert response.status_code == 200
    MODELS[part].model_validate(response.json())


def test_city_receipts_are_in_the_call_log(client):
    logged = {
        json.loads(line).get("call_id")
        for line in (REPO_ROOT / "data/calllog.jsonl").read_text().splitlines()
        if line.strip()
    }
    meta = client.get("/api/v1/projects/valencia/city/meta").json()
    for part in meta["parts"].values():
        assert part["receipt_ids"]
        assert set(part["receipt_ids"]) <= logged


def test_grids_decode_to_their_shape(client):
    for grid in client.get("/api/v1/projects/valencia/city/grids").json()["grids"]:
        assert len(base64.b64decode(grid["data"])) == grid["width"] * grid["height"]


def test_city_rejects_unknown_parts_and_projects(client):
    assert client.get("/api/v1/projects/valencia/city/secrets").status_code == 404
    assert client.get("/api/v1/projects/nowhere/city/meta").status_code == 404


def test_city_responses_are_compressed(client):
    response = client.get(
        "/api/v1/projects/valencia/city/buildings", headers={"Accept-Encoding": "gzip"}
    )
    assert response.headers.get("content-encoding") == "gzip"


def test_ortho_photos_are_served(client):
    ortho = client.get("/api/v1/projects/valencia/city/ortho").json()
    for image in ortho["images"]:
        response = client.get(f"/api/v1/projects/valencia/city/ortho/{image['file']}")
        assert response.status_code == 200
        assert response.headers["content-type"] == "image/jpeg"
        assert response.content[:2] == b"\xff\xd8"


def test_ortho_rejects_paths_outside_the_folder(client):
    for name in ["..%2Fmeta.json", "meta.json", "x.png"]:
        assert client.get(f"/api/v1/projects/valencia/city/ortho/{name}").status_code == 404


# --- build_parts and inputs_from_import ------------------------------------

from types import SimpleNamespace  # noqa: E402

from twin_api.city import build as city_build  # noqa: E402

BBOX = [-0.40, 39.45, -0.38, 39.47]


def _square(lon, lat, d=0.0002, **props):
    ring = [[lon, lat], [lon + d, lat], [lon + d, lat + d], [lon, lat + d], [lon, lat]]
    return {"type": "Feature", "properties": props,
            "geometry": {"type": "Polygon", "coordinates": [ring]}}


def _write(path, features):
    path.write_text(json.dumps({"type": "FeatureCollection", "features": features}))
    return path


def _buildings(tmp_path):
    return city_build.Source(_write(tmp_path / "b.geojson", [
        _square(-0.39, 39.46, height_m=12),
        _square(-0.389, 39.461, num_floors=4),
        _square(-0.388, 39.462),
    ]), ["bbbb000000000001"])


def _validate(parts):
    for name, part in parts.items():
        MODELS[name].model_validate(part)


def test_build_parts_with_only_buildings(tmp_path):
    inputs = city_build.CityInputs("testcity", "ref1", BBOX, _buildings(tmp_path))
    parts = city_build.build_parts(inputs)
    _validate(parts)
    meta = parts["meta"]["parts"]
    assert meta["buildings"] == {"count": 3, "receipt_ids": ["bbbb000000000001"]}
    assert meta["roads"] == {"count": 0, "receipt_ids": []}
    assert meta["trees"] == {"count": 0, "receipt_ids": []}
    assert meta["grids"] == {"count": 0, "receipt_ids": []}
    assert parts["buildings"]["height_sources"] == {
        "height_m": 1, "num_floors": 1, "building_height_100m": 0, "default": 1}
    heights = [row[0] for row in parts["buildings"]["buildings"]]
    assert heights == [12.0, 12.8, city_build.FLOOR_HEIGHT_M]


def test_trees_come_from_osm_points(tmp_path):
    trees = city_build.Source(_write(tmp_path / "trees.geojson", [
        {"type": "Feature", "properties": {"natural": "tree"},
         "geometry": {"type": "Point", "coordinates": [-0.395, 39.455]}},
        {"type": "Feature", "properties": {"natural": "tree", "height": "9 m"},
         "geometry": {"type": "Point", "coordinates": [-0.394, 39.456]}},
        # inside a building footprint: dropped
        {"type": "Feature", "properties": {"natural": "tree"},
         "geometry": {"type": "Point", "coordinates": [-0.3899, 39.4601]}},
        # outside the bbox: dropped
        {"type": "Feature", "properties": {"natural": "tree"},
         "geometry": {"type": "Point", "coordinates": [-0.5, 39.455]}},
    ]), ["src_00000000000000aa"])
    roads = city_build.Source(_write(tmp_path / "roads.geojson", [
        {"type": "Feature", "properties": {"class": "primary"},
         "geometry": {"type": "LineString", "coordinates": [[-0.399, 39.451], [-0.381, 39.451]]}},
    ]), ["rrrr000000000001"])
    inputs = city_build.CityInputs("testcity", "ref1", BBOX, _buildings(tmp_path),
                                   roads=roads, trees=trees)
    parts = city_build.build_parts(inputs)
    _validate(parts)
    tree_part = parts["trees"]
    assert tree_part["per_source"] == {"osm": 2}
    assert [row[2] for row in tree_part["trees"]] == [city_build.DEFAULT_TREE_HEIGHT_M, 9.0]
    assert tree_part["receipt_ids"] == ["src_00000000000000aa"]
    assert parts["meta"]["parts"]["trees"] == {"count": 2, "receipt_ids": ["src_00000000000000aa"]}
    assert parts["meta"]["parts"]["roads"]["count"] == 1

    # Without the OSM points the street trees along the primary road are synthesised.
    inputs.trees = None
    synthetic = city_build.build_parts(inputs)["trees"]
    assert synthetic["per_source"]["street"] > 0
    assert synthetic["receipt_ids"] == ["rrrr000000000001"]


def test_inputs_from_import(tmp_path):
    def result(call_id, *names):
        return SimpleNamespace(call_id=call_id, files=[tmp_path / n for n in names])

    results = {
        "features.buildings": result("c1", "b.zip", "b.geojson"),
        "features.roads": result("c2", "r.json"),
        "grid.flood": result("c3", "f.json", "f.tif"),
        "grid.cover": result("c4", "cover.tif"),
        "grid.wildfire.10": result("w10", "w10.tif"),
        "grid.wildfire.2": result("w2", "w2.tif"),
        "grid.wildfire.1": result("w1", "w1.tif"),
        "features.waterways": result("c5", "only.tif"),
    }
    numbers = [
        {"id": "x.today.population.residents", "value": 5, "call_id": "k1"},
        {"id": "x.limits.flood_coast.level_m", "value": 1.5, "call_id": "k2"},
    ]
    trees = city_build.Source(tmp_path / "t.geojson", ["src_1"])
    inputs = city_build.inputs_from_import("x", "ref", BBOX, results, numbers, {"osm.trees": trees})
    assert inputs.buildings.path.name == "b.geojson" and inputs.buildings.receipt_ids == ["c1"]
    assert inputs.roads.path.name == "r.json"
    assert inputs.waterways is None
    assert inputs.flood_grid.path.name == "f.tif"
    assert inputs.height_grid is None
    assert inputs.tree_grid.receipt_ids == ["c4"]
    assert [s.receipt_ids[0] for s in inputs.cover_grids] == ["w1", "w2", "w10"]
    assert inputs.trees is trees
    assert inputs.coast_level == city_build.CoastLevel(1.5, "x.limits.flood_coast.level_m", "k2")

    bare = city_build.inputs_from_import("x", "ref", BBOX, {"features.buildings": results["features.buildings"]},
                                         None, None)
    assert bare.coast_level is None and bare.trees is None and bare.cover_grids == []

    with pytest.raises(ValueError):
        city_build.inputs_from_import("x", "ref", BBOX, {"features.roads": results["features.roads"]}, [], {})
