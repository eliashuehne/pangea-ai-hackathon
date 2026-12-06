import json

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def fixture_root(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "plan").mkdir()
    (tmp_path / "plan/districts.geojson").write_text(
        json.dumps({"type": "FeatureCollection", "features": []})
    )
    (tmp_path / "data/fixtures.json").write_text(
        json.dumps(
            {
                "projects": [
                    {
                        "project": {"id": "valencia", "name": "Valencia", "boundary_ref": "b"},
                        "layers": {
                            "plan.districts": {
                                "title": "Districts",
                                "path": "plan/districts.geojson",
                                "receipt_ids": ["r1"],
                            },
                            "systems.sites": {"title": "Sites", "path": "systems/sites.geojson"},
                            "escape": {"title": "Escape", "path": "../outside.geojson"},
                        },
                    }
                ]
            }
        )
    )
    return tmp_path


@pytest.fixture
def fixture_client(monkeypatch, fixture_root):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("TWIN_DATA_SOURCE", "fixture")
    monkeypatch.setenv("TWIN_FIXTURE_ROOT", str(fixture_root))
    from twin_api.main import app

    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


def test_fixture_source_is_ready_without_a_database(fixture_client):
    assert fixture_client.get("/readyz").json() == {"status": "ready"}


def test_fixture_source_lists_projects(fixture_client):
    assert fixture_client.get("/api/v1/projects").json() == {
        "projects": [{"id": "valencia", "name": "Valencia", "boundary_ref": "b",
                      "status": "ready", "revision": None, "country": None, "residents": None,
                      "hazards_passing": None, "hazards_minimum": None, "check_call_id": None,
                      "message": None, "updated_at": None, "job": None, "thumbnail": None, "thumbnail_build": None}]
    }


def test_fixture_source_serves_layers(fixture_client):
    response = fixture_client.get("/api/v1/projects/valencia/layers/plan.districts")
    assert response.json() == {"type": "FeatureCollection", "features": []}
    assert fixture_client.get("/api/v1/projects/valencia/layers/systems.sites").status_code == 404
    assert fixture_client.get("/api/v1/projects/valencia/layers/nope").status_code == 404
    assert fixture_client.get("/api/v1/projects/lisbon/layers").status_code == 404


def test_fixture_paths_cannot_leave_the_root(fixture_client):
    assert fixture_client.get("/api/v1/projects/valencia/layers/escape").status_code == 500


def test_postgis_without_database_is_unavailable(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("TWIN_DATA_SOURCE", "postgis")
    from twin_api.main import app

    with TestClient(app) as client:
        assert client.get("/readyz").status_code == 503
        assert client.get("/api/v1/projects").status_code == 503


def test_repo_fixture_manifest_is_valid():
    from twin_api.sources import REPO_ROOT, FixtureSource

    source = FixtureSource(REPO_ROOT)
    ids = [p.id for p in source.list_projects()]
    assert "valencia" in ids
    for project in ids:
        manifest = source._projects[project]["layers"]
        for layer in source.list_layers(project):
            if layer.key.startswith("plan."):
                assert layer.available, (project, layer.key)
            assert layer.receipt_ids or manifest[layer.key].get("receipts_per_feature"), (project, layer.key)


def test_layer_list_contract_example_matches_the_model():
    from twin_api.main import LayerList
    from twin_api.sources import REPO_ROOT

    LayerList.model_validate_json((REPO_ROOT / "contracts/examples/layer-list.json").read_text())


def test_number_list_contract_example_matches_the_model():
    from twin_api.main import NumberList
    from twin_api.sources import REPO_ROOT

    NumberList.model_validate_json((REPO_ROOT / "contracts/examples/number-list.json").read_text())


def test_repo_register_is_served(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("TWIN_DATA_SOURCE", "fixture")
    monkeypatch.delenv("TWIN_FIXTURE_ROOT", raising=False)
    from twin_api.main import app

    with TestClient(app) as client:
        body = client.get("/api/v1/projects/valencia/numbers?verified_only=true").json()
        assert body["numbers"] and all(n["verified"] for n in body["numbers"])
        assert client.get("/api/v1/projects/lisbon/numbers").status_code == 404


COMPARISON = {
    "key": "elevation.pangeai_lidar", "item": "elevation",
    "quantity": "Ground elevation in metres above sea level", "unit": "m",
    "method": "grid_gap", "tolerance": 2.0, "tolerance_note": "why",
    "verdict": "partial",
    "metrics": {"cells_compared": 41212, "coverage": 0.93, "share_within": 0.81,
                "median_abs_gap": 0.7, "p95_abs_gap": 3.4, "bias": 0.4},
    "sources": [
        {"label": "PangeAI export_grid elevation (50 m)", "kind": "pangeai", "role": "compared",
         "resolution": "50 m cells", "call_ids": ["c1"]},
        {"label": "PNOA LiDAR terrain (CNIG)", "kind": "lidar", "role": "used",
         "resolution": "5 m cells", "call_ids": ["src_l1"]},
    ],
    "worst": [{"lon": -0.39, "lat": 39.48, "values": [18.2, 7.9], "gap": -10.3}],
    "note": None, "receipt_ids": ["c1", "src_l1"],
}


def _fixture(tmp_path, entry):
    (tmp_path / "data").mkdir(exist_ok=True)
    (tmp_path / "data/fixtures.json").write_text(json.dumps({
        "projects": [{"project": {"id": "p", "name": "P", "boundary_ref": None},
                      "layers": {}, **entry}]
    }))
    from twin_api.sources import FixtureSource

    return FixtureSource(tmp_path)


def test_fixture_source_serves_comparisons(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data/agreement.json").write_text(json.dumps({"comparisons": [COMPARISON]}))
    source = _fixture(tmp_path, {"comparisons": "data/agreement.json"})
    comparisons = source.comparisons("p")
    assert len(comparisons) == 1 and comparisons[0].key == "elevation.pangeai_lidar"
    assert source.comparisons("unknown") is None


def test_fixture_source_without_comparisons_returns_empty(tmp_path):
    source = _fixture(tmp_path, {})
    assert source.comparisons("p") == []
    source = _fixture(tmp_path, {"comparisons": "data/missing.json"})
    assert source.comparisons("p") == []


def test_unconfigured_source_has_no_comparisons():
    from twin_api.sources import SourceUnavailable, UnconfiguredSource

    with pytest.raises(SourceUnavailable):
        UnconfiguredSource().comparisons("valencia")
