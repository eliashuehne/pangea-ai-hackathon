"""Data inventory: what a project's revision holds, grouped by topic."""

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
