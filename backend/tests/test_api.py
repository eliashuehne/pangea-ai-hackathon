import os
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url


@pytest.fixture
def client():
    from twin_api.main import app

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def client_without_database(monkeypatch, request):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("TWIN_DATA_SOURCE", "postgis")
    return request.getfixturevalue("client")


def test_liveness_does_not_need_a_database(client_without_database):
    assert client_without_database.get("/healthz").status_code == 200


def test_readiness_rejects_an_unconfigured_database(client_without_database):
    response = client_without_database.get("/readyz")
    assert response.status_code == 503
    assert response.json() == {"status": "not_ready"}


def test_migrations_and_projects(monkeypatch, request):
    database_url = os.environ.get("TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("set TEST_DATABASE_URL to a disposable PostGIS database")
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.delenv("TWIN_DATA_SOURCE", raising=False)

    command = [sys.executable, "-m", "twin_api.init_db"]
    with subprocess.Popen(command) as first, subprocess.Popen(command) as second:
        assert first.wait(timeout=180) == 0
        assert second.wait(timeout=180) == 0
    subprocess.run(command, check=True, timeout=180)

    client = request.getfixturevalue("client")
    assert client.get("/readyz").status_code == 200
    keys = ("id", "name", "boundary_ref", "status", "revision", "country", "check_call_id")
    assert [{k: p[k] for k in keys} for p in client.get("/api/v1/projects").json()["projects"]] == [
        {
            "id": "valencia",
            "name": "Valencia",
            "boundary_ref": "e39384d8b7900f24",
            "status": "ready",
            "revision": 1,
            "country": "Spain",
            "check_call_id": "9924905561477caa",
        }
    ]

    engine = create_engine(make_url(database_url).set(drivername="postgresql+psycopg"))
    try:
        with engine.connect() as connection:
            assert connection.scalar(text("SELECT count(*) FROM procrastinate_jobs")) == 0
    finally:
        engine.dispose()
