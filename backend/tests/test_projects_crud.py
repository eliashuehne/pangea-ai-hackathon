"""Project housekeeping: rename, delete, job and revision lists, stale jobs, receipts export.

The database tests need a disposable PostGIS database (TEST_DATABASE_URL) and remove
the rows they create.
"""

import json
import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from twin_api import projects_api
from twin_api.receipts import export
from twin_api.receipts import main as receipts_main

EXAMPLES = Path(__file__).resolve().parents[2] / "contracts/examples"
PREFIX = "crudtest-"


@pytest.mark.parametrize("name,model", [
    ("project-update.json", "ProjectUpdate"),
    ("project-jobs.json", "JobList"),
    ("project-revisions.json", "RevisionList"),
])
def test_contract_examples_match_the_models(name, model):
    getattr(projects_api, model).model_validate_json((EXAMPLES / name).read_text(encoding="utf-8"))


# Receipts export ----------------------------------------------------------------


def _entry(tool_use_id, ts, files=()):
    return {"ts_utc": ts, "tool": "export_features", "tool_use_id": tool_use_id, "args": {},
            "call_id": tool_use_id[-4:], "files": [{"path": p} for p in files]}


def _write_log(root: Path, entries):
    (root / "data/raw").mkdir(parents=True, exist_ok=True)
    with open(root / "data/calllog.jsonl", "w", encoding="utf-8") as fh:
        fh.writelines(json.dumps(entry) + "\n" for entry in entries)


def _ids(root: Path):
    return [json.loads(line)["tool_use_id"] for line in (root / "data/calllog.jsonl").read_text().splitlines()]


def test_export_appends_new_calls_in_time_order_and_copies_files(tmp_path):
    source, repo = tmp_path / "worker", tmp_path / "repo"
    _write_log(source, [
        _entry("t-late", "2026-12-06T05:00:00Z", ["data/raw/late.geojson"]),
        _entry("t-known", "2026-12-06T01:00:00Z", ["data/raw/known.geojson"]),
        _entry("t-early", "2026-12-06T04:00:00Z", ["data/raw/gone.geojson", "../escape.txt"]),
    ])
    (source / "data/raw/late.geojson").write_text("late")
    (source / "data/raw/known.geojson").write_text("worker copy")
    _write_log(repo, [_entry("t-known", "2026-12-06T01:00:00Z", ["data/raw/known.geojson"])])
    (repo / "data/raw/known.geojson").write_text("repo copy")

    result = export(source, repo)
    assert result.appended == ["t-early", "t-late"]
    assert _ids(repo) == ["t-known", "t-early", "t-late"]
    assert result.copied == ["data/raw/late.geojson"]
    assert result.missing == ["data/raw/gone.geojson"]
    assert (repo / "data/raw/known.geojson").read_text() == "repo copy"
    assert not (tmp_path / "escape.txt").exists()
    assert (repo / "data/.calllog.lock").exists()

    again = export(source, repo)
    assert again.appended == [] and again.copied == []
    assert _ids(repo) == ["t-known", "t-early", "t-late"]


def test_export_into_an_empty_directory(tmp_path, monkeypatch, capsys):
    source = tmp_path / "worker"
    _write_log(source, [_entry("t-1", "2026-12-06T01:00:00Z", ["data/raw/a.geojson"])])
    (source / "data/raw/a.geojson").write_text("a")
    monkeypatch.setenv("CALLLOG_ROOT", str(source))
    out = tmp_path / "out"
    # --from defaults to CALLLOG_ROOT, read when the parser is built.
    assert receipts_main(["export", "--into", str(out)]) == 0
    assert _ids(out) == ["t-1"]
    assert (out / "data/raw/a.geojson").read_text() == "a"
    assert "appended 1 call(s), copied 1 file(s)" in capsys.readouterr().out
    assert receipts_main(["export", "--from", str(tmp_path / "nothing"), "--into", str(out)]) == 1


# Database -----------------------------------------------------------------------


@pytest.fixture
def database(monkeypatch):
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("set TEST_DATABASE_URL to a disposable PostGIS database")
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("PANGEAI_TOOLKIT", "replay")
    monkeypatch.setenv("OPENDATA_MODE", "replay")
    monkeypatch.delenv("TWIN_DATA_SOURCE", raising=False)
    subprocess.run([sys.executable, "-m", "twin_api.init_db"], check=True, timeout=180)
    from twin_api.jobs import _engine

    engine = _engine()
    queue_ids: list[int] = []
    yield engine, queue_ids
    with engine.begin() as connection:  # cascades to jobs, revisions, numbers
        connection.execute(text("DELETE FROM projects WHERE id LIKE :p"), {"p": PREFIX + "%"})
        if queue_ids:
            workers = connection.scalars(text(
                "SELECT worker_id FROM procrastinate_jobs WHERE id = ANY(:ids) AND worker_id IS NOT NULL"
            ), {"ids": queue_ids}).all()
            connection.execute(text("DELETE FROM procrastinate_jobs WHERE id = ANY(:ids)"), {"ids": queue_ids})
            connection.execute(text("DELETE FROM procrastinate_workers WHERE id = ANY(:ids)"), {"ids": workers})


def _project(connection, status="located", revision=None, name="CRUD test"):
    project_id = PREFIX + uuid.uuid4().hex[:8]
    connection.execute(text(
        "INSERT INTO projects (id, name, status, boundary_ref) VALUES (:id, :name, :status, 'e39384d8b7900f24')"
    ), {"id": project_id, "name": name, "status": status})
    if revision:
        for number in range(1, revision + 1):
            connection.execute(text(
                "INSERT INTO revisions (project_id, revision, data_version, receipt_ids) "
                "VALUES (:id, :rev, '2026-12-02b', ARRAY['9924905561477caa'])"
            ), {"id": project_id, "rev": number})
        connection.execute(text(
            "INSERT INTO revision_layers (project_id, revision, key, title) VALUES (:id, :rev, 'boundary', 'Boundary'), "
            "(:id, :rev, 'osm.roads', 'Roads')"
        ), {"id": project_id, "rev": revision})
        connection.execute(text(
            "INSERT INTO revision_numbers (project_id, revision, id, entry) VALUES (:id, :rev, 'n1', '{}')"
        ), {"id": project_id, "rev": revision})
        connection.execute(text("UPDATE projects SET current_revision = :rev WHERE id = :id"),
                           {"id": project_id, "rev": revision})
    return project_id


def _job(connection, project_id, *, state="running", kind="import", queue_status=None, age="0 minutes",
         queue_ids=None, worker_heartbeat=None, missing_queue_job=False):
    job_id = uuid.uuid4().hex
    queue_job_id = None
    if queue_status:
        worker_id = None
        if worker_heartbeat:
            worker_id = connection.scalar(text(
                "INSERT INTO procrastinate_workers (last_heartbeat) VALUES (now() - CAST(:age AS interval)) RETURNING id"
            ), {"age": worker_heartbeat})
        queue_job_id = connection.scalar(text(
            "INSERT INTO procrastinate_jobs (queue_name, task_name, status, worker_id) "
            "VALUES ('projects', 'project:import', CAST(:s AS procrastinate_job_status), :w) RETURNING id"
        ), {"s": queue_status, "w": worker_id})
        queue_ids.append(queue_job_id)
    elif missing_queue_job:
        queue_job_id = 987654321012
    connection.execute(text(
        "INSERT INTO project_jobs (id, project_id, kind, state, queue_job_id, created_at, updated_at) "
        "VALUES (:id, :p, :k, :s, :q, now() - CAST(:age AS interval), now() - CAST(:age AS interval))"
    ), {"id": job_id, "p": project_id, "k": kind, "s": state, "q": queue_job_id, "age": age})
    return job_id


def test_rename_delete_and_lists(database):
    engine, _ = database
    from twin_api.main import app

    with engine.begin() as connection:
        project_id = _project(connection, status="ready", revision=2)
        older = _job(connection, project_id, state="succeeded", kind="locate", age="10 minutes")
        newer = _job(connection, project_id, state="succeeded", age="1 minute")
        busy = _project(connection, status="importing")

    with TestClient(app) as client:
        renamed = client.patch(f"/api/v1/projects/{project_id}", json={"name": "  New name "})
        assert renamed.status_code == 200
        assert renamed.json()["name"] == "New name" and renamed.json()["id"] == project_id
        assert client.patch(f"/api/v1/projects/{project_id}", json={}).json()["name"] == "New name"
        assert client.patch(f"/api/v1/projects/{project_id}", json={"name": " "}).status_code == 422
        assert client.patch(f"/api/v1/projects/{project_id}", json={"name": ""}).status_code == 422
        assert client.patch(f"/api/v1/projects/{PREFIX}none", json={"name": "x"}).status_code == 404

        jobs = client.get(f"/api/v1/projects/{project_id}/jobs").json()["jobs"]
        assert [j["id"] for j in jobs] == [newer, older]
        assert client.get(f"/api/v1/projects/{PREFIX}none/jobs").status_code == 404

        revisions = client.get(f"/api/v1/projects/{project_id}/revisions").json()["revisions"]
        assert [(r["revision"], r["current"], r["layer_count"], r["number_count"]) for r in revisions] == [
            (2, True, 2, 1), (1, False, 0, 0)]
        assert revisions[0]["receipt_ids"] == ["9924905561477caa"]
        assert client.get(f"/api/v1/projects/{busy}/revisions").json() == {"revisions": []}

        assert client.delete(f"/api/v1/projects/{busy}").status_code == 409
        assert client.delete(f"/api/v1/projects/{project_id}").status_code == 204
        assert client.get(f"/api/v1/projects/{project_id}").status_code == 404
        assert client.delete(f"/api/v1/projects/{project_id}").status_code == 404

    with engine.connect() as connection:
        for table in ("project_jobs", "revisions", "revision_layers", "revision_numbers"):
            count = connection.scalar(text(f"SELECT count(*) FROM {table} WHERE project_id = :id"), {"id": project_id})
            assert count == 0, table


def test_stale_jobs_fail_and_release_their_project(database):
    engine, queue_ids = database
    from twin_api.workflow.housekeeping import fail_stale_jobs

    with engine.begin() as connection:
        crashed = _project(connection, status="importing", revision=1)
        crashed_job = _job(connection, crashed, queue_status="failed", queue_ids=queue_ids)
        lost = _project(connection, status="locating")
        lost_job = _job(connection, lost, kind="locate", state="queued", missing_queue_job=True)
        never = _project(connection, status="locating")
        never_job = _job(connection, never, kind="locate", state="queued", age="10 minutes")
        dead = _project(connection, status="importing")
        dead_job = _job(connection, dead, queue_status="doing", worker_heartbeat="2 days", queue_ids=queue_ids)

        alive = _project(connection, status="importing")
        alive_job = _job(connection, alive, queue_status="doing", worker_heartbeat="5 seconds", queue_ids=queue_ids)
        waiting = _project(connection, status="importing")
        waiting_job = _job(connection, waiting, state="queued", queue_status="todo", queue_ids=queue_ids)
        fresh = _project(connection, status="locating")
        fresh_job = _job(connection, fresh, kind="locate", state="queued")

    changed = {job.job_id for job in fail_stale_jobs(engine)}
    assert {crashed_job, lost_job, never_job, dead_job} <= changed
    assert not {alive_job, waiting_job, fresh_job} & changed

    with engine.connect() as connection:
        def state(project_id):
            return connection.execute(text(
                "SELECT p.status, p.message, j.state, j.message AS job_message FROM projects p "
                "JOIN project_jobs j ON j.project_id = p.id WHERE p.id = :id"
            ), {"id": project_id}).mappings().one()

        assert state(crashed)["status"] == "ready" and state(crashed)["state"] == "failed"
        assert "ended as failed" in state(crashed)["job_message"]
        assert state(lost)["status"] == "failed" and "no longer exists" in state(lost)["message"]
        assert state(never)["status"] == "failed"
        assert state(dead)["status"] == "failed" and "heartbeats" in state(dead)["job_message"]
        assert state(alive)["status"] == "importing" and state(alive)["state"] == "running"
        assert state(waiting)["state"] == "queued"
        assert state(fresh)["state"] == "queued"

    assert not {crashed_job, lost_job} & {job.job_id for job in fail_stale_jobs(engine)}
