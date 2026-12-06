"""Revision history: hashing, baseline commits for published revisions, the history API.

The database tests need a disposable PostGIS database (TEST_DATABASE_URL) and remove
the projects they create.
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
from sqlalchemy.exc import DBAPIError

from twin_api.history import api, hashing
from twin_api.main import app
from twin_api.history.objects import versions_from_features

EXAMPLES = Path(__file__).resolve().parents[2] / "contracts/examples"
PREFIX = "histtest-"


def _square(x: float, y: float, d: float = 0.001) -> dict:
    return {"type": "Polygon", "coordinates": [[[x, y], [x + d, y], [x + d, y + d], [x, y + d], [x, y]]]}


# Hashing ------------------------------------------------------------------------


def test_feature_hash_ignores_key_order_and_float_noise():
    geometry = hashing.round_geometry({"type": "Point", "coordinates": [-0.37500000001, 39.47]})
    assert geometry == {"type": "Point", "coordinates": [-0.375, 39.47]}
    a = hashing.feature_hash("f1", geometry, {"height_m": 12, "name": "A"})
    b = hashing.feature_hash("f1", geometry, {"name": "A", "height_m": 12})
    assert a == b and len(a) == 32
    assert hashing.feature_hash("f1", geometry, {"name": "B"}) != a
    assert hashing.feature_hash("f2", geometry, {"name": "A", "height_m": 12}) != a


def test_buckets_and_tree_hashes_are_stable():
    assert hashing.bucket_of("0001aa47-d174-42a0-9a93-f3559f9c8f7c") == hashing.bucket_of(
        "0001aa47-d174-42a0-9a93-f3559f9c8f7c")
    assert len(hashing.bucket_of("x")) == 2
    entries = {"b": ("feature", b"\x01" * 32), "a": ("feature", b"\x02" * 32)}
    assert hashing.tree_hash("bucket", {}, entries) == hashing.tree_hash("bucket", {}, dict(reversed(entries.items())))
    assert hashing.tree_hash("bucket", {}, entries) != hashing.tree_hash("layer", {}, entries)


def test_feature_ids_come_from_the_source_or_the_geometry():
    versions = versions_from_features([
        (_square(0, 0), {"id": "src-1"}),
        (_square(1, 1), {}),
        (_square(1, 1), {}),
        (None, {"id": "no-geometry"}),
        (_square(2, 2), {"id": "src-1"}),
    ])
    ids = [v.feature_id for v in versions]
    assert ids[0] == "src-1" and ids[3] == "src-1~2"
    assert ids[1] == hashing.geometry_key(hashing.round_geometry(_square(1, 1)))
    assert ids[2] == ids[1] + "~2"
    assert len(versions) == 4


@pytest.mark.parametrize("name,model", [
    ("history-refs.json", "RefList"),
    ("history-ref-create.json", "RefCreate"),
    ("history-log.json", "CommitLog"),
    ("history-commit.json", "CommitInfo"),
    ("history-changes.json", "ChangeList"),
    ("history-commit-create.json", "CommitCreate"),
    ("history-commit-created.json", "CommitCreated"),
    ("history-compare.json", "Comparison"),
    ("history-state.json", "StateContents"),
    ("history-feature-history.json", "FeatureHistory"),
])
def test_contract_examples_match_the_models(name, model):
    getattr(api, model).model_validate_json((EXAMPLES / name).read_text(encoding="utf-8"))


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
    subprocess.run([sys.executable, "-m", "twin_api.init_db"], check=True, timeout=120)
    from twin_api.jobs import _engine

    engine = _engine()
    yield engine
    with engine.begin() as connection:  # cascades through the insert-only history tables
        connection.execute(text("DELETE FROM projects WHERE id LIKE :p"), {"p": PREFIX + "%"})


def _layer_file(tmp_path: Path, name: str, features: list[tuple[str, dict, dict]]) -> Path:
    path = tmp_path / f"{name}.geojson"
    path.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": geometry, "properties": {"id": fid, **props}}
        for fid, geometry, props in features
    ]}))
    return path


def _publish(engine, project_id: str, path: Path) -> int:
    from twin_api.workflow.store import publish_revision

    return publish_revision(engine, project_id, None, data_version="test", receipt_ids=["call-a"],
                            feature_layers=[("osm.buildings", "Buildings", ["call-a"], path)], numbers=[])


@pytest.fixture
def project(database, tmp_path):
    project_id = PREFIX + uuid.uuid4().hex[:8]
    with database.begin() as connection:
        connection.execute(text("INSERT INTO projects (id, name, status) VALUES (:id, 'History test', 'ready')"),
                           {"id": project_id})
    first = _layer_file(tmp_path, "r1", [
        ("b1", _square(0, 0), {"height_m": 10}),
        ("b2", _square(0.01, 0), {"height_m": 20}),
        ("b3", _square(0.02, 0), {"height_m": 30}),
    ])
    _publish(database, project_id, first)
    return project_id


def test_published_revisions_become_baseline_commits(database, project, tmp_path):
    with TestClient(app) as client:
        base = f"/api/v1/projects/{project}"
        refs = {r["name"]: r for r in client.get(f"{base}/refs").json()["refs"]}
        assert set(refs) == {"baseline", "baseline/r1"}
        assert refs["baseline"]["commit"] == refs["baseline/r1"]["commit"]

        state = client.get(f"{base}/state").json()
        # publish_revision always writes the boundary layer; this project has no boundary yet.
        assert [(l["key"], l["feature_count"]) for l in state["layers"]] == [("boundary", 0), ("osm.buildings", 3)]
        layer = client.get(f"{base}/state/layers/osm.buildings").json()
        assert [f["id"] for f in layer["features"]] == ["b1", "b2", "b3"]

        second = _layer_file(tmp_path, "r2", [
            ("b1", _square(0, 0), {"height_m": 10}),
            ("b2", _square(0.01, 0), {"height_m": 25}),
            ("b4", _square(0.03, 0), {"height_m": 5}),
        ])
        assert _publish(database, project, second) == 2
        log = client.get(f"{base}/commits", params={"ref": "baseline"}).json()["commits"]
        assert [c["message"] for c in log] == ["Import revision 2", "Import revision 1"]
        assert log[0]["parents"] == [log[1]["hash"]] and log[0]["revision"] == 2
        assert log[0]["change_count"] == 3 and log[0]["manual"] is False

        compared = client.get(f"{base}/compare", params={"base": "baseline/r1", "head": "baseline"}).json()
        assert compared["layers"] == [{"key": "osm.buildings", "layer": None, "added": 1, "modified": 1, "deleted": 1}]
        changes = client.get(f"{base}/commits/{log[0]['hash'][:12]}/changes", params={"geometry": True}).json()
        ops = {c["feature_id"]: c["op"] for c in changes["changes"]}
        assert ops == {"b2": "modify", "b3": "delete", "b4": "add"}
        b2 = next(c for c in changes["changes"] if c["feature_id"] == "b2")
        assert b2["old_feature"]["properties"]["height_m"] == 20 and b2["new_feature"]["properties"]["height_m"] == 25

        history = client.get(f"{base}/state/layers/osm.buildings/features/b2/history").json()
        assert [e["op"] for e in history["entries"]] == ["modify", "add"]

        # An import that changes nothing still writes a commit (decision 3).
        assert _publish(database, project, second) == 3
        head = client.get(f"{base}/commits/baseline").json()
        assert head["change_count"] == 0 and head["tree"] == log[0]["tree"]


def test_proposal_branch_commits_and_conflicts(database, project):
    with TestClient(app) as client:
        base = f"/api/v1/projects/{project}"
        author = {"kind": "agent", "name": "test-session"}
        created = client.post(f"{base}/refs", json={"name": "proposals/flood-park", "title": "Flood park",
                                                     "author": author})
        assert created.status_code == 201
        head = created.json()["commit"]
        assert client.post(f"{base}/refs", json={"name": "baseline/r9", "author": author}).status_code == 422
        assert client.post(f"{base}/refs", json={"name": "proposals/flood-park", "author": author}).status_code == 409

        layer = client.get(f"{base}/state/layers/osm.buildings", params={"ref": "proposals/flood-park"}).json()
        b1 = next(f for f in layer["features"] if f["id"] == "b1")
        assert client.get(f"{base}/compare", params={"base": head, "head": head}).json()["total"] == 0
        versions = client.get(f"{base}/commits/{head}/changes", params={"layer": "osm.buildings"}).json()
        b1_hash = next(c["new"] for c in versions["changes"] if c["feature_id"] == "b1")

        body = {"branch": "proposals/flood-park", "base": head, "message": "Raise b1, add a shelter",
                "author": author, "changes": [
                    {"op": "modify", "layer": "osm.buildings", "feature_id": "b1", "base_version": b1_hash,
                     "geometry": b1["geometry"], "properties": {**b1["properties"], "height_m": 12}},
                    {"op": "add", "layer": "plan.shelters", "layer_title": "Shelters",
                     "geometry": {"type": "Point", "coordinates": [0.005, 0.005]}, "properties": {"capacity": 400}},
                ]}
        made = client.post(f"{base}/commits", json=body)
        assert made.status_code == 201, made.text
        commit = made.json()["commit"]
        assert commit["parents"] == [head] and commit["manual"] is True and commit["change_count"] == 3
        assert len(made.json()["added_feature_ids"]) == 1

        stale = client.post(f"{base}/commits", json=body)
        assert stale.status_code == 409 and stale.json()["head"] == commit["hash"]
        wrong = {**body, "base": commit["hash"]}
        assert client.post(f"{base}/commits", json=wrong).status_code == 409  # b1 is at a newer version
        assert client.post(f"{base}/commits", json={**body, "branch": "baseline/r1"}).status_code == 422
        bad = {**wrong, "changes": [{"op": "add", "layer": "plan.shelters", "geometry": {"type": "Point"}}]}
        assert client.post(f"{base}/commits", json=bad).status_code == 422

        compared = client.get(f"{base}/compare", params={"head": "proposals/flood-park"}).json()
        layers = {d["key"]: d for d in compared["layers"]}
        assert layers["osm.buildings"]["modified"] == 1
        assert layers["plan.shelters"] == {"key": "plan.shelters", "layer": "add", "added": 1, "modified": 0,
                                           "deleted": 0}
        state = client.get(f"{base}/state", params={"ref": "proposals/flood-park"}).json()
        assert {l["key"]: l["feature_count"] for l in state["layers"]} == {"boundary": 0, "osm.buildings": 3,
                                                                                    "plan.shelters": 1}
        # baseline is untouched
        assert client.get(f"{base}/refs/baseline").json()["commit"] == head


def test_history_tables_are_insert_only(database, project):
    with pytest.raises(DBAPIError, match="insert-only"):
        with database.begin() as connection:
            connection.execute(text("UPDATE commits SET message = 'rewritten' WHERE project_id = :p"), {"p": project})
    with pytest.raises(DBAPIError, match="insert-only"):
        with database.begin() as connection:
            connection.execute(text("DELETE FROM feature_versions WHERE project_id = :p"), {"p": project})

    tmp = Path(os.environ.get("TMPDIR", "/tmp")) / f"{project}.geojson"
    tmp.write_text(json.dumps({"type": "FeatureCollection", "features": []}))
    _publish(database, project, tmp)  # a second commit to move the tag to
    with pytest.raises(DBAPIError, match="cannot move"):
        with database.begin() as connection:
            connection.execute(text(
                "UPDATE refs SET commit_hash = (SELECT commit_hash FROM refs WHERE project_id = :p AND name = 'baseline') "
                "WHERE project_id = :p AND name = 'baseline/r1'"), {"p": project})
