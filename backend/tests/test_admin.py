"""Admin routes: Funnel refusal, storage overview, project deletion with its files, clean-up.

The database tests need a disposable PostGIS database (TEST_DATABASE_URL) and remove
the rows they create.
"""

import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from twin_api.admin import api as admin_api
from twin_api.storage import LocalStorage

EXAMPLES = Path(__file__).resolve().parents[2] / "contracts/examples"
PREFIX = "admintest-"
FUNNEL = {"Tailscale-Funnel-Request": "?1"}


@pytest.mark.parametrize("name,model", [
    ("admin-overview.json", "AdminOverview"),
    ("server-status.json", "ServerStatus"),
    ("admin-delete.json", "DeleteResult"),
    ("admin-cleanup.json", "CleanupResult"),
    ("admin-llm.json", "SaveCityLlmSettings"),
])
def test_contract_examples_match_the_models(name, model):
    getattr(admin_api, model).model_validate_json((EXAMPLES / name).read_text(encoding="utf-8"))


def test_funnel_traffic_is_refused_before_anything_runs(monkeypatch):
    monkeypatch.setenv("TWIN_DATA_SOURCE", "fixture")
    from twin_api.main import app

    with TestClient(app) as client:
        for method, path in [("GET", "/api/v1/admin/overview"), ("DELETE", "/api/v1/admin/projects/valencia"),
                             ("POST", "/api/v1/admin/storage/cleanup"), ("DELETE", "/api/v1/projects/valencia"),
                             ("GET", "/api/v1/admin/llm"), ("PUT", "/api/v1/admin/llm")]:
            response = client.request(method, path, headers=FUNNEL)
            assert response.status_code == 403, (method, path)
        # Without the Funnel marker the request reaches the route, which needs PostGIS.
        assert client.get("/api/v1/admin/overview").status_code == 409
        assert client.get("/api/v1/admin/status").status_code == 409
        assert client.get("/api/v1/admin/llm").status_code == 409
        assert client.put("/api/v1/admin/llm", json={"provider": "nous", "model": "stealth/tinsel-alpha"}).status_code == 409
        assert client.get("/api/v1/admin/status", headers=FUNNEL).status_code == 403
        assert client.get("/api/v1/projects", headers=FUNNEL).status_code == 200


@pytest.fixture
def database(monkeypatch, tmp_path):
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("set TEST_DATABASE_URL to a disposable PostGIS database")
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("TWIN_ASSET_ROOT", str(tmp_path / "store"))
    monkeypatch.delenv("TWIN_DATA_SOURCE", raising=False)
    subprocess.run([sys.executable, "-m", "twin_api.init_db"], check=True, timeout=120)
    from twin_api.jobs import _engine

    engine = _engine()
    yield engine, LocalStorage(tmp_path / "store")
    with engine.begin() as connection:  # cascades through the insert-only history tables
        connection.execute(text("DELETE FROM projects WHERE id LIKE :p"), {"p": PREFIX + "%"})


def _file(tmp_path: Path, storage: LocalStorage, body: bytes):
    path = tmp_path / uuid.uuid4().hex
    path.write_bytes(body)
    return storage.put(path)


def _project(engine, tmp_path, storage, shared, *, status="ready"):
    from twin_api.workflow.store import publish_revision

    project_id = PREFIX + uuid.uuid4().hex[:8]
    with engine.begin() as connection:
        connection.execute(text("INSERT INTO projects (id, name, status) VALUES (:id, 'Admin test', :s)"),
                           {"id": project_id, "s": status})
    layer = tmp_path / f"{project_id}.geojson"
    layer.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"id": "b1", "height_m": 10},
         "geometry": {"type": "Point", "coordinates": [-0.37, 39.47]}}]}))
    own = _file(tmp_path, storage, f"grid of {project_id}".encode())
    tile_a = _file(tmp_path, storage, f"tileset.json of {project_id}".encode())
    tile_b = _file(tmp_path, storage, f"r.pnts of {project_id}".encode())
    assets = [
        {"key": "grid.own", "kind": "grid", "title": "Own", "storage_key": own.key, "media_type": "image/tiff",
         "bytes": own.bytes, "sha256": own.sha256, "receipt_ids": [], "meta": {}},
        {"key": "grid.shared", "kind": "grid", "title": "Shared", "storage_key": shared.key,
         "media_type": "image/tiff", "bytes": shared.bytes, "sha256": shared.sha256, "receipt_ids": [], "meta": {}},
        {"key": "tiles.lidar", "kind": "tileset", "title": "Tiles", "storage_key": tile_a.key,
         "media_type": "application/json", "bytes": tile_a.bytes + tile_b.bytes, "sha256": tile_a.sha256,
         "receipt_ids": [], "meta": {"files": {"tileset.json": {"sha256": tile_a.sha256, "bytes": tile_a.bytes},
                                               "r.pnts": {"sha256": tile_b.sha256, "bytes": tile_b.bytes}}}},
    ]
    publish_revision(engine, project_id, None, data_version="test", receipt_ids=[],
                     feature_layers=[("osm.buildings", "Buildings", [], layer)], numbers=[],
                     assets=assets, city_parts={"meta": b'{"a": 1}'})
    if status != "ready":
        with engine.begin() as connection:
            connection.execute(text("UPDATE projects SET status = :s WHERE id = :id"), {"id": project_id, "s": status})
    return project_id, [own, tile_a, tile_b]


def test_overview_delete_and_cleanup(database, tmp_path):
    engine, storage = database
    from twin_api.main import app

    shared = _file(tmp_path, storage, b"a grid two projects use")
    first, first_files = _project(engine, tmp_path, storage, shared)
    second, _ = _project(engine, tmp_path, storage, shared)
    orphan = _file(tmp_path, storage, b"no row names this file")

    with TestClient(app) as client:
        headers = {"Tailscale-User-Login": "elias@example.org"}
        status = client.get("/api/v1/admin/status", headers=headers)
        assert status.status_code == 200
        llm = client.get("/api/v1/admin/llm", headers=headers)
        assert llm.status_code == 200
        updated_llm = client.put(
            "/api/v1/admin/llm",
            json={"provider": "nous", "model": "stealth/tinsel-alpha"},
            headers=headers,
        )
        assert updated_llm.status_code == 200
        assert updated_llm.json()["provider"] == "nous"
        assert updated_llm.json()["model"] == "stealth/tinsel-alpha"
        assert client.get("/api/v1/admin/llm", headers=headers).json()["provider"] == "nous"
        overview = client.get("/api/v1/admin/overview", headers=headers)
        assert overview.status_code == 200
        body = overview.json()
        assert body["login"] == "elias@example.org"
        assert status.json()["disk"]["total"] == body["store"]["disk"]["total"]
        assert status.json()["queue"]["available"] == body["queue"]["available"]
        mine = next(p for p in body["projects"] if p["id"] == first)
        assert mine["revisions"] == 1 and mine["current_revision"] == 1
        assert mine["files"] == 4
        assert mine["file_bytes"] == sum(f.bytes for f in first_files) + shared.bytes
        assert mine["shared_file_bytes"] == shared.bytes
        groups = {t["table"]: t["group"] for t in mine["tables"]}
        assert groups["features"] == "map" and groups["revision_city_parts"] == "city"
        assert "commits" in groups  # publish_revision records the import in the history
        assert mine["total_bytes"] == mine["row_bytes"] + mine["file_bytes"]
        assert body["store"]["files"] >= 8 and body["store"]["unused_files"] >= 1
        assert body["database"]["bytes"] > 0

        # Busy projects stay.
        busy, _ = _project(engine, tmp_path, storage, shared, status="importing")
        assert client.delete(f"/api/v1/admin/projects/{busy}").status_code == 409
        # Another project importing: rows go, files stay for a later clean-up.
        deleted = client.delete(f"/api/v1/admin/projects/{first}").json()
        assert deleted == {"project_id": first, "removed_files": 0, "freed_bytes": 0, "kept_files": 3}
        assert client.post("/api/v1/admin/storage/cleanup").status_code == 409
        with engine.begin() as connection:
            connection.execute(text("UPDATE projects SET status = 'ready' WHERE id = :id"), {"id": busy})

        deleted = client.delete(f"/api/v1/admin/projects/{second}").json()
        assert deleted["removed_files"] == 3 and deleted["kept_files"] == 0
        assert storage.path(shared.key).is_file()  # the busy project still uses it
        assert client.delete(f"/api/v1/admin/projects/{second}").status_code == 404
        assert client.get(f"/api/v1/projects/{second}").status_code == 404

        # Clean-up removes old unused files only.
        old = time.time() - 7 * 3600
        for stored in [orphan, *first_files]:
            os.utime(storage.path(stored.key), (old, old))
        recent = _file(tmp_path, storage, b"stored a minute ago")
        cleaned = client.post("/api/v1/admin/storage/cleanup").json()
        assert cleaned["removed_files"] == 4 and cleaned["kept_files"] >= 1
        assert not storage.path(orphan.key).exists()
        assert storage.path(recent.key).is_file() and storage.path(shared.key).is_file()

    with engine.connect() as connection:
        for table in ("revisions", "features", "commits", "blobs", "revision_assets"):
            count = connection.scalar(text(f"SELECT count(*) FROM {table} WHERE project_id IN (:a, :b)"),
                                      {"a": first, "b": second})
            assert count == 0, table
