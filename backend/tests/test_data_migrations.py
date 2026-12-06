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

    districts = json.loads((REPO_ROOT / "plan/districts.geojson").read_text())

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

def test_d0007_carries_previous_rows_into_the_current_revision(engine, tmp_path):
    """d0007 ran inside init_db on Valencia; rehearse it on a small two-revision project."""
    import json

    from sqlalchemy import insert

    from twin_api.db import projects
    from twin_api.workflow import store

    try:
        project_id = "carry-migration-test"
        with engine.begin() as connection:
            connection.execute(insert(projects).values(id=project_id, name="Carry migration"))
            job_id = store.create_job(connection, project_id, "import")
        path = tmp_path / "b.geojson"
        path.write_text(json.dumps({"type": "FeatureCollection", "features": [
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-0.376, 39.47]},
             "properties": {"id": "b1"}},
        ]}))
        store.publish_revision(
            engine, project_id, job_id, data_version=None, receipt_ids=[],
            feature_layers=[("b", "Layer B", ["call-b"], path)],
            numbers=[{"id": "n2", "value": 2}],
            assets=[{"key": "g", "kind": "grid", "title": "Grid g", "storage_key": "sha:g",
                     "media_type": "image/tiff", "bytes": 10, "sha256": "0" * 64, "receipt_ids": [],
                     "meta": {}}],
            city_parts={"p": b"part-bytes"})
        # Revision 2 as a pre-carry-forward import left it: only its own rows.
        second = tmp_path / "a.geojson"
        second.write_text(json.dumps({"type": "FeatureCollection", "features": []}))
        store.publish_revision(
            engine, project_id, job_id, data_version=None, receipt_ids=[],
            feature_layers=[("a", "Layer A", ["call-a"], second)], numbers=[])
        # Undo the automatic carry so revision 2 looks like a pre-carry-forward import.
        with engine.begin() as connection:
            connection.execute(text(
                "DELETE FROM revision_layers WHERE project_id=:p AND revision=2 AND key='b'"),
                {"p": project_id})
            connection.execute(text(
                "DELETE FROM revision_numbers WHERE project_id=:p AND revision=2 AND id='n2'"),
                {"p": project_id})
            connection.execute(text(
                "DELETE FROM revision_assets WHERE project_id=:p AND revision=2 AND key='g'"),
                {"p": project_id})
            connection.execute(text(
                "DELETE FROM revision_city_parts WHERE project_id=:p AND revision=2 AND part='p'"),
                {"p": project_id})

        from twin_api.data_migrations import d0007_carry_forward_current_revisions as d0007

        d0007.upgrade(engine)
        layers = {r[0] for r in _counts(
            engine, "SELECT key FROM revision_layers WHERE project_id=:p AND revision=2", project_id, 2)}
        assert layers == {"boundary", "a", "b"}
        numbers = {r[0] for r in _counts(
            engine, "SELECT id FROM revision_numbers WHERE project_id=:p AND revision=2", project_id, 2)}
        assert numbers == {"n2"}
        assets = {r[0] for r in _counts(
            engine, "SELECT key FROM revision_assets WHERE project_id=:p AND revision=2", project_id, 2)}
        assert assets == {"g"}
        parts = {r[0] for r in _counts(
            engine, "SELECT part FROM revision_city_parts WHERE project_id=:p AND revision=2",
            project_id, 2)}
        assert parts == {"p"}

        with engine.connect() as connection:
            commit_count = connection.scalar(
                text("SELECT count(*) FROM commits WHERE project_id=:p"), {"p": project_id})
        d0007.upgrade(engine)
        assert {r[0] for r in _counts(
            engine, "SELECT key FROM revision_layers WHERE project_id=:p AND revision=2",
            project_id, 2)} == layers
        with engine.connect() as connection:
            assert connection.scalar(
                text("SELECT count(*) FROM commits WHERE project_id=:p"), {"p": project_id}) == commit_count
    finally:
        with engine.begin() as connection:
            connection.execute(text("DELETE FROM projects WHERE id = :p"), {"p": project_id})
            connection.execute(text("DELETE FROM procrastinate_jobs"))


def test_valencia_original_network_frames_are_served_as_a_layer(engine):
    import json

    from fastapi.testclient import TestClient

    from twin_api.main import app
    from twin_api.paths import REPO_ROOT

    expected = json.loads((REPO_ROOT / "network/growth/frames.json").read_text())
    with TestClient(app) as client:
        result = client.get("/api/v1/projects/valencia/layers/network.growth_frames")
        assert result.status_code == 200, result.text
        assert result.json() == expected


def test_valencia_network_backfill_serves_both_playbacks(engine):
    from fastapi.testclient import TestClient

    from twin_api.main import app

    migration_id = "d0008_backfill_valencia_network_strike"
    with engine.begin() as connection:
        connection.execute(text(
            "DELETE FROM revision_layers WHERE project_id = 'valencia' AND key LIKE 'network.growth_strike_%'"))
        connection.execute(text(
            "DELETE FROM revision_assets WHERE project_id = 'valencia' "
            "AND key IN ('network.growth_frames', 'network.growth_strike_frames')"))
        connection.execute(text("DELETE FROM data_migrations WHERE id = :id"), {"id": migration_id})

    assert migration_id in run_pending(engine)
    assert run_pending(engine) == []

    base = "/api/v1/projects/valencia/layers/network.growth_strike_"
    with TestClient(app) as client:
        tubes = client.get(base + "tubes")
        frames = client.get(base + "frames")
        crossings = client.get(base + "crossings")
        final = client.get(base + "final")
        normal = client.get("/api/v1/projects/valencia/layers/network.growth_frames")

    assert normal.status_code == 200, normal.text
    assert normal.json()["frames"]
    for response in (tubes, frames, crossings, final):
        assert response.status_code == 200, response.text
    frame_data = frames.json()
    tube_count = len(tubes.json()["features"])
    assert 0 < frame_data["events"][0]["frame"] < len(frame_data["frames"])
    assert all(len(frame["r"]) == tube_count for frame in frame_data["frames"])
    assert crossings.json()["features"]
    assert final.json()["features"]


def test_d0011_removes_other_cities_numbers_from_valencia(engine):
    """d0004 copies the whole shared register; d0011 then keeps only Valencia's own entries."""
    import json

    from twin_api.data_migrations import d0011_scope_register_numbers_to_their_city as d0011

    sql = "SELECT id FROM revision_numbers WHERE project_id=:p AND (id LIKE 'karachi.%' OR id LIKE 'san_francisco.%')"
    d0011.upgrade(engine)  # an earlier test may have rerun d0004
    assert _counts(engine, sql) == []
    own = _counts(engine, "SELECT count(*) FROM revision_numbers WHERE project_id=:p AND id LIKE 'valencia.%'")
    assert own[0][0] > 2000
    with engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO revision_numbers (project_id, revision, id, entry) VALUES (:p, :r, :i, CAST(:e AS jsonb))"),
            {"p": "valencia", "r": 1, "i": "karachi.city.population.residents",
             "e": json.dumps({"id": "karachi.city.population.residents"})})
    assert len(_counts(engine, sql)) == 1
    d0011.upgrade(engine)
    assert _counts(engine, sql) == []
    assert _counts(engine, "SELECT count(*) FROM revision_numbers WHERE project_id=:p AND id LIKE 'valencia.%'") == own
    d0011.upgrade(engine)  # nothing left to do


def test_v0f_refresh_replaces_stale_numbers_and_keeps_frames_in_tube_order(engine):
    import hashlib
    import json

    from sqlalchemy import select

    from twin_api.data_migrations import d0014_refresh_valencia_v0f_systems as refresh
    from twin_api.db import features, projects, revision_assets, revision_numbers
    from twin_api.paths import REPO_ROOT
    from twin_api.storage import default_storage

    with engine.begin() as connection:
        revision = connection.scalar(select(projects.c.current_revision).where(projects.c.id == "valencia"))
        scope = dict(project_id="valencia", revision=revision)
        connection.execute(revision_numbers.insert().values(**scope, id="valencia.shelters.retired.test",
                                                            entry={"value": -1}))

    refresh.upgrade(engine)
    city = next(item for item in json.loads((REPO_ROOT / "data/fixtures.json").read_text())["projects"]
                if item["project"]["id"] == "valencia")
    expected = {row["id"]: row for row in json.loads((REPO_ROOT / city["numbers"]).read_text())["numbers"]
                if row["id"].startswith(refresh.PREFIXES)}
    with engine.connect() as connection:
        stored = connection.execute(select(revision_numbers.c.id, revision_numbers.c.entry).filter_by(**scope))
        assert {key: entry for key, entry in stored if key.startswith(refresh.PREFIXES)} == expected
        for prefix in refresh.PLAYBACK:
            tubes_key = prefix + "tubes"
            tubes = json.loads((REPO_ROOT / city["layers"][tubes_key]["path"]).read_text())["features"]
            ordered = connection.scalars(select(features.c.properties).filter_by(**scope, layer=tubes_key)
                                         .order_by(features.c.seq))
            assert list(ordered) == [tube["properties"] for tube in tubes]
            frames_key = prefix + "frames"
            path = REPO_ROOT / city["layers"][frames_key]["path"]
            frame_bytes = path.read_bytes()
            stored_file = connection.execute(select(revision_assets.c.storage_key, revision_assets.c.sha256)
                                             .filter_by(**scope, key=frames_key)).one()
            assert stored_file.sha256 == hashlib.sha256(frame_bytes).hexdigest()
            assert default_storage().path(stored_file.storage_key).read_bytes() == frame_bytes
            assert all(len(frame["r"]) == len(tubes) for frame in json.loads(frame_bytes)["frames"])
