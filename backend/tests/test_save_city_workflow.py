"""Save City run contracts and PostGIS queue/revision lifecycle."""

import asyncio
import json
import os
import uuid
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import insert, text

from twin_api.db import projects, revisions
from twin_api.history.commits import record_revision
from twin_api.paths import REPO_ROOT


def test_nim_uses_only_eligible_step_keys(monkeypatch):
    from twin_api.save_city.nim import choose_step

    monkeypatch.setenv("NVIDIA_API_KEY", "mock-key")

    choice = "unavailable"

    def respond(request):
        assert request.url == "https://integrate.api.nvidia.com/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer mock-key"
        body = json.loads(request.content)
        assert body["model"] == "nvidia/nemotron-3.5-bolt-e4b"
        assert body["max_tokens"] <= 100
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({"step": choice})}}]})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        assert choose_step([{"key": "housing"}, {"key": "parks"}], client=client) == "housing"
        choice = "parks"
        assert choose_step([{"key": "housing"}, {"key": "parks"}], client=client) == "parks"
    monkeypatch.delenv("NVIDIA_API_KEY")
    assert choose_step([{"key": "housing"}, {"key": "parks"}]) == "housing"


def test_nous_tinsel_alpha_uses_reasoning_budget_and_falls_back_on_null(monkeypatch):
    from twin_api.save_city.nim import choose_step

    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    monkeypatch.delenv("SAVE_CITY_LLM_PROVIDER", raising=False)
    monkeypatch.setenv("NOUS_API_KEY", "nous-mock-key")

    reply_content: str | None = json.dumps({"step": "parks"})

    def respond(request):
        assert request.url == "https://inference-api.nousresearch.com/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer nous-mock-key"
        body = json.loads(request.content)
        assert body["model"] == "stealth/tinsel-alpha"
        assert body["reasoning"] == {"effort": "low"}
        assert body["max_tokens"] >= 1024
        return httpx.Response(200, json={"choices": [{"message": {"content": reply_content}}]})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        assert choose_step([{"key": "housing"}, {"key": "parks"}], client=client) == "parks"
        reply_content = None
        assert choose_step([{"key": "housing"}, {"key": "parks"}], client=client) == "housing"
    monkeypatch.delenv("NOUS_API_KEY")
    assert choose_step([{"key": "housing"}, {"key": "parks"}], provider="nous") == "housing"


def test_run_example_and_invalid_scene():
    from twin_api.save_city.models import Run, Scene

    Run.model_validate_json((REPO_ROOT / "contracts/examples/save-city-run.json").read_text())
    with pytest.raises(ValueError, match="bounds"):
        Scene(id="x", title="x", caption="x", bbox=(5, 0, 3, 1),
              features={"type": "FeatureCollection", "features": []}, receipt_ids=[])
    point = Scene(id="x", title="x", caption="x", bbox=(0, 0, 0, 0),
                  features={"type": "FeatureCollection", "features": []}, receipt_ids=[])
    west, south, east, north = point.bbox
    assert west < 0 < east and south < 0 < north


@pytest.fixture
def database(monkeypatch):
    if not (url := os.environ.get("TEST_DATABASE_URL")):
        pytest.skip("set TEST_DATABASE_URL to a disposable PostGIS database")
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("TWIN_DATA_SOURCE", "postgis")
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    from twin_api.jobs import _engine

    _engine.cache_clear()
    engine = _engine()
    project_id = f"save-city-test-{uuid.uuid4().hex}"
    config = Config(REPO_ROOT / "backend/alembic.ini")
    with engine.connect() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "heads")
        connection.commit()
    with engine.begin() as connection:
        connection.execute(insert(projects).values(id=project_id, name="Test city", current_revision=1))
        connection.execute(insert(revisions).values(project_id=project_id, revision=1))
        baseline = record_revision(connection, project_id, 1).hex()
    yield project_id, engine, baseline
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM projects WHERE id = :p"), {"p": project_id})
        connection.execute(text("DELETE FROM procrastinate_jobs WHERE args->>'project_id' = :p"), {"p": project_id})
    engine.dispose()
    _engine.cache_clear()


def test_run_duplicate_retry_and_publish(database, monkeypatch):
    from twin_api.jobs import make_app
    from twin_api.main import app
    from twin_api.save_city import workflow

    project_id, engine, baseline = database
    path = f"/api/v1/projects/{project_id}/save-city"
    evaluations = []

    def inspect(source, p, *, revision):
        assert (p, revision) == (project_id, 1)
        return {"steps": [
            {"key": "housing", "label": "Optimize housing", "status": "ready", "dependencies": []},
            {"key": "roads", "label": "Optimize roads", "status": "ready", "dependencies": ["housing"]},
        ]}

    def evaluate(source, p, revision, key, *, prior):
        evaluations.append(key)
        if key == "roads" and evaluations.count("roads") == 1:
            raise RuntimeError("test interruption")
        if key == "roads":
            assert prior["housing"]["outputs"] == {"fully_relocated": False}
            return {"status": "completed", "receipt_ids": []}
        changes = {"type": "FeatureCollection", "features": [{
            "type": "Feature",
            "geometry": {"type": "MultiPolygon", "coordinates": [
                [[(0, 0), (1, 0), (1, 1), (0, 1), (0, 0)]],
                [[(1, 0), (2, 0), (2, 1), (1, 1), (1, 0)]],
            ]},
            "properties": {"action": "receive"},
        }]}
        return {"status": "completed", "receipt_ids": ["abcd"], "outputs": {"fully_relocated": False},
                "changes": changes, "scene": {
            "id": "housing", "title": "Housing", "caption": "Review the housing allocation.",
            "bbox": [0, 0, 1, 1], "receipt_ids": ["abcd"], "mode": "plan",
            "features": {"type": "FeatureCollection", "features": [{
                "type": "Feature", "geometry": {"type": "Point", "coordinates": [0.5, 0.5]},
                "properties": {"action": "receive"},
            }]},
        }}

    async def drain():
        async with make_app().open_async() as queue:
            await queue.run_worker_async(queues=["projects"], wait=False)

    monkeypatch.setattr(workflow, "inspect_city", inspect)
    monkeypatch.setattr(workflow, "evaluate_step", evaluate)
    with TestClient(app) as client:
        assert client.get(f"{path}/runs/latest").json() is None
        funnel = {"tailscale-funnel-request": "?1"}
        assert client.get(f"{path}/readiness").json()["can_start"] is True
        assert client.get(f"{path}/readiness", headers=funnel).json()["can_start"] is False
        assert client.post(f"{path}/runs", headers=funnel).status_code == 403
        with ThreadPoolExecutor(2) as pool:
            starts = list(pool.map(lambda _: client.post(f"{path}/runs").json(), range(2)))
        assert starts[0]["id"] == starts[1]["id"]
        assert starts[0]["status"] == "queued"
        run_id = starts[0]["id"]
        with engine.connect() as connection:
            assert connection.scalar(text(
                "SELECT count(*) FROM procrastinate_jobs WHERE args->>'project_id' = :p"
            ), {"p": project_id}) == 1

        asyncio.run(drain())
        failed = client.get(f"{path}/runs/latest").json()
        assert failed["status"] == "failed" and failed["manifest"] is None and failed["error"]
        assert client.post(f"{path}/runs").json()["id"] == run_id
        asyncio.run(drain())

        done = client.get(f"{path}/runs/{run_id}", headers={"tailscale-funnel-request": "?1"}).json()
        assert done["status"] == "completed"
        assert done["manifest"]["baseline_commit"] == baseline
        assert done["manifest"]["proposal_commit"] != baseline
        assert done["manifest"]["scenes"][1]["id"] == "housing"
        assert any("partially resolved" in warning for warning in done["manifest"]["warnings"])
        assert evaluations == ["housing", "roads", "roads"]
        assert client.post(f"{path}/runs").json()["id"] == run_id

        proposal = bytes.fromhex(done["manifest"]["proposal_commit"])
        from twin_api.history.query import layer_geojson

        with engine.begin() as connection:
            layer = layer_geojson(connection, project_id, proposal, "save-city.housing")
            assert layer["features"][0]["geometry"]["type"] == "Polygon"
            assert layer["features"][0]["properties"]["receipt_ids"] == ["abcd"]
            connection.execute(insert(revisions).values(project_id=project_id, revision=2))
            record_revision(connection, project_id, 2)
            connection.execute(text("UPDATE projects SET current_revision = 2 WHERE id = :p"), {"p": project_id})
        later = client.get(f"{path}/runs/latest").json()
        assert later["baseline_revision"] == 1
        assert later["manifest"] == done["manifest"]
