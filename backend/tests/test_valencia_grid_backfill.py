"""The checked-in Valencia hazard grids remain available in seeded PostGIS."""

import json
import os
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from twin_api.data_migrations import run_pending
from twin_api.db import create_database_engine, projects, revision_city_parts
from twin_api.main import app
from twin_api.paths import REPO_ROOT


def test_valencia_grid_backfill_preserves_imported_grids(monkeypatch):
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("set TEST_DATABASE_URL to a disposable PostGIS database")
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("TWIN_DATA_SOURCE", "postgis")
    subprocess.run([sys.executable, "-m", "twin_api.init_db"], cwd=REPO_ROOT / "backend", check=True, timeout=180)

    path = "/api/v1/projects/valencia/city/"
    fixture = json.loads((REPO_ROOT / "data/city/valencia/grids.json").read_bytes())
    expected = {row["key"]: row for row in fixture["grids"]}
    with TestClient(app) as client:
        response = client.get(path + "grids")
        assert response.status_code == 200
        first = response.json()
    assert expected.keys() <= {row["key"] for row in first["grids"]}

    # Simulate an older revision with its own flood grid but missing wildfire and elevation.
    retained = [row for row in first["grids"] if row["key"] not in {"wildfire", "elevation"}]
    engine = create_database_engine(url)
    try:
        with engine.begin() as connection:
            revision = connection.scalar(select(projects.c.current_revision).where(projects.c.id == "valencia"))
            connection.execute(update(revision_city_parts).where(
                revision_city_parts.c.project_id == "valencia",
                revision_city_parts.c.revision == revision,
                revision_city_parts.c.part == "grids",
            ).values(body=json.dumps({**first, "grids": retained}).encode()))
            connection.exec_driver_sql("DELETE FROM data_migrations WHERE id = 'd0010_backfill_valencia_city_grids'")
        assert run_pending(engine) == ["d0010_backfill_valencia_city_grids"]
        assert run_pending(engine) == []
    finally:
        engine.dispose()

    with TestClient(app) as client:
        grids = {row["key"]: row for row in client.get(path + "grids").json()["grids"]}
        metadata = client.get(path + "meta").json()["parts"]["grids"]
    assert all(grids[row["key"]] == row for row in retained)
    assert grids["wildfire"] == expected["wildfire"]
    assert grids["elevation"] == expected["elevation"]
    assert metadata["count"] == len(grids)
    assert set().union(*(set(row["receipt_ids"]) for row in grids.values())) <= set(metadata["receipt_ids"])


@pytest.mark.parametrize("boundary_changes", [False, True])
def test_reimport_keeps_compatible_grids_it_did_not_rebuild(monkeypatch, boundary_changes):
    from uuid import uuid4

    from sqlalchemy import delete, insert

    from twin_api.workflow import store

    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("set TEST_DATABASE_URL to a disposable PostGIS database")
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("TWIN_DATA_SOURCE", "postgis")
    engine = create_database_engine(url)
    project_id = f"grid-carry-{uuid4().hex[:8]}"
    folder = REPO_ROOT / "data/city/valencia"
    meta = json.loads((folder / "meta.json").read_bytes())
    grids = json.loads((folder / "grids.json").read_bytes())
    meta["project"] = project_id
    original = {row["key"]: row for row in grids["grids"]}
    imported = dict(original["flood_river"], note="This depth grid was supplied by the newer import.")
    try:
        with engine.begin() as connection:
            connection.execute(insert(projects).values(id=project_id, name="Grid carryover test"))
        for index, rows in enumerate(([original["wildfire"], original["flood_river"]], [imported])):
            if index == 1 and boundary_changes:
                meta["boundary_ref"] = "new-boundary"
            with engine.begin() as connection:
                job = store.create_job(connection, project_id, "import")
            meta["parts"]["grids"] = {
                "count": len(rows),
                "receipt_ids": sorted({call_id for row in rows for call_id in row["receipt_ids"]}),
            }
            store.publish_revision(
                engine, project_id, job, data_version=None, receipt_ids=[],
                feature_layers=[], numbers=[], city_parts={
                    "meta": json.dumps(meta).encode(),
                    "grids": json.dumps({**grids, "grids": rows}).encode(),
                },
            )

        with TestClient(app) as client:
            base = f"/api/v1/projects/{project_id}/city"
            current = {row["key"]: row for row in client.get(base + "/grids").json()["grids"]}
            deployed_metadata = client.get(base + "/meta").json()["parts"]["grids"]
        expected = {"flood_river": imported}
        if not boundary_changes:
            expected["wildfire"] = original["wildfire"]
        assert current == expected
        assert deployed_metadata["count"] == len(expected)
        assert deployed_metadata["receipt_ids"] == sorted(
            {call_id for row in expected.values() for call_id in row["receipt_ids"]},
        )
    finally:
        with engine.begin() as connection:
            connection.execute(delete(projects).where(projects.c.id == project_id))
        engine.dispose()
