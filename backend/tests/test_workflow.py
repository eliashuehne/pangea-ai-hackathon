"""Project workflow: create, locate, import, read back through the API.

Runs the worker's job functions directly with the replay toolkit, so it needs a
disposable PostGIS database (TEST_DATABASE_URL) but no PangeAI login.
"""

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from twin_api.pangeai.toolkit import ReplayToolkit, ToolResult
from twin_api.workflow import recipe
from twin_api.workflow.run import call_step, call_until_done

VALENCIA_BBOX = [-0.4325512, 39.2784496, -0.2725205, 39.566609]
KARACHI_BBOX = [66.2862312, 24.4273517, 67.5827753, 25.676796]

# result.message of the Karachi export_grid refusal on the live app.
KARACHI_MESSAGE = ("1444 x 1392 cells with 31 bands is over 1,000,000 cells or 16,000,000 "
                   "across bands use a larger cell_m, a smaller area or fewer layers")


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


def test_wildfire_cell_m_caps_the_tile_count():
    # Karachi Division's bbox is about 18,000 km2; 20 m tiles would need ~83 calls.
    cell = recipe.wildfire_cell_m(KARACHI_BBOX)
    assert cell == 70
    tile_km2 = recipe.WILDFIRE_TILE_KM2 * (cell / recipe.WILDFIRE_CELL_M) ** 2
    tiles = recipe.wildfire_tiles(KARACHI_BBOX, tile_km2)
    assert len(tiles) == 7
    assert all(recipe.bbox_km2(t) <= tile_km2 + 0.5 for t in tiles)
    steps = [s for s in recipe.import_steps("x", KARACHI_BBOX) if s.key.startswith("grid.wildfire.")]
    assert len(steps) == 7
    assert all(s.args["cell_m"] == 70 and f"({cell} m)" in s.title for s in steps)


def test_wildfire_cell_m_keeps_small_bboxes_at_20m():
    assert recipe.wildfire_cell_m(VALENCIA_BBOX) == recipe.WILDFIRE_CELL_M == 20


def test_coarser_cell_m_fits_the_cell_and_band_limits():
    # Karachi: 100 m -> 200 m gives 722 x 696 = 502,512 cells, 15,577,872 across 31 bands.
    assert recipe.coarser_cell_m(100, KARACHI_MESSAGE) == 200


def test_coarser_cell_m_cell_limit_only():
    # One band never reaches the across-bands limit; the cell count alone asks for 150 m.
    message = "1200 x 1200 cells with 1 bands is over 1,000,000 cells or 16,000,000 across bands"
    assert recipe.coarser_cell_m(100, message) == 150


def test_coarser_cell_m_ignores_other_messages():
    assert recipe.coarser_cell_m(100, "the area does not intersect any usable cells") is None
    assert recipe.coarser_cell_m(100, None) is None


class Refusing:
    """A toolkit that refuses export_grid below cell_m 200 and finishes everything else."""

    name = "refusing"

    def __init__(self):
        self.calls = []

    async def call(self, tool, args, *, session):
        self.calls.append({"tool": tool, **args})
        if tool == "export_features" or args.get("layers") == ["mystery"]:
            return ToolResult(tool=tool, args=args, status="refused", call_id=None, data_version=None,
                              summary=None, payload=None, retry_after_s=None, message="no such layer")
        if tool == "export_grid" and args.get("cell_m", 0) < 200:
            return ToolResult(tool=tool, args=args, status="refused", call_id=None, data_version=None,
                              summary=None, payload=None, retry_after_s=None, message=KARACHI_MESSAGE)
        return ToolResult(tool=tool, args=args, status="finished", call_id="c" * 16,
                          data_version=None, summary="ok", payload={}, retry_after_s=None, message=None)

    async def aclose(self):
        pass


def test_call_step_retries_a_too_large_grid_coarser():
    step = recipe.Step("grid.hazards", "Hazard grid (100 m)", "export_grid",
                       {"area": {}, "layers": ["population"], "cell_m": 100}, required=True)
    retries = []
    toolkit = Refusing()
    result = asyncio.run(call_step(toolkit, step, session="t",
                                   on_retry=lambda r, old, new: retries.append((old, new))))
    assert result.finished
    assert [c["cell_m"] for c in toolkit.calls] == [100, 200]
    assert retries == [(100, 200)]


def test_call_step_does_not_retry_other_failures():
    toolkit = Refusing()
    features = recipe.Step("features.buildings", "Buildings", "export_features", {"area": {}, "kind": "buildings"})
    refused = asyncio.run(call_step(toolkit, features, session="t"))
    assert refused.status == "refused" and len(toolkit.calls) == 1

    unknown = recipe.Step("grid.x", "X grid (100 m)", "export_grid",
                          {"area": {}, "layers": ["mystery"], "cell_m": 100})
    refused = asyncio.run(call_step(toolkit, unknown, session="t"))
    assert refused.status == "refused" and len(toolkit.calls) == 2


def test_result_from_entry_keeps_extras():
    from twin_api.pangeai.toolkit import result_from_entry

    entry = {
        "tool": "export_features", "args": {"area": {}, "kind": "buildings"}, "status": "error",
        "response": {"code": "area_too_large", "message": "the area is 5,840 km2",
                     "extras": {"area_km2": 5839.9, "children": [{"shapes_ref": "c1"}, {"shapes_ref": "c2"}]}},
    }
    result = result_from_entry(entry, Path("/tmp"))
    assert result.status == "refused"
    assert result.extras["children"] == [{"shapes_ref": "c1"}, {"shapes_ref": "c2"}]
    assert result.call_ids == []


def _geojson(tmp_path: Path, call_id: str, count: int) -> ToolResult:
    path = tmp_path / f"{call_id}.geojson"
    path.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [i, 0]}, "properties": {}}
        for i in range(count)
    ]}))
    return ToolResult(tool="export_features", args={}, status="finished", call_id=call_id,
                      data_version="2026-12-06a", summary=f"{count} features", payload=None,
                      retry_after_s=None, message=None, files=[path])


def _refusal(args, children):
    return ToolResult(tool="export_features", args=args, status="refused", call_id=None,
                      data_version=None, summary=None, payload=None, retry_after_s=None,
                      message="the area is over 2,500 km2", extras={"children": children})


class Splitting:
    """Refuses the root area with two children; the second child refuses again with
    two grandchildren; the leaves finish with small GeoJSON files."""

    name = "splitting"

    def __init__(self, tmp_path):
        self.tmp_path = tmp_path
        self.areas = []

    async def call(self, tool, args, *, session):
        area = args["area"]
        self.areas.append(area)
        if area == {"shapes_ref": "root"}:
            return _refusal(args, [{"shapes_ref": "a"}, {"shapes_ref": "b"}])
        if area == {"shapes_ref": "b"}:
            return _refusal(args, [{"shapes_ref": "b1"}, {"shapes_ref": "b2"}])
        counts = {"a": 2, "b1": 1, "b2": 3}
        return _geojson(self.tmp_path, f"cid-{area['shapes_ref']}", counts[area["shapes_ref"]])

    async def aclose(self):
        pass


def test_call_step_splits_a_too_large_features_export(tmp_path):
    toolkit = Splitting(tmp_path)
    exported = []
    step = recipe.Step("features.buildings", "Buildings", "export_features",
                       {"area": {"shapes_ref": "root"}, "kind": "buildings"}, required=True)
    result = asyncio.run(call_step(
        toolkit, step, session="t",
        on_part=lambda r, done, label: exported.append((r.call_id, done, label))))

    assert result.finished and result.summary == "3 parts, 6 features"
    merged = json.loads(result.files[0].read_text())
    assert len(merged["features"]) == 6
    assert result.call_ids == ["cid-a", "cid-b1", "cid-b2"]
    assert [e[:2] for e in exported] == [("cid-a", 1), ("cid-b1", 2), ("cid-b2", 3)]
    assert [e[2] for e in exported] == ["part 1", "part 2.1", "part 2.2"]


def test_call_step_gives_up_past_the_split_depth(tmp_path):
    class Endless:
        name = "endless"

        async def call(self, tool, args, *, session):
            return _refusal(args, [{"shapes_ref": "x"}])

        async def aclose(self):
            pass

    step = recipe.Step("features.buildings", "Buildings", "export_features",
                       {"area": {"shapes_ref": "root"}, "kind": "buildings"}, required=True)
    result = asyncio.run(call_step(Endless(), step, session="t"))
    assert not result.finished and "part 1.1.1" in result.message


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
    monkeypatch.setenv("OPENDATA_MODE", "replay")
    monkeypatch.delenv("TWIN_DATA_SOURCE", raising=False)
    subprocess.run([sys.executable, "-m", "twin_api.init_db"], check=True, timeout=180)
    return url


class FakeTrees:
    """An open-data adapter that returns two trees, one number and one receipt."""

    key, title, replaces = "fake", "Fake trees", ()

    def run(self, ctx):
        import json

        from twin_api.opendata import AdapterResult, LayerOut, SourceReceipt
        from twin_api.opendata.base import source_number

        receipt = SourceReceipt(call_id="src_00000000000000aa", source="osm-overpass", tool="overpass",
                                args={"method": "POST", "url": "https://overpass.example"}, status="finished",
                                http_status=200, sha256="0" * 64, bytes=2, license="ODbL-1.0",
                                attribution="(c) OpenStreetMap contributors", summary="2 trees",
                                ts_utc="2026-12-06T00:00:00Z", files=[])
        ctx.workdir.mkdir(parents=True, exist_ok=True)
        path = ctx.workdir / "osm.trees.geojson"
        path.write_text(json.dumps({"type": "FeatureCollection", "features": [
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-0.3763, 39.4699]}, "properties": {}},
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-0.3770, 39.4702]}, "properties": {}},
        ]}))
        return AdapterResult(
            layers=[LayerOut("osm.trees", "Trees (OpenStreetMap)", [receipt.call_id], path)],
            numbers=[source_number(ctx.project_id, "osm.trees.count", 2, "trees", "Trees mapped.",
                                   [receipt], "count")],
            receipts=[receipt])


def test_create_locate_import_and_read(database, monkeypatch):
    from twin_api.opendata import registry

    monkeypatch.setattr(registry, "ADAPTERS", [FakeTrees()])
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

        # Open data, 3D city and analysis of the same import (workflow.pipeline).
        assert layers["osm.trees"]["receipt_ids"] == ["src_00000000000000aa"]
        trees = numbers[f"{project_id}.osm.trees.count"]
        assert trees["value"] == 2 and trees["source"]["kind"] == "open_data"
        assert any(k.startswith(f"{project_id}.analysis.exposure.") for k in numbers)
        assert "analysis.buildings_at_risk" in layers
        meta = client.get(f"/api/v1/projects/{project_id}/city/meta").json()
        assert meta["project"] == project_id and meta["parts"]["buildings"]["count"] > 40000
        assert "src_00000000000000aa" in meta["parts"]["trees"]["receipt_ids"]
        with _engine().connect() as connection:
            from sqlalchemy import text as sql

            source = connection.scalar(sql("SELECT source FROM receipts WHERE project_id = :p AND call_id = :c"),
                                       {"p": project_id, "c": "src_00000000000000aa"})
        assert source == "osm-overpass"

    from sqlalchemy import text

    with _engine().begin() as connection:  # cascades to jobs, revisions, features, receipts
        connection.execute(text("DELETE FROM projects WHERE id = :id"), {"id": project_id})
        connection.execute(text("DELETE FROM procrastinate_jobs"))


class SplitBuildings:
    """Replays every call except the buildings root export, which is refused with two
    children; each child finishes with a copy of the replayed buildings file."""

    name = "split-buildings"

    def __init__(self, inner, tmp_path):
        self.inner = inner
        self.tmp_path = tmp_path

    async def call(self, tool, args, *, session):
        if tool == "export_features" and args.get("kind") == "buildings":
            area = args["area"]
            if area == {"shapes_ref": "e39384d8b7900f24"}:
                return _refusal(args, [{"shapes_ref": "pa"}, {"shapes_ref": "pb"}])
            real = await self.inner.call(
                tool, {**args, "area": {"shapes_ref": "e39384d8b7900f24"}}, session=session)
            part_file = self.tmp_path / f"{area['shapes_ref']}.geojson"
            part_file.write_bytes(real.files[0].read_bytes())
            return ToolResult(tool=tool, args=args, status="finished",
                              call_id=f"{'pa' if area['shapes_ref'] == 'pa' else 'pb'}rt000000000000",
                              data_version=real.data_version, summary=real.summary,
                              payload=real.payload, retry_after_s=None, message=None,
                              files=[part_file])
        return await self.inner.call(tool, args, session=session)

    async def aclose(self):
        pass


def test_import_follows_area_splits(database, tmp_path, monkeypatch):
    from twin_api.opendata import registry

    monkeypatch.setattr(registry, "ADAPTERS", [])
    from twin_api.jobs import _engine
    from twin_api.main import app
    from twin_api.workflow.run import import_city, locate

    with TestClient(app) as client:
        created = client.post("/api/v1/projects", json={
            "name": "Split test", "city": {"name": "Valencia", "country": "Spain", "admin_level": 8}})
        project = created.json()
        project_id, job_id = project["id"], project["latest_job"]["id"]
        asyncio.run(locate(_engine(), project_id, job_id, ReplayToolkit()))
        started = client.post(f"/api/v1/projects/{project_id}/imports")
        job_id = started.json()["latest_job"]["id"]

        asyncio.run(import_city(_engine(), project_id, job_id, SplitBuildings(ReplayToolkit(), tmp_path)))

        ready = client.get(f"/api/v1/projects/{project_id}").json()
        assert ready["status"] == "ready", ready["message"]
        layers = {layer["key"]: layer for layer in client.get(f"/api/v1/projects/{project_id}/layers").json()["layers"]}
        assert layers["osm.buildings"]["receipt_ids"] == ["part000000000000", "pbrt000000000000"]
        receipts = {r["call_id"] for r in client.get(f"/api/v1/projects/{project_id}/receipts").json()["receipts"]}
        assert {"part000000000000", "pbrt000000000000"} <= receipts

    from sqlalchemy import text

    with _engine().begin() as connection:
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


def test_publish_revision_stores_comparisons(database):
    from sqlalchemy import insert, select, text

    from twin_api.db import projects, revision_comparisons
    from twin_api.jobs import _engine
    from twin_api.workflow import store

    engine = _engine()
    with engine.begin() as connection:
        connection.execute(insert(projects).values(id="agreement-test", name="Agreement test"))
        job_id = store.create_job(connection, "agreement-test", "import")
    entry = json.loads(
        (Path(__file__).resolve().parents[2] / "contracts/examples/comparison.json").read_text())
    revision = store.publish_revision(
        engine, "agreement-test", job_id, data_version=None, receipt_ids=[],
        feature_layers=[], numbers=[], comparisons=[entry])
    assert revision == 1
    with engine.connect() as connection:
        rows = connection.execute(
            select(revision_comparisons.c.key, revision_comparisons.c.entry)
            .where(revision_comparisons.c.project_id == "agreement-test")).all()
    assert [(r.key, r.entry["verdict"]) for r in rows] == [("elevation.pangeai_lidar", "partial")]
    from twin_api.agreement.models import Comparison
    from twin_api.sources import PostGISSource

    assert PostGISSource(engine).comparisons("agreement-test") == [Comparison.model_validate(entry)]
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM projects WHERE id = 'agreement-test'"))
        connection.execute(text("DELETE FROM procrastinate_jobs"))


def test_publish_queues_smart_planning_once_per_city(database):
    from sqlalchemy import insert, select, text, update

    from twin_api.db import project_jobs, projects
    from twin_api.jobs import PLANNER, _engine
    from twin_api.planner.runner import get_planner_run, start_planner_run
    from twin_api.workflow import store

    engine = _engine()
    project_id = "auto-smart-test"
    with engine.begin() as connection:
        connection.execute(insert(projects).values(id=project_id, name="Auto Smart test"))

    def publish():
        with engine.begin() as connection:
            import_id = store.create_job(connection, project_id, "import")
            connection.execute(update(project_jobs).where(project_jobs.c.id == import_id).values(state="running"))
        return store.publish_revision(
            engine, project_id, import_id, data_version=None, receipt_ids=[],
            feature_layers=[], numbers=[], import_progress={"completed": 3, "total": 3},
        )

    try:
        assert publish() == 1
        run = get_planner_run(engine, project_id)
        assert run is not None
        assert (run.mode, run.status, run.raw) == ("smart", "queued", {"background": True})
        assert start_planner_run(engine, project_id, mode="smart").id == run.id
        with engine.begin() as connection:
            job = connection.execute(select(project_jobs).where(project_jobs.c.id == run.id)).one()
            task = connection.execute(
                text("SELECT task_name, args FROM procrastinate_jobs WHERE id = :id"), {"id": job.queue_job_id}
            ).one()
            assert job.revision == 1
            assert task.task_name == PLANNER
            assert task.args == {"project_id": project_id, "job_id": run.id}
            connection.execute(update(project_jobs).where(project_jobs.c.id == run.id).values(state="succeeded"))
        assert publish() == 2
        assert get_planner_run(engine, project_id).id == run.id
    finally:
        with engine.begin() as connection:
            connection.execute(text("DELETE FROM projects WHERE id = :id"), {"id": project_id})
            connection.execute(
                text("DELETE FROM procrastinate_jobs WHERE args->>'project_id' = :id"), {"id": project_id}
            )


def _geojson_file(tmp_path, name, n_features):
    path = tmp_path / f"{name}.geojson"
    path.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature",
         "geometry": {"type": "Point", "coordinates": [-0.3763 + i * 0.001, 39.4699]},
         "properties": {"id": f"{name}-{i}"}}
        for i in range(n_features)
    ]}))
    return path


def test_publish_keeps_what_the_new_import_lacks(database, tmp_path):
    """A second import keeps the previous revision's layers, numbers, assets and parts."""
    from sqlalchemy import insert, text

    from twin_api.db import projects
    from twin_api.jobs import _engine
    from twin_api.workflow import store

    engine = _engine()
    try:
        with engine.begin() as connection:
            connection.execute(insert(projects).values(id="carry-test", name="Carry test"))
            job_id = store.create_job(connection, "carry-test", "import")
        _publish_twice(engine, "carry-test", job_id, tmp_path)
    finally:
        with engine.begin() as connection:
            connection.execute(text("DELETE FROM projects WHERE id = 'carry-test'"))
            connection.execute(text("DELETE FROM procrastinate_jobs"))


def _publish_twice(engine, project_id, job_id, tmp_path):
    from sqlalchemy import text

    from twin_api.workflow import store

    layer_a = _geojson_file(tmp_path, "a", 2)
    layer_b = _geojson_file(tmp_path, "b", 3)
    comparison = json.loads(
        (Path(__file__).resolve().parents[2] / "contracts/examples/comparison.json").read_text())
    store.publish_revision(
        engine, project_id, job_id, data_version=None, receipt_ids=[],
        feature_layers=[("a", "Layer A", ["call-a"], layer_a), ("b", "Layer B", ["call-b"], layer_b)],
        numbers=[{"id": "n1", "value": 1}, {"id": "n2", "value": 2}],
        assets=[{"key": "g", "kind": "grid", "title": "Grid g", "storage_key": "sha:g",
                 "media_type": "image/tiff", "bytes": 10, "sha256": "0" * 64, "receipt_ids": [],
                 "meta": {}}],
        city_parts={"p": b"part-bytes"},
        comparisons=[comparison],
    )

    layer_a_v2 = _geojson_file(tmp_path, "a2", 4)
    revision = store.publish_revision(
        engine, project_id, job_id, data_version=None, receipt_ids=[],
        feature_layers=[("a", "Layer A", ["call-a2"], layer_a_v2)],
        numbers=[{"id": "n1", "value": 99}],
    )
    assert revision == 2

    with engine.connect() as connection:
        where = {"p": project_id, "r": 2}
        layers = dict(connection.execute(text(
            "SELECT key, feature_count FROM revision_layers WHERE project_id=:p AND revision=:r"),
            where).all())
        assert layers == {"boundary": 1, "a": 4, "b": 3}
        feature_counts = dict(connection.execute(text(
            "SELECT layer, count(*) FROM features WHERE project_id=:p AND revision=:r "
            "GROUP BY layer"), where).all())
        # The project has no boundary geometry, so the boundary layer has no feature rows.
        assert feature_counts == {"a": 4, "b": 3}
        numbers = dict(connection.execute(text(
            "SELECT id, entry FROM revision_numbers WHERE project_id=:p AND revision=:r"),
            where).all())
        assert numbers["n1"]["value"] == 99 and numbers["n2"]["value"] == 2
        assets = connection.scalars(text(
            "SELECT key FROM revision_assets WHERE project_id=:p AND revision=:r"), where).all()
        assert assets == ["g"]
        parts = dict(connection.execute(text(
            "SELECT part, body FROM revision_city_parts WHERE project_id=:p AND revision=:r"),
            where).all())
        assert bytes(parts["p"]) == b"part-bytes"
        comparisons = connection.scalars(text(
            "SELECT key FROM revision_comparisons WHERE project_id=:p AND revision=:r"),
            where).all()
        assert comparisons == []

        # The baseline commit of revision 2 describes the carried state.
        from twin_api.history import query

        commit = query.resolve(connection, project_id, "baseline/r2")
        state = query.state_contents(connection, project_id, commit)
        assert {l["key"] for l in state["layers"]} == {"boundary", "a", "b"}
        assert {g["key"] for g in state["grids"]} == {"g"}


def test_first_publish_carries_nothing(database, tmp_path):
    """Without a previous revision, publish behaves as before."""
    from sqlalchemy import insert, text

    from twin_api.db import projects
    from twin_api.jobs import _engine
    from twin_api.workflow import store

    engine = _engine()
    try:
        with engine.begin() as connection:
            connection.execute(insert(projects).values(id="carry-first", name="First publish"))
            job_id = store.create_job(connection, "carry-first", "import")
        revision = store.publish_revision(
            engine, "carry-first", job_id, data_version=None, receipt_ids=[],
            feature_layers=[], numbers=[])
        assert revision == 1
    finally:
        with engine.begin() as connection:
            connection.execute(text("DELETE FROM projects WHERE id = 'carry-first'"))
            connection.execute(text("DELETE FROM procrastinate_jobs"))
