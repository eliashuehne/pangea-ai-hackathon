"""The project list as the gallery reads it: summary fields and the 3D preview upload.

The database test needs a disposable PostGIS database (TEST_DATABASE_URL) and removes
the rows it creates.
"""

import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from twin_api.main import ProjectList

EXAMPLES = Path(__file__).resolve().parents[2] / "contracts/examples"
PREFIX = "gallerytest-"
WEBP = b"RIFF\x24\x00\x00\x00WEBPVP8 " + bytes(32)


def test_contract_example_matches_the_model():
    listed = ProjectList.model_validate_json((EXAMPLES / "project-list.json").read_text(encoding="utf-8"))
    assert listed.projects[0].thumbnail and listed.projects[1].job.state == "failed"


def test_fixture_source_lists_projects_without_summary(monkeypatch):
    monkeypatch.setenv("TWIN_DATA_SOURCE", "fixture")
    from twin_api.main import app

    with TestClient(app) as client:
        project = client.get("/api/v1/projects").json()["projects"][0]
        assert project["thumbnail"] is None and project["job"] is None
        assert client.put(f"/api/v1/projects/{project['id']}/thumbnail", content=WEBP,
                          headers={"content-type": "image/webp"}).status_code == 409


@pytest.fixture
def database(monkeypatch, tmp_path):
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("set TEST_DATABASE_URL to a disposable PostGIS database")
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("TWIN_ASSET_ROOT", str(tmp_path / "assets"))
    monkeypatch.delenv("TWIN_DATA_SOURCE", raising=False)
    subprocess.run([sys.executable, "-m", "twin_api.init_db"], check=True, timeout=180)
    from twin_api.jobs import _engine

    engine = _engine()
    yield engine
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM projects WHERE id LIKE :p"), {"p": PREFIX + "%"})


def test_list_has_summary_progress_and_thumbnail(database):
    engine = database
    ready, busy = PREFIX + uuid.uuid4().hex[:8], PREFIX + uuid.uuid4().hex[:8]
    with engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO projects (id, name, status, place, \"check\") VALUES "
            "(:r, 'Ready city', 'ready', '{\"country\": \"Spain\"}', "
            "'{\"call_id\": \"9924905561477caa\", \"residents\": 860025.3, \"hazards_passing\": 4, \"hazards_minimum\": 2}'), "
            "(:b, 'Busy city', 'importing', NULL, NULL)"
        ), {"r": ready, "b": busy})
        connection.execute(text("INSERT INTO revisions (project_id, revision) VALUES (:r, 1)"), {"r": ready})
        connection.execute(text("UPDATE projects SET current_revision = 1 WHERE id = :r"), {"r": ready})
        for age, step, done in (("5 minutes", "old", 1), ("0 minutes", "export_features roads", 3)):
            connection.execute(text(
                "INSERT INTO project_jobs (id, project_id, kind, state, step, steps_done, steps_total, created_at) "
                "VALUES (:id, :p, 'import', 'running', :step, :done, 9, now() - CAST(:age AS interval))"
            ), {"id": uuid.uuid4().hex, "p": busy, "step": step, "done": done, "age": age})
    from twin_api.main import app

    with TestClient(app) as client:
        def listed():
            return {p["id"]: p for p in client.get("/api/v1/projects").json()["projects"]}

        first = listed()
        assert first[ready]["country"] == "Spain" and first[ready]["hazards_passing"] == 4
        assert first[ready]["check_call_id"] == "9924905561477caa" and first[ready]["thumbnail"] is None
        assert first[busy]["job"]["step"] == "export_features roads" and first[busy]["job"]["steps_done"] == 3

        put = lambda pid, body, kind="image/webp": client.put(
            f"/api/v1/projects/{pid}/thumbnail", content=body, headers={"content-type": kind})
        assert put(ready, b"not an image").status_code == 415
        assert put(ready, WEBP, "text/plain").status_code == 415
        assert put(ready, WEBP[:12] + bytes(1_600_000)).status_code == 413
        assert put(busy, WEBP).status_code == 409  # no revision yet
        assert put(PREFIX + "missing", WEBP).status_code == 404
        assert put(ready, WEBP).status_code == 204
        assert put(ready, WEBP).status_code == 204  # replaces, no conflict

        revision = listed()[ready]["revision"]
        path = f"/api/v1/projects/{ready}/thumbnail?view=city-center"
        headers = {"content-type": "image/webp"}
        assert client.put(f"{path}&revision={revision + 1}", content=WEBP, headers=headers).status_code == 409
        assert client.put(f"{path}&revision={revision}", content=WEBP, headers=headers).status_code == 204
        assert client.put(f"{path}&build=not a build!", content=WEBP, headers=headers).status_code == 422
        assert client.put(f"{path}&build=abc", content=WEBP, headers=headers).status_code == 204
        assert listed()[ready]["thumbnail_build"] == "abc"

        href = listed()[ready]["thumbnail"]
        assert href and href.endswith("&view=city-center")
        assert href and href.startswith(f"/api/v1/projects/{ready}/assets/thumbnail?v=")
        image = client.get(href)
        assert image.status_code == 200 and image.content == WEBP
        assert image.headers["content-type"] == "image/webp"
        assert "immutable" in image.headers["cache-control"]
        inventory = client.get(f"/api/v1/projects/{ready}/inventory")
        if inventory.status_code == 200:
            assert "thumbnail" not in inventory.text
