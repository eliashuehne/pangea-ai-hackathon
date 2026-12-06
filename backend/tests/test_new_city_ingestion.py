import asyncio

import pytest

from twin_api.workflow import discovery, ingestion, recipe


@pytest.mark.parametrize(
    ("country", "catalogue"),
    [("ES", "Spain’s national geographic portal"), ("US", "Data.gov"), ("PK", "ArcGIS Open Data")],
)
def test_catalogue_priority_and_geography(country, catalogue):
    steps = recipe.import_steps("boundary", [-1, 39, 0, 40])
    rows = discovery.checklist(steps, {"population"}, country)
    by_key = {row.id: row for row in rows}
    assert len(rows) >= 100
    assert by_key["population"].source == "PangeAI"
    assert by_key["power-lines"].source == "PangeAI"
    assert by_key["zoning"].status == "unavailable"
    assert by_key["bus-routes"].source == "OpenStreetMap via Overpass"  # any city, not a catalogue guess
    assert catalogue in [name for name, _ in discovery.catalogue_hints(country)]


def test_graph_runs_all_stages_in_order():
    seen = []

    async def discover():
        seen.append("discover")

    async def fetch():
        seen.append("download")

    async def publish():
        seen.append("import")
        return 8

    assert asyncio.run(ingestion.run_graph(discover, fetch, publish)) == 8
    assert seen == ["discover", "download", "import"]


def test_search_prioritizes_pangeai_and_preserves_the_catalogue_link():
    import httpx

    rows = discovery.checklist(recipe.import_steps("ref", [-1, 39, 0, 40]), {"population"}, "ES")

    async def run():
        def handler(request):
            if request.url.host == "data.europa.eu":
                return httpx.Response(200, json={"result": {"results": [
                    {"id": "cycleways-belgium", "country": {"id": "be"}, "title": {"en": "Cycleways"}},
                    {"id": "valencia-parcels", "country": {"id": "es"}, "title": {"es": "Parcelas catastrales de Valencia"}},
                ]}})
            assert request.url.host == "www.arcgis.com"
            assert request.url.params["bbox"] == "-1.0,39.0,0.0,40.0"
            return httpx.Response(200, json={"results": [
                {"id": "a" * 32, "title": "Valencia Zoning", "owner": "City",
                 "extent": [[-0.5, 39.4], [-0.3, 39.6]]},
                {"id": "c" * 32, "title": "Centennial Zoning", "owner": "msimmons@centennialco.gov_Centennial",
                 "extent": [[-104.9, 39.5], [-104.7, 39.7]]},
                {"id": "d" * 32, "title": "Zoning of the United States", "owner": "Esri",
                 "extent": [[-125.0, 24.0], [-66.0, 49.0]]},
                {"id": "b" * 32, "title": "Valencia Population", "owner": "City",
                 "extent": [[-0.5, 39.4], [-0.3, 39.6]]},
            ]})
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await discovery.search("Valencia", "ES", [-1, 39, 0, 40], rows, client=client)

    found = asyncio.run(run())
    assert set(found) == {"zoning", "land-parcels"}
    assert found["land-parcels"].source == "European Data Portal"
    assert found["zoning"].status == "candidate"
    assert found["zoning"].source == "ArcGIS Online: Valencia Zoning"
    assert found["zoning"].url == "https://www.arcgis.com/home/item.html?id=" + "a" * 32


@pytest.mark.parametrize("valid_host", [True, False])
def test_download_discovers_licensed_city_vector(tmp_path, valid_host):
    from twin_api.opendata import Context
    from twin_api.opendata.fetch import Fetcher
    from twin_api.workflow import public_vectors

    service = ("https://services3.arcgis.com" if valid_host else "https://unrecognized.example") + (
        "/org/arcgis/rest/services/Storm_Drains/FeatureServer/0")
    calls = []

    class FakeFetcher(Fetcher):
        def _http(self, source, method, url, params, body, headers):
            import json

            calls.append(url)
            if "/content/items/" in url:
                response = {"access": "public", "type": "Feature Service", "url": service,
                            "licenseInfo": "https://creativecommons.org/licenses/by/4.0/",
                            "title": "Municipal Storm Drains", "accessInformation": "City water office"}
            elif params.get("returnCountOnly") == "true":
                response = {"count": 1}
            else:
                assert params["outSR"] == 4326
                response = {"type": "FeatureCollection", "features": [
                    {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-.5, 39.5]}, "properties": {}}
                ]}
            return json.dumps(response).encode()

    fetcher = FakeFetcher(tmp_path, mode="live", replay_root=None)
    boundary = {"type": "Polygon", "coordinates": [[[-1,39],[0,39],[0,40],[-1,40],[-1,39]]]}
    ctx = Context("city", "City", [-1, 39, 0, 40], boundary, fetcher, tmp_path)
    dataset = next(row for row in discovery.checklist([], set(), "ES") if row.id == "storm-drains")
    dataset.status = "candidate"
    dataset.url = "https://www.arcgis.com/home/item.html?id=" + "a" * 32
    result = public_vectors.download(dataset, ctx)
    if valid_host:
        assert result.layers[0].key == "public.storm-drains"
        assert result.receipts[-1].license == "CC-BY-4.0"
        assert len(calls) == 3
    else:
        assert not result.layers and len(calls) == 1


def test_redelivered_completed_import_does_not_publish_again():
    import os
    from uuid import uuid4

    from sqlalchemy import delete, insert, select

    from twin_api.db import create_database_engine, project_jobs, projects
    from twin_api.workflow import run, store

    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("set TEST_DATABASE_URL to a disposable PostGIS database")
    engine = create_database_engine(url)
    project_id = "repeat-import-" + uuid4().hex
    try:
        with engine.begin() as connection:
            connection.execute(insert(projects).values(
                id=project_id, name="Repeated job", status="ready", boundary_ref="ref",
                place={"bbox": [-1, 39, 0, 40]},
            ))
            job_id = store.create_job(connection, project_id, "import")
        store.update_job(engine, job_id, state="succeeded")
        asyncio.run(run.import_city(engine, project_id, job_id, object()))
        with engine.connect() as connection:
            assert connection.scalar(select(project_jobs.c.state).where(project_jobs.c.id == job_id)) == "succeeded"
    finally:
        with engine.begin() as connection:
            connection.execute(delete(projects).where(projects.c.id == project_id))
        engine.dispose()


def test_karachi_import_uses_its_own_boundary_and_reports_missing_sources(monkeypatch, tmp_path):
    import json
    import os
    from uuid import uuid4

    import numpy as np
    from fastapi.testclient import TestClient
    from sqlalchemy import delete, insert

    from twin_api.db import create_database_engine, projects
    from twin_api.grid import write_geotiff
    from twin_api.main import app
    from twin_api.opendata import registry
    from twin_api.pangeai.toolkit import ReplayToolkit, ToolResult
    from twin_api.workflow import run, store

    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("set TEST_DATABASE_URL to a disposable PostGIS database")
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("TWIN_DATA_SOURCE", "postgis")
    monkeypatch.setattr(registry, "ADAPTERS", [])
    engine = create_database_engine(url)
    project_id = "karachi-import-" + uuid4().hex
    buildings = tmp_path / "buildings.geojson"
    bounds = [[67.03, 24.89], [67.031, 24.89], [67.031, 24.891], [67.03, 24.89]]
    buildings.write_text(json.dumps({"type": "FeatureCollection", "features": [{
        "type": "Feature", "geometry": {"type": "Polygon", "coordinates": [bounds]}, "properties": {},
    }]}))
    grid = tmp_path / "karachi-grid.tif"
    write_geotiff(grid, np.ones((3, 3, len(recipe.HAZARD_GRID)), np.float32), recipe.HAZARD_GRID,
                  67.028, 24.892, 0.001)

    class KarachiToolkit(ReplayToolkit):
        async def call(self, tool, args, *, session):
            if tool == "export_grid" and args.get("layers") == recipe.HAZARD_GRID:
                payload = {"width": 3, "height": 3, "cell_m": 100,
                           "bands": [{"layer": name} for name in recipe.HAZARD_GRID]}
                return ToolResult(tool, args, "finished", "feed000000000001", "fixture", None, payload,
                                  None, None, [grid])
            if tool == "export_features" and args.get("kind") == "buildings":
                assert args["area"] == {"shapes_ref": "87004ad874975264"}
                return ToolResult(tool, args, "finished", "feed000000000002", "fixture", None, {},
                                  None, None, [buildings])
            if tool in {"find_place", "check_city", "list_layers"}:
                return await super().call(tool, args, session=session)
            return ToolResult(tool, args, "error", None, None, None, None, None, "No recorded export")

    try:
        with engine.begin() as connection:
            connection.execute(insert(projects).values(
                id=project_id, name="Karachi test", status="locating",
                query={"name": "Karachi", "country": "Pakistan"},
            ))
            locate_job = store.create_job(connection, project_id, "locate")
        toolkit = KarachiToolkit()
        asyncio.run(run.locate(engine, project_id, locate_job, toolkit))
        with TestClient(app) as client:
            located = client.get(f"/api/v1/projects/{project_id}").json()
            assert located["status"] == "located"
            assert located["boundary_preview"]["type"] in {"Polygon", "MultiPolygon"}

            with engine.begin() as connection:
                import_job = store.create_job(connection, project_id, "import")
            store.update_project(engine, project_id, status="importing")
            asyncio.run(run.import_city(engine, project_id, import_job, toolkit))

            ready = client.get(f"/api/v1/projects/{project_id}").json()
            assert ready["status"] == "ready", ready["message"]
            assert ready["revision"] == ready["latest_job"]["revision"] == 1
            assert ready["latest_job"]["state"] == "succeeded"
            status = ready["latest_job"]["import_progress"]
            assert status["phase"] == "complete"
            rows = {row["id"]: row for row in status["datasets"]}
            assert rows["population"]["status"] == "imported"
            assert rows["housing-footprints"]["receipt_ids"] == ["feed000000000002"]
            assert rows["power-lines"]["status"] == "skipped"
            assert rows["storm-drains"]["status"] == "skipped"  # OSM was chosen but gave nothing here
            assert rows["storm-drains"]["source"] == "OpenStreetMap via Overpass"
            assert rows["zoning"]["status"] == "unavailable"
            assert client.get(f"/api/v1/projects/{project_id}/city/meta").json()["project"] == project_id
    finally:
        with engine.begin() as connection:
            connection.execute(delete(projects).where(projects.c.id == project_id))
        engine.dispose()


def test_line_preview_is_bounded_and_accepts_an_incomplete_prefix(tmp_path):
    from twin_api.workflow import import_status

    path = tmp_path / "roads.geojson"
    path.write_text('{"features":[{"geometry":{"type":"LineString","coordinates":[[67,24],[67.1,24.1]]}},'
                    '{"geometry":{"type":"Polygon","coordinates":[]}},{"geometry":')
    assert import_status.read_line_preview(path) == [[(67, 24), (67.1, 24.1)]]
