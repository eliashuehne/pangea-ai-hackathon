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
    subprocess.run([sys.executable, "-m", "twin_api.init_db"], check=True, timeout=180)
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


def _counts(engine, sql, project="valencia", revision=1):
    with engine.connect() as connection:
        return connection.execute(text(sql), {"p": project, "r": revision}).all()


def test_d0004_copies_missing_layers_and_numbers_once(engine):
    """d0004 ran inside init_db; remove two layers and some numbers and rerun it."""
    import json

    from twin_api.paths import REPO_ROOT

    fixture = json.loads((REPO_ROOT / "data/fixtures.json").read_text())["projects"][0]
    districts = json.loads((REPO_ROOT / "plan/districts.geojson").read_text())
    frames_path = REPO_ROOT / fixture["layers"]["network.growth_frames"]["path"]

    with engine.begin() as connection:
        connection.execute(text(
            "DELETE FROM revision_layers WHERE project_id='valencia' AND key IN "
            "('plan.districts','network.growth_frames','network.growth_tubes')"))
        removed = connection.execute(text(
            "DELETE FROM revision_numbers WHERE project_id='valencia' AND id LIKE 'valencia.plan.%'"))
    assert removed.rowcount > 0

    from twin_api.data_migrations import d0004_copy_valencia_fixture_layers as d0004

    d0004.upgrade(engine)
    layers = dict(_counts(
        engine, "SELECT key, feature_count FROM revision_layers WHERE project_id=:p"))
    assert layers["plan.districts"] == len(districts["features"])
    assert layers["network.growth_tubes"] == 10248
    # growth_frames is a living-city-growth/1 document, not GeoJSON: a json asset.
    assert "network.growth_frames" not in layers
    assets = dict(_counts(
        engine, "SELECT key, kind FROM revision_assets WHERE project_id=:p"))
    assert assets["network.growth_frames"] == "json"
    numbers = {r[0] for r in _counts(
        engine, "SELECT id FROM revision_numbers WHERE project_id=:p")}
    register = json.loads((REPO_ROOT / "data/numbers.json").read_text())["numbers"]
    assert {n["id"] for n in register} <= numbers

    before = _counts(engine, "SELECT 'l', count(*) FROM revision_layers WHERE project_id=:p "
                             "UNION ALL SELECT 'a', count(*) FROM revision_assets WHERE project_id=:p "
                             "UNION ALL SELECT 'n', count(*) FROM revision_numbers WHERE project_id=:p")
    d0004.upgrade(engine)
    assert _counts(engine, "SELECT 'l', count(*) FROM revision_layers WHERE project_id=:p "
                           "UNION ALL SELECT 'a', count(*) FROM revision_assets WHERE project_id=:p "
                           "UNION ALL SELECT 'n', count(*) FROM revision_numbers WHERE project_id=:p") == before


def test_d0004_skips_without_a_revision(engine, monkeypatch):
    from twin_api.data_migrations import d0004_copy_valencia_fixture_layers as d0004

    monkeypatch.setattr(d0004, "PROJECT_ID", "nowhere")
    with pytest.raises(Skip):
        d0004.upgrade(engine)


def test_d0006_refresh_valencia_ortho(engine):
    """d0006 ran inside init_db; the revision holds the checked-in ortho set."""
    import json
    import zlib

    from twin_api.paths import REPO_ROOT

    meta = (REPO_ROOT / "data/city/valencia/ortho.json").read_bytes()
    parts = dict(_counts(
        engine, "SELECT part, body FROM revision_city_parts WHERE project_id=:p AND part LIKE 'ortho%'"))
    assert bytes(parts["ortho"]) == meta
    for image in json.loads(meta)["images"]:
        assert bytes(parts[f"ortho/{image['file']}"])[:2] == b"\xff\xd8"

    crc_before = {part: zlib.crc32(bytes(body)) for part, body in parts.items()}

    from twin_api.data_migrations import d0006_refresh_valencia_ortho as d0006

    d0006.upgrade(engine)
    after = dict(_counts(
        engine, "SELECT part, body FROM revision_city_parts WHERE project_id=:p AND part LIKE 'ortho%'"))
    assert {part: zlib.crc32(bytes(body)) for part, body in after.items()} == crc_before
