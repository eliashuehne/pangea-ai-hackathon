"""Versioned data migrations: discovery, naming and the runner.

The runner tests need a disposable PostGIS database (TEST_DATABASE_URL).
"""

import os
import subprocess
import sys
import types

import pytest
from sqlalchemy import text

from twin_api import data_migrations
from twin_api.data_migrations import Skip, discover, run_pending


def test_migrations_are_numbered_documented_and_ordered():
    found = discover()
    ids = [migration.id for migration in found]
    assert ids == sorted(ids)
    assert ids[:3] == [
        "d0001_seed_valencia_project",
        "d0002_import_valencia_from_call_log",
        "d0003_copy_valencia_city_parts",
    ]
    assert all(migration.description for migration in found)


def test_a_migration_without_docstring_is_rejected():
    module = types.ModuleType("twin_api.data_migrations.d9999_bad")
    module.upgrade = lambda engine: None
    with pytest.raises(RuntimeError, match="docstring"):
        data_migrations._load(module)


@pytest.fixture
def engine(monkeypatch):
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("set TEST_DATABASE_URL to a disposable PostGIS database")
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.delenv("TWIN_DATA_SOURCE", raising=False)
    subprocess.run([sys.executable, "-m", "twin_api.init_db"], check=True, timeout=60)
    from twin_api.db import create_database_engine, require_database_url

    engine = create_database_engine(require_database_url())
    yield engine
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM data_migrations WHERE id LIKE 'd9%'"))
    engine.dispose()


def _fake(monkeypatch, *migrations):
    real = discover()
    monkeypatch.setattr(data_migrations, "discover", lambda: real + list(migrations))


def test_init_db_records_every_migration_once(engine):
    with engine.connect() as connection:
        recorded = set(connection.scalars(text("SELECT id FROM data_migrations")))
    assert {migration.id for migration in discover()} <= recorded
    assert run_pending(engine) == []


def test_runner_records_success_retries_skip_and_stops_on_failure(engine, monkeypatch):
    calls = []

    def ok(_engine):
        calls.append("ok")

    def skip(_engine):
        calls.append("skip")
        raise Skip("not yet")

    def boom(_engine):
        calls.append("boom")
        raise ValueError("broken data")

    Migration = data_migrations.DataMigration
    _fake(monkeypatch, Migration("d9001_ok", "ok", ok), Migration("d9002_skip", "skip", skip))
    assert run_pending(engine) == ["d9001_ok"]
    assert run_pending(engine) == []
    assert calls == ["ok", "skip", "skip"]

    _fake(monkeypatch, Migration("d9003_boom", "boom", boom), Migration("d9004_after", "after", ok))
    with pytest.raises(ValueError, match="broken data"):
        run_pending(engine)
    assert "d9003_boom" not in data_migrations.applied(engine)
    assert "d9004_after" not in data_migrations.applied(engine)
