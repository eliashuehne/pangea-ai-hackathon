"""Grid exports as revision assets: validation, storage, the API and the contract."""

import asyncio
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from twin_api.pangeai.toolkit import ReplayToolkit
from twin_api.paths import REPO_ROOT
from twin_api.sources import FixtureSource, SourceUnavailable, UnconfiguredSource
from twin_api.storage import LocalStorage
from twin_api.workflow import assets, recipe

HAZARDS_CALL = "6b9539797ece4388"
VALENCIA_BBOX = [-0.4325512, 39.2784496, -0.2725205, 39.566609]


def _hazards_entry():
    for line in (REPO_ROOT / "data/calllog.jsonl").open(encoding="utf-8"):
        entry = json.loads(line)
        if entry.get("call_id") == HAZARDS_CALL and entry.get("files"):
            return entry
    raise AssertionError("hazards grid call not in the call log")


def test_validate_grid_reads_size_extent_and_bands():
    entry = _hazards_entry()
    path = REPO_ROOT / entry["files"][0]["path"]
    payload = entry["response"]["payload"]
    meta = assets.validate_grid(path, payload)
    assert (meta["width"], meta["height"], meta["cell_m"]) == (179, 322, 100)
    assert meta["crs"] == "EPSG:4326"
    extent = meta["extent"]
    assert extent["west"] < VALENCIA_BBOX[0] + 0.01 and extent["north"] > VALENCIA_BBOX[3] - 0.01
    assert extent["east"] - extent["west"] == pytest.approx(179 * 0.0008983152841195216)
    assert [b["layer"] for b in meta["bands"]][:2] == ["population", "built_surface"]
    assert len(meta["bands"]) == 31

    with pytest.raises(assets.InvalidGrid, match="size"):
        assets.validate_grid(path, {**payload, "width": 180})
    with pytest.raises(assets.InvalidGrid, match="bands"):
        assets.validate_grid(path, {**payload, "bands": payload["bands"][:3]})


def test_validate_grid_refuses_other_files(tmp_path):
    bad = tmp_path / "x.tif"
    bad.write_bytes(b"not a tiff")
    with pytest.raises(assets.InvalidGrid, match="TIFF header"):
        assets.validate_grid(bad, {"width": 1, "height": 1, "bands": []})
    truncated = tmp_path / "t.tif"
    entry = _hazards_entry()
    truncated.write_bytes((REPO_ROOT / entry["files"][0]["path"]).read_bytes()[:50000])
    with pytest.raises(assets.InvalidGrid):
        assets.validate_grid(truncated, entry["response"]["payload"])


def test_collect_stores_identical_bytes_once_and_skips_invalid_grids(tmp_path):
    replay = ReplayToolkit()
    steps = [s for s in recipe.import_steps("e39384d8b7900f24", VALENCIA_BBOX) if s.key == "grid.hazards"]
    result = asyncio.run(replay.call(steps[0].tool, steps[0].args, session="t"))
    broken = type(result)(**{**result.__dict__, "payload": {**result.payload, "height": 1}})
    twin = recipe.Step("grid.copy", "Copy", "export_grid", {})
    bad = recipe.Step("grid.bad", "Bad grid", "export_grid", {})
    storage = LocalStorage(tmp_path / "store")

    records, skipped = assets.collect(steps + [twin, bad],
                                      {"grid.hazards": result, "grid.copy": result, "grid.bad": broken},
                                      storage)
    assert [r["key"] for r in records] == ["grid.hazards", "grid.copy"]
    assert len(skipped) == 1 and skipped[0].startswith("Bad grid (grid file): size")
    record = records[0]
    assert record["receipt_ids"] == [HAZARDS_CALL]
    assert record["sha256"] == _hazards_entry()["files"][0]["sha256"]
    stored = list((tmp_path / "store").rglob("*"))
    assert [p for p in stored if p.is_file()] == [storage.path(record["storage_key"])]


def test_fixture_source_lists_no_assets_unless_listed():
    source = FixtureSource(REPO_ROOT)
    assert source.list_assets("valencia") == []
    assert source.list_assets("nowhere") is None
    assert source.asset_path("valencia", "grid.hazards") is None
    with pytest.raises(SourceUnavailable):
        UnconfiguredSource().list_assets("valencia")
    with pytest.raises(SourceUnavailable):
        UnconfiguredSource().asset_path("valencia", "grid.hazards")


def test_asset_list_example_matches_the_model():
    from twin_api.assets_api import AssetList

    path = REPO_ROOT / "contracts/examples/asset-list.json"
    AssetList.model_validate_json(path.read_text(encoding="utf-8"))


@pytest.fixture
def database(monkeypatch, tmp_path):
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("set TEST_DATABASE_URL to a disposable PostGIS database")
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("PANGEAI_TOOLKIT", "replay")
    monkeypatch.setenv("OPENDATA_MODE", "replay")
    monkeypatch.setenv("TWIN_ASSET_ROOT", str(tmp_path / "assets"))
    monkeypatch.delenv("TWIN_DATA_SOURCE", raising=False)
    subprocess.run([sys.executable, "-m", "twin_api.init_db"], check=True, timeout=180)
    return url


def test_import_publishes_grid_assets(database, tmp_path):
    from sqlalchemy import text

    from twin_api.jobs import _engine
    from twin_api.main import app
    from twin_api.workflow.run import import_city, locate

    project_id = None
    try:
        with TestClient(app) as client:
            created = client.post("/api/v1/projects", json={
                "name": "Valencia assets", "city": {"name": "Valencia", "country": "Spain", "admin_level": 8}})
            assert created.status_code == 201
            project_id, job_id = created.json()["id"], created.json()["latest_job"]["id"]
            assert client.get(f"/api/v1/projects/{project_id}/assets").json()["assets"] == []

            asyncio.run(locate(_engine(), project_id, job_id, ReplayToolkit()))
            job_id = client.post(f"/api/v1/projects/{project_id}/imports").json()["latest_job"]["id"]
            asyncio.run(import_city(_engine(), project_id, job_id, ReplayToolkit()))
            assert client.get(f"/api/v1/projects/{project_id}").json()["revision"] == 1

            listed = client.get(f"/api/v1/projects/{project_id}/assets").json()
            by_key = {a["key"]: a for a in listed["assets"]}
            hazards = by_key["grid.hazards"]
            assert hazards["receipt_ids"] == [HAZARDS_CALL]
            assert hazards["meta"]["width"] == 179 and len(hazards["meta"]["bands"]) == 31
            assert all(a["kind"] == "grid" and a["media_type"] == "image/tiff" for a in by_key.values())

            response = client.get(hazards["href"])
            assert response.status_code == 200
            assert response.headers["content-type"] == "image/tiff"
            assert response.headers["etag"] == f'"{hazards["sha256"]}"'
            assert "immutable" in response.headers["cache-control"]
            assert hashlib.sha256(response.content).hexdigest() == hazards["sha256"]
            assert len(response.content) == hazards["bytes"]

            plain = client.get(f"/api/v1/projects/{project_id}/assets/grid.hazards")
            assert "immutable" not in plain.headers["cache-control"]
            cached = client.get(f"/api/v1/projects/{project_id}/assets/grid.hazards",
                                headers={"If-None-Match": response.headers["etag"]})
            assert cached.status_code == 304
            assert client.get(f"/api/v1/projects/{project_id}/assets/grid.nothing").status_code == 404
            assert client.get("/api/v1/projects/nowhere/assets").status_code == 404
    finally:
        with _engine().begin() as connection:  # cascades to jobs, revisions, assets, receipts
            if project_id:
                connection.execute(text("DELETE FROM projects WHERE id = :id"), {"id": project_id})
            connection.execute(text("DELETE FROM procrastinate_jobs"))
    assert Path(tmp_path / "assets").is_dir()


def test_json_asset_meta_is_free_form():
    """Open-data assets (climate.openmeteo, kind json) carry their own meta, not a grid's."""
    from twin_api.sources import AssetInfo, GridMeta

    info = AssetInfo(key="climate.openmeteo", kind="json", title="Climate", media_type="application/json",
                     bytes=10, sha256="0" * 64, receipt_ids=["src_abc"],
                     meta={"last": "2026-12-05", "latitude": 39.47, "longitude": -0.3525})
    assert not isinstance(info.meta, GridMeta) and info.meta["latitude"] == 39.47
