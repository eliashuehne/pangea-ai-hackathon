"""Readiness uses the saved baseline and exposes the limits of its evidence."""

import json
import os
from pathlib import Path
from uuid import uuid4

import numpy as np
import pytest

from twin_api.grid import write_geotiff
from twin_api.sources import FixtureSource


def _write(root, path, data):
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data))


def _line(properties):
    return {
        "type": "Feature",
        "geometry": {"type": "LineString", "coordinates": [[1.0, 2.0], [2.0, 3.0]]},
        "properties": properties,
    }


def _project_source(root, *, flood=(0.0, float("nan"), 0.0, 0.0), cell_m=200, extra_layers=None):
    layers = {}
    for key, records in {
        "osm.power_lines": [_line({"max_voltage_kv": 110}), _line({"max_voltage_kv": None})],
        "osm.roads": [_line({"highway": "footway"})],
        "custom.survey": [_line({})],
        **(extra_layers or {}),
    }.items():
        path = f"data/{key}.json"
        _write(root, path, {"type": "FeatureCollection", "features": records})
        layers[key] = {"title": key, "path": path, "receipt_ids": ["line-evidence"]}

    asset = {}
    if flood is not None:
        values = np.array(flood, dtype=np.float32).reshape(2, 2, 1)
        write_geotiff(root / "data/grid.tif", values, ["flood_river"], 1.0, 3.0, 0.01, tile=2)
        hazards = np.concatenate((values, np.ones_like(values)), axis=2)
        write_geotiff(root / "data/hazards.tif", hazards, ["flood_river", "population"], 1.0, 3.0, 0.01, tile=2)
        asset["grid.flood"] = {
            "path": "data/grid.tif",
            "title": "River flood",
            "receipt_ids": ["flood-evidence"],
            "meta": {
                "width": 2, "height": 2, "cell_m": cell_m,
                "extent": {"west": 1, "south": 2.98, "east": 1.02, "north": 3},
                "bands": [{"layer": "flood_river", "unit": "m"}],
            },
        }
        asset["grid.hazards"] = {
            **asset["grid.flood"], "path": "data/hazards.tif", "title": "City hazards",
            "meta": {
                **asset["grid.flood"]["meta"],
                "bands": [
                    {"layer": "flood_river", "unit": "m"},
                    {"layer": "population", "unit": "people per cell"},
                ],
            },
        }

    _write(root, "data/fixtures.json", {"projects": [{
        "project": {"id": "test", "name": "Test City", "boundary_ref": "saved-boundary", "revision": 4},
        "layers": layers, "assets": asset,
    }]})
    return FixtureSource(root)


def _report(source):
    from twin_api.save_city.readiness import inspect_city

    report = inspect_city(source, "test", revision=4)
    assert report is not None
    json.dumps(report, allow_nan=False)
    return report


def test_pinned_report_exposes_source_records_and_evaluator_limits(tmp_path):
    report = _report(_project_source(tmp_path))
    assert report["revision"] == report["inventory"]["revision"] == 4
    assert report["boundary_ref"] == "saved-boundary"
    assert {topic["key"] for topic in report["inventory"]["topics"]} >= {"hazards", "mobility", "plan"}

    layer = report["layers"]["osm.power_lines"]
    assert layer["feature_count"] == 2
    assert layer["usable_features"] == 2
    assert layer["geometry_types"] == ["LineString"]
    assert layer["field_counts"]["max_voltage_kv"] == 1
    assert layer["field_counts"]["capacity"] == 0
    assert report["layers"]["custom.survey"]["title"] == "custom.survey"

    steps = {step["key"]: step for step in report["steps"]}
    assert set(steps) == {
        "housing", "roads", "transmission", "parks", "buildings", "active_travel",
        "transit", "clean_power", "heat", "wetlands", "shelters", "services",
        "habitat", "stress_test",
    }
    assert steps["housing"]["status"] == "missing"
    assert steps["parks"]["dependencies"] == ["housing", "roads"]
    assert steps["transmission"]["status"] == "limited"
    assert set(steps["transmission"]["receipt_ids"]) == {"line-evidence", "flood-evidence"}
    assert "capacity" in steps["transmission"]["reason"]
    assert steps["buildings"]["status"] == "unimplemented"
    assert steps["buildings"]["missing_inputs"]


def test_inventory_and_readiness_share_discovery_ids_with_legacy_storage_keys(tmp_path):
    from twin_api.workflow.discovery import checklist

    report = _report(_project_source(tmp_path, extra_layers={"public.road-centerlines": [_line({})]}))
    discovered = {dataset.id: dataset for dataset in checklist([], set(), "ES")}
    items = {item["key"]: item for topic in report["inventory"]["topics"] for item in topic["items"]}
    steps = {step["key"]: step for step in report["steps"]}

    assert items["flood_river"]["dataset_ids"] == ["river-flood-depth"]
    assert items["flood_river"]["asset_keys"] == ["grid.flood", "grid.hazards"]
    assert items["roads"]["dataset_ids"] == ["road-centerlines"]
    assert items["roads"]["layer_keys"] == ["osm.roads", "public.road-centerlines"]
    assert steps["transmission"]["dataset_ids"] == ["power-lines", "river-flood-depth"]
    assert set(steps["transmission"]["dataset_ids"]) <= discovered.keys()
    assert steps["roads"]["status"] == "missing"
    assert "Roads with drivable geometry" in steps["roads"]["missing_inputs"]


@pytest.mark.parametrize("stored", [False, True])
def test_discovery_match_does_not_set_baseline_status(tmp_path, stored):
    from twin_api.workflow.discovery import _match, checklist

    rows = checklist([], set(), "ES")
    link = "https://www.arcgis.com/home/item.html?id=" + "a" * 32
    match = _match(rows, [("Valencia Storm Drains", "City", link)])["storm-drains"]
    assert match.status == "candidate"
    assert match.url == link

    layers = {"public.storm-drains": [_line({})]} if stored else {}
    report = _report(_project_source(tmp_path, extra_layers=layers))
    item = next(item for topic in report["inventory"]["topics"] for item in topic["items"] if item["key"] == match.id)
    assert item["title"] == match.title
    assert item["dataset_ids"] == [match.id]
    assert item["status"] == ("available" if stored else "missing")
    assert item["layer_keys"] == (["public.storm-drains"] if stored else [])


def test_grid_reports_measured_zero_separately_from_no_data(tmp_path):
    report = _report(_project_source(tmp_path))
    grid = report["assets"]["grid.flood"]
    assert grid["meta"]["cell_m"] == 200
    assert grid["band_stats"]["flood_river"] == {
        "status": "measured", "valid_cells": 3, "no_data_cells": 1, "zero_cells": 3,
    }
    assert next(step for step in report["steps"] if step["key"] == "stress_test")["status"] == "limited"


def test_an_all_nodata_grid_cannot_support_flood_replay(tmp_path):
    report = _report(_project_source(tmp_path, flood=(float("nan"),) * 4))
    assert report["assets"]["grid.flood"]["band_stats"]["flood_river"] == {
        "status": "measured", "valid_cells": 0, "no_data_cells": 4, "zero_cells": 0,
    }
    stress = next(step for step in report["steps"] if step["key"] == "stress_test")
    assert stress["status"] == "missing"
    assert "flood" in stress["reason"].lower()


def test_absent_grid_and_unknown_project(tmp_path):
    from twin_api.save_city.readiness import inspect_city

    source = _project_source(tmp_path, flood=None)
    report = _report(source)
    assert "grid.flood" not in report["assets"]
    assert inspect_city(source, "unknown") is None
    assert inspect_city(source, "test", revision=3) is None


def test_contract_example_matches_models():
    from twin_api.save_city.readiness import CityReadiness

    example = Path(__file__).resolve().parents[2] / "contracts/examples/city-readiness.json"
    CityReadiness.model_validate_json(example.read_text())


def test_unknown_grid_resolution_is_left_unknown(tmp_path):
    report = _report(_project_source(tmp_path, flood=(0.0, 0.0, 0.0, 0.0), cell_m=None))
    assert report["assets"]["grid.flood"]["meta"]["cell_m"] is None
    power = next(step for step in report["steps"] if step["key"] == "transmission")
    assert power["status"] == "limited"
    assert "resolution is unverified" in power["reason"]


def test_postgis_inspection_uses_the_requested_revision(tmp_path):
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("set TEST_DATABASE_URL to a disposable PostGIS database")

    from sqlalchemy import create_engine, delete, insert

    from twin_api.db import projects, revisions
    from twin_api.save_city.readiness import inspect_city
    from twin_api.sources import PostGISSource
    from twin_api.workflow.store import insert_feature_layer

    engine = create_engine(url)
    project_id = f"readiness-{uuid4().hex}"
    for revision in (1, 2):
        rows = [_line({"voltage_kv_max": 110})] if revision == 1 else [_line({}), _line({})]
        _write(tmp_path, f"{revision}.json", {"type": "FeatureCollection", "features": rows})
    try:
        with engine.begin() as connection:
            connection.execute(insert(projects).values(id=project_id, name="Readiness fixture", current_revision=2))
            for revision in (1, 2):
                connection.execute(insert(revisions).values(project_id=project_id, revision=revision))
                insert_feature_layer(connection, project_id, revision, "osm.power_lines", "Power lines",
                                     [f"revision-{revision}"], tmp_path / f"{revision}.json")
        source = PostGISSource(engine)
        historic = inspect_city(source, project_id, revision=1)
        current = inspect_city(source, project_id)
        assert historic["inventory"]["revision"] == 1
        assert historic["layers"]["osm.power_lines"]["field_counts"]["voltage_kv_max"] == 1
        assert historic["layers"]["osm.power_lines"]["receipt_ids"] == ["revision-1"]
        assert current["inventory"]["revision"] == 2
        assert current["layers"]["osm.power_lines"]["field_counts"]["voltage_kv_max"] == 0
        assert current["layers"]["osm.power_lines"]["feature_count"] == 2
        assert inspect_city(source, project_id, revision=3) is None
    finally:
        with engine.begin() as connection:
            connection.execute(delete(projects).where(projects.c.id == project_id))
        engine.dispose()
