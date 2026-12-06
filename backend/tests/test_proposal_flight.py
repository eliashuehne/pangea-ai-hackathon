from twin_api.planner.flight import relocation_stops, select_story


def test_planner_cells_produce_a_ranked_relocation_route():
    rows = [
        {"from_cell": 1, "to_cell": 2, "residents": 4},
        {"from_cell": 0, "to_cell": 2, "residents": 40},
        {"from_cell": 0, "to_cell": 9, "residents": 100},
    ]
    points = {0: (-0.38, 39.47), 1: (-0.35, 39.4), 2: (-0.39, 39.5)}
    stops = relocation_stops(rows, [], [], points.get)
    assert [(stop.origin, stop.destination) for stop in stops] == [
        ((-0.38, 39.47), (-0.39, 39.5)),
        ((-0.35, 39.4), (-0.39, 39.5)),
    ]


def test_model_can_choose_verified_stops_but_cannot_add_one():
    rows = [
        {"from_cell": 0, "to_cell": 2, "residents": 40},
        {"from_cell": 1, "to_cell": 2, "residents": 4},
    ]
    points = {0: (-0.38, 39.47), 1: (-0.35, 39.4), 2: (-0.39, 39.5)}
    first, second = relocation_stops(rows, [], [], points.get)
    assert select_story([first, second], [second.id, first.id]) == [second, first]
    assert select_story([first, second], [second.id, "unknown"]) == [first, second]


def test_archived_block_moves_use_freed_land_not_a_district_centroid():
    freed = [{
        "id": "F-01-02-flood_river", "properties": {"hazards": ["flood_river"]},
        "geometry": {"type": "Polygon", "coordinates": [[[0, 0], [2, 0], [2, 2], [0, 0]]]},
    }]
    districts = [{
        "id": "D-02-03", "properties": {},
        "geometry": {"type": "Polygon", "coordinates": [[[4, 0], [6, 0], [6, 2], [4, 0]]]},
    }]
    stops = relocation_stops([{"from_block": "01-02", "to_block": "02-03", "residents": 80}],
                             freed, districts, lambda _: None)
    assert [(stop.origin, stop.destination, stop.hazard) for stop in stops] == [((1, 1), (5, 1), "river")]


def test_story_provider_failure_keeps_verified_stops(monkeypatch):
    from twin_api.planner import flight

    stop = flight.FlightStop(id="move-0", kind="relocation", origin=(-0.38, 39.47), destination=(-0.39, 39.5))
    monkeypatch.setattr(flight, "_ask_nim", lambda *args, **kwargs: None)
    assert flight._llm_story(None, [stop]) == ([stop], None)


def test_proposal_flight_response_from_postgis(monkeypatch):
    import os
    import uuid

    import pytest
    from alembic import command
    from alembic.config import Config
    from fastapi.testclient import TestClient
    from sqlalchemy import insert, text

    from twin_api.db import create_database_engine, projects, require_database_url, revisions
    from twin_api.history.commits import Author, commit_state, record_revision
    from twin_api.main import app
    from twin_api.planner import flight, flight_jobs, runner
    from twin_api.paths import REPO_ROOT

    if not (url := os.environ.get("TEST_DATABASE_URL")):
        pytest.skip("set TEST_DATABASE_URL to a disposable PostGIS database")
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("TWIN_DATA_SOURCE", "postgis")
    project = f"flight-{uuid.uuid4().hex[:8]}"
    engine = create_database_engine(require_database_url())
    config = Config(REPO_ROOT / "backend/alembic.ini")
    with engine.connect() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "heads")
        connection.commit()
    try:
        with engine.begin() as connection:
            connection.execute(insert(projects).values(id=project, name="Flight test", current_revision=1))
            connection.execute(insert(revisions).values(project_id=project, revision=1))
            base = record_revision(connection, project, 1)
            for plan, longitude in [("quick-test", -0.4), ("smart-test", -0.3)]:
                commit_state(
                    connection, project, f"proposals/{plan}", base,
                    layers={"plan.shelters": [{
                        "geometry": {"type": "Point", "coordinates": [longitude, 39.4]},
                        "properties": {"id": "shelter"},
                    }]}, blobs={}, author=Author("agent", "test"), message=plan,
                )
        with TestClient(app) as client:
            url = f"/api/v1/projects/{project}/planner/flight"
            default = client.get(url, params={"revision": 1, "proposal": "proposals/quick-test"})
            smart = client.get(url, params={"revision": 1, "proposal": "proposals/smart-test"})
            assert default.status_code == smart.status_code == 200
            assert default.json()["baseline_commit"] == smart.json()["baseline_commit"] == base.hex()
            assert default.json()["proposal_commit"] != smart.json()["proposal_commit"]
            assert default.json()["stops"][0]["origin"] == [-0.4, 39.4]
            assert smart.json()["stops"][0]["origin"] == [-0.3, 39.4]
            assert client.get(url, params={"revision": 2, "proposal": "proposals/quick-test"}).status_code == 409

            smart_params = {"revision": 1, "proposal": smart.json()["proposal_commit"]}
            monkeypatch.setattr(runner, "dataset_readiness", lambda *args: {})
            monkeypatch.setattr(runner, "run_smart_planner",
                                lambda *args, **kwargs: (["proposals/smart-test"], "Smart plan created"))
            run = runner.start_planner_run(engine, project, mode="smart")
            with engine.connect() as connection:
                queue_id = connection.scalar(text("SELECT queue_job_id FROM project_jobs WHERE id = :id"), {"id": run.id})
            runner.run(engine, project, run.id, queue_id)
            assert runner.get_planner_run(engine, project, run.id).status == "completed"
            assert client.get(url, params={**smart_params, "smart": True}).json()["story_status"] == "queued"
            assert client.post(url, params=smart_params).json()["story_status"] == "queued"
            assert client.post(url, params=smart_params).json()["story_status"] == "queued"
            with engine.connect() as connection:
                queued = connection.execute(text(
                    "SELECT args FROM procrastinate_jobs WHERE task_name = 'project:proposal-flight' "
                    "AND args->>'project_id' = :project"
                ), {"project": project}).scalars().all()
            assert len(queued) == 1
            monkeypatch.setattr(flight, "_ask_nim", lambda *args, **kwargs: '{"stops":["shelters-0"],"emphasis":"place"}')
            flight_jobs.run_story(engine, project, queued[0]["job_id"])
            cached = client.get(url, params={**smart_params, "smart": True}).json()
            assert (cached["story"], cached["story_status"], cached["emphasis"]) == ("smart", "ready", "place")
            assert cached["stops"][0]["origin"] == [-0.3, 39.4]

            default_params = {"revision": 1, "proposal": default.json()["proposal_commit"]}
            assert client.post(url, params=default_params).json()["story_status"] == "queued"
            with engine.connect() as connection:
                failed_id = connection.scalar(text(
                    "SELECT id FROM derivations WHERE project_id = :project AND commit_hash = decode(:commit, 'hex')"
                ), {"project": project, "commit": default.json()["proposal_commit"]})
            monkeypatch.setattr(flight, "_ask_nim", lambda *args, **kwargs: None)
            flight_jobs.run_story(engine, project, failed_id)
            fallback = client.get(url, params={**default_params, "smart": True}).json()
            assert (fallback["story"], fallback["story_status"]) == ("default", "failed")
            assert fallback["stops"] == default.json()["stops"]
    finally:
        with engine.begin() as connection:
            connection.execute(text("DELETE FROM projects WHERE id = :project"), {"project": project})
        engine.dispose()
