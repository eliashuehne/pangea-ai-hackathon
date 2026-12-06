"""Data inventory: what a project's revision holds, grouped by topic."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from twin_api.inventory import CATALOGUE, TOPICS, Inventory

EXAMPLE = Path(__file__).resolve().parents[2] / "contracts/examples/project-inventory.json"


def test_contract_example_matches_the_model():
    Inventory.model_validate_json(EXAMPLE.read_text(encoding="utf-8"))


def test_every_catalogue_entry_has_a_topic():
    keys = {key for key, _ in TOPICS}
    assert all(entry.topic in keys for entry in CATALOGUE)
    assert len({(e.topic, e.key) for e in CATALOGUE}) == len(CATALOGUE)


def test_fixture_inventory(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("TWIN_DATA_SOURCE", "fixture")
    from twin_api.main import app

    with TestClient(app) as client:
        assert client.get("/api/v1/projects/nowhere/inventory").status_code == 404
        body = client.get("/api/v1/projects/valencia/inventory").json()
    items = {i["key"]: i for t in body["topics"] for i in t["items"]}
    assert items["housing_plan"]["status"] == "available"
    assert items["city_buildings"]["status"] == "available"


def test_postgis_inventory_after_seed(monkeypatch):
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("set TEST_DATABASE_URL to a disposable PostGIS database")
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.delenv("TWIN_DATA_SOURCE", raising=False)
    subprocess.run([sys.executable, "-m", "twin_api.init_db"], check=True, timeout=120)
    from twin_api.main import app

    with TestClient(app) as client:
        body = client.get("/api/v1/projects/valencia/inventory").json()
    assert body["source"] == "postgis" and body["revision"] == 1
    items = {i["key"]: i for t in body["topics"] for i in t["items"]}
    river = items["flood_river"]
    assert river["status"] == "available"
    assert "83,230 residents" in river["summary"]
    assert any("9924905561477caa" in s["call_ids"] for s in river["sources"])
    assert "43,969 features in osm.buildings" in items["footprints"]["details"]
    assert items["satellite"]["status"] == "missing"


def test_open_data_layers_and_numbers_name_their_provider():
    from twin_api.inventory import CATALOGUE, Evidence, _item
    from twin_api.sources import NumberEntry

    ev = Evidence()
    ev.layers["osm.transit_stops"] = {"title": "Stops", "receipts": ["src_abc"], "count": 12}
    ev.providers["src_abc"] = {"source": "overpass", "license": "ODbL-1.0", "attribution": "OpenStreetMap contributors"}
    ev.numbers = [NumberEntry(id="valencia.osm.transit_stops.count", value=12, unit="stops", text="",
                              verified=True, call_id="src_abc", source={"kind": "open_data"})]
    item = _item(next(e for e in CATALOGUE if e.key == "transit"), ev)
    assert item.status == "available"
    open_data = next(s for s in item.sources if s.label == "Open data: overpass")
    assert open_data.kind == "open_data" and open_data.license == "ODbL-1.0"
    assert any(s.label == "Register numbers (open_data)" for s in item.sources)
    assert not any(s.kind == "osm" for s in item.sources)


def test_sentinel_image_is_not_counted_as_aerial_photo():
    from twin_api.inventory import CATALOGUE, Evidence, _item

    ev = Evidence(city={"ortho/sentinel2.png": 1000})
    by_key = {e.key: e for e in CATALOGUE}
    assert _item(by_key["satellite"], ev).status == "available"
    assert _item(by_key["aerial"], ev).status == "missing"


def test_scene_search_receipt_does_not_make_satellite_image_available():
    from twin_api.inventory import CATALOGUE, Evidence, _item

    entry = next(e for e in CATALOGUE if e.key == "satellite")
    evidence = Evidence(receipts={"find_scenes": ["satellite-search"]})
    missing = _item(entry, evidence)
    assert missing.status == "missing"
    assert missing.summary == "No Sentinel-2 image is stored for this revision."
    assert missing.sources[0].call_ids == ["satellite-search"]

    evidence.city["ortho/sentinel2.png"] = 1000
    cached = _item(entry, evidence)
    assert cached.status == "available"
    assert cached.bytes == 1000
    assert any("satellite-search" in source.call_ids for source in cached.sources)


class _FakeSource:
    name = "fixture"

    def __init__(self, comparisons):
        self._comparisons = comparisons

    def list_layers(self, project_id):
        return []

    def list_assets(self, project_id):
        return []

    def list_numbers(self, project_id):
        return []

    def get_city(self, project_id, part):
        return None

    def comparisons(self, project_id):
        return self._comparisons


def test_inventory_attaches_comparisons_to_their_item():
    from twin_api.agreement.models import Comparison
    from twin_api.inventory import build

    comparison = Comparison.model_validate(json.loads(
        (EXAMPLE.parent / "comparison.json").read_text()))
    inventory = build(_FakeSource([comparison]), "valencia")
    items = {i.key: i for t in inventory.topics for i in t.items}
    assert [c.key for c in items["elevation"].comparisons] == ["elevation.pangeai_lidar"]
    assert items["population"].comparisons == []


def test_fixture_inventory_has_no_comparisons(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("TWIN_DATA_SOURCE", "fixture")
    from twin_api.main import app

    with TestClient(app) as client:
        body = client.get("/api/v1/projects/valencia/inventory").json()
    items = [i for t in body["topics"] for i in t["items"]]
    assert items and all(i["comparisons"] == [] for i in items)


def test_inventory_lists_the_checklist_categories():
    from twin_api.city_datasets import DISCOVERY_CATEGORIES
    from twin_api.inventory import CATEGORIES

    assert [c.title for c in CATEGORIES] == list(DISCOVERY_CATEGORIES)
    assert all(len(c.dataset_ids) == len(c.dataset_titles) for c in CATEGORIES)
