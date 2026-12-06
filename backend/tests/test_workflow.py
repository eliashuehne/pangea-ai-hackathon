"""Project workflow: create, locate, import, read back through the API.

Runs the worker's job functions directly with the replay toolkit, so it needs a
disposable PostGIS database (TEST_DATABASE_URL) but no PangeAI login.
"""

import asyncio
import os
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from twin_api.pangeai.toolkit import ReplayToolkit, ToolResult
from twin_api.workflow import recipe
from twin_api.workflow.run import call_until_done

VALENCIA_BBOX = [-0.4325512, 39.2784496, -0.2725205, 39.566609]


def test_wildfire_tiles_stay_under_the_tile_size():
    tiles = recipe.wildfire_tiles(VALENCIA_BBOX)
    assert len(tiles) == 2
    assert all(recipe.bbox_km2(t) <= recipe.WILDFIRE_TILE_KM2 + 0.5 for t in tiles)
    assert tiles[0][1] == round(VALENCIA_BBOX[1], 5) and tiles[-1][3] == round(VALENCIA_BBOX[3], 5)


def test_import_steps_reuse_the_valencia_calls():
    replay = ReplayToolkit()
    steps = recipe.import_steps("e39384d8b7900f24", VALENCIA_BBOX)
    results = {s.key: asyncio.run(replay.call(s.tool, s.args, session="t")) for s in steps}
    assert results["grid.hazards"].call_id == "6b9539797ece4388"
    assert results["features.buildings"].call_id == "1c93ea29099c3ea4"
    assert results["features.buildings"].files[0].is_file()


def test_replay_matches_place_names_without_accents():
    result = asyncio.run(ReplayToolkit().call(
        "find_place", {"name": "valencia", "country": "Spain", "admin_level": 8}, session="t"))
    assert result.finished and result.payload["candidates"][0]["ref"] == "e39384d8b7900f24"


class Pending:
    """A toolkit that answers call_again twice, then the replayed result."""

    name = "pending"

    def __init__(self):
        self.calls = 0

    async def call(self, tool, args, *, session):
        self.calls += 1
        if self.calls < 3:
            return ToolResult(tool=tool, args=args, status="call_again", call_id=None, data_version=None,
                              summary="building", payload=None, retry_after_s=25, message=None)
        return await ReplayToolkit().call(tool, args, session=session)

    async def aclose(self):
        pass


def test_call_again_is_polled_with_the_servers_delay():
    waits = []

    async def sleep(seconds):
        waits.append(seconds)

    toolkit = Pending()
    result = asyncio.run(call_until_done(toolkit, "check_city", {"boundary_ref": "e39384d8b7900f24"},
                                         session="t", sleep=sleep))
    assert result.call_id == "9924905561477caa"
    assert waits == [25, 25]


@pytest.fixture
def database(monkeypatch):
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("set TEST_DATABASE_URL to a disposable PostGIS database")
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("PANGEAI_TOOLKIT", "replay")
    monkeypatch.delenv("TWIN_DATA_SOURCE", raising=False)
    subprocess.run([sys.executable, "-m", "twin_api.init_db"], check=True, timeout=60)
    return url


def test_create_locate_import_and_read(database):
    from twin_api.jobs import _engine
    from twin_api.main import app
    from twin_api.workflow.run import import_city, locate

    with TestClient(app) as client:
        created = client.post("/api/v1/projects", json={
            "name": "Valencia test", "city": {"name": "Valencia", "country": "Spain", "admin_level": 8}})
        assert created.status_code == 201
        project = created.json()
        assert project["status"] == "locating" and project["latest_job"]["state"] == "queued"
        project_id, job_id = project["id"], project["latest_job"]["id"]

        asyncio.run(locate(_engine(), project_id, job_id, ReplayToolkit()))
        located = client.get(f"/api/v1/projects/{project_id}").json()
        assert located["status"] == "located"
        assert located["place"]["call_id"] == "6d3ee25abd3381f0"
        assert located["check"]["hazards_pass"] is True
        # A name with no boundary leaves the project in not_found with the toolkit's reason.
        assert client.post(f"/api/v1/projects/{project_id}/locate", json={"name": "x"}).status_code == 202
        job_id = client.get(f"/api/v1/projects/{project_id}").json()["latest_job"]["id"]
        asyncio.run(locate(_engine(), project_id, job_id, ReplayToolkit()))
        assert client.get(f"/api/v1/projects/{project_id}").json()["status"] == "not_found"

        client.post(f"/api/v1/projects/{project_id}/locate",
                    json={"name": "València", "country": "Spain", "admin_level": 8})
        job_id = client.get(f"/api/v1/projects/{project_id}").json()["latest_job"]["id"]
        asyncio.run(locate(_engine(), project_id, job_id, ReplayToolkit()))

        started = client.post(f"/api/v1/projects/{project_id}/imports")
        assert started.status_code == 202
        assert client.post(f"/api/v1/projects/{project_id}/imports").status_code == 409
        job_id = started.json()["latest_job"]["id"]
        asyncio.run(import_city(_engine(), project_id, job_id, ReplayToolkit()))

        ready = client.get(f"/api/v1/projects/{project_id}").json()
        assert ready["status"] == "ready" and ready["revision"] == 1
        assert ready["latest_job"]["state"] == "succeeded"

        layers = {layer["key"]: layer for layer in client.get(f"/api/v1/projects/{project_id}/layers").json()["layers"]}
        assert layers["osm.buildings"]["receipt_ids"] == ["1c93ea29099c3ea4"]
        substations = client.get(f"/api/v1/projects/{project_id}/layers/osm.substations").json()
        assert substations["type"] == "FeatureCollection" and len(substations["features"]) == 18

        numbers = {n["id"]: n for n in client.get(f"/api/v1/projects/{project_id}/numbers").json()["numbers"]}
        residents = numbers[f"{project_id}.today.population.residents"]
        assert residents["value"] == 860025 and residents["call_id"] == "9924905561477caa"

        receipts = {r["call_id"] for r in client.get(f"/api/v1/projects/{project_id}/receipts").json()["receipts"]}
        assert {"6d3ee25abd3381f0", "9924905561477caa", "1c93ea29099c3ea4"} <= receipts

    from sqlalchemy import text

    with _engine().begin() as connection:  # cascades to jobs, revisions, features, receipts
        connection.execute(text("DELETE FROM projects WHERE id = :id"), {"id": project_id})
        connection.execute(text("DELETE FROM procrastinate_jobs"))


def test_fixture_source_refuses_writes(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("TWIN_DATA_SOURCE", "fixture")
    from twin_api.main import app

    with TestClient(app) as client:
        response = client.post("/api/v1/projects", json={"name": "x", "city": {"name": "y"}})
        assert response.status_code == 409
        assert client.get("/api/v1/projects/valencia").json()["status"] == "ready"


@pytest.mark.parametrize("name,model", [
    ("project-create.json", "ProjectCreate"),
    ("project-detail.json", "ProjectDetail"),
    ("project-job.json", "Job"),
    ("receipt-list.json", "ReceiptList"),
])
def test_contract_examples_match_the_models(name, model):
    from pathlib import Path

    from twin_api import projects_api

    path = Path(__file__).resolve().parents[2] / "contracts/examples" / name
    getattr(projects_api, model).model_validate_json(path.read_text(encoding="utf-8"))
