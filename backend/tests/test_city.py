import base64
import json

import pytest
from fastapi.testclient import TestClient

from twin_api.city.models import CITY_PARTS, MODELS
from twin_api.paths import REPO_ROOT


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("TWIN_DATA_SOURCE", "fixture")
    monkeypatch.delenv("TWIN_FIXTURE_ROOT", raising=False)
    from twin_api.main import app

    with TestClient(app) as test_client:
        yield test_client


@pytest.mark.parametrize("part", CITY_PARTS)
def test_contract_examples_match_the_models(part):
    example = json.loads((REPO_ROOT / f"contracts/examples/city-{part}.json").read_text())
    MODELS[part].model_validate(example)


@pytest.mark.parametrize("part", CITY_PARTS)
def test_city_parts_are_served_and_valid(client, part):
    response = client.get(f"/api/v1/projects/valencia/city/{part}")
    assert response.status_code == 200
    MODELS[part].model_validate(response.json())


def test_city_receipts_are_in_the_call_log(client):
    logged = {
        json.loads(line).get("call_id")
        for line in (REPO_ROOT / "data/calllog.jsonl").read_text().splitlines()
        if line.strip()
    }
    meta = client.get("/api/v1/projects/valencia/city/meta").json()
    for part in meta["parts"].values():
        assert part["receipt_ids"]
        assert set(part["receipt_ids"]) <= logged


def test_grids_decode_to_their_shape(client):
    for grid in client.get("/api/v1/projects/valencia/city/grids").json()["grids"]:
        assert len(base64.b64decode(grid["data"])) == grid["width"] * grid["height"]


def test_city_rejects_unknown_parts_and_projects(client):
    assert client.get("/api/v1/projects/valencia/city/secrets").status_code == 404
    assert client.get("/api/v1/projects/nowhere/city/meta").status_code == 404


def test_city_responses_are_compressed(client):
    response = client.get(
        "/api/v1/projects/valencia/city/buildings", headers={"Accept-Encoding": "gzip"}
    )
    assert response.headers.get("content-encoding") == "gzip"
