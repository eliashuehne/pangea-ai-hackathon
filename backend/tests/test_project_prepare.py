import asyncio

from fastapi.testclient import TestClient

from test_workflow import FakeTrees, database


def test_create_prepares_the_city_without_a_second_api_request(database, monkeypatch):
    from twin_api.jobs import make_app
    from twin_api.main import app
    from twin_api.opendata import registry

    monkeypatch.setattr(registry, "ADAPTERS", [FakeTrees()])

    async def run_queue():
        async with make_app().open_async() as queue:
            await queue.run_worker_async(queues=["projects"], wait=False)

    with TestClient(app) as client:
        created = client.post("/api/v1/projects", json={
            "name": "Viewer-first Valencia",
            "city": {"name": "Valencia", "country": "Spain", "admin_level": 8},
            "auto_import": True,
        })
        assert created.status_code == 201
        project_path = f"/api/v1/projects/{created.json()['id']}"
        try:
            asyncio.run(run_queue())

            project = client.get(project_path).json()
            assert project["status"] == "ready"
            assert project["latest_job"]["kind"] == "import"
            assert project["latest_job"]["state"] == "succeeded"
            progress = project["latest_job"]["import_progress"]
            assert progress["phase"] == "complete"
            assert len(progress["datasets"]) >= 100
            assert progress["preview_lines"]["features.roads"]
            datasets = {dataset["id"]: dataset for dataset in progress["datasets"]}
            assert datasets["population"]["status"] == "imported"
            assert datasets["street-trees"]["receipt_ids"] == ["src_00000000000000aa"]
            assert client.get(f"{project_path}/city/meta").status_code == 200
        finally:
            client.delete(project_path)
