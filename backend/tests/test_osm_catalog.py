"""Checklist datasets from OpenStreetMap, catalogue extent checks and import retries."""

import asyncio
import json

import pytest

from twin_api.city_datasets import DATASETS, OSM_DATASETS, OSM_PROVIDER
from twin_api.opendata import Context
from twin_api.opendata.fetch import Fetcher
from twin_api.opendata.osm_catalog import BY_DATASET, CATEGORIES, RULES, OsmCatalogAdapter, convert, query
from twin_api.workflow import discovery, ingestion

BBOX = [-122.52, 37.70, -122.35, 37.83]
BOUNDARY = {"type": "Polygon", "coordinates": [[[-122.52, 37.70], [-122.35, 37.70], [-122.35, 37.83],
                                                [-122.52, 37.83], [-122.52, 37.70]]]}


def test_every_osm_dataset_has_one_rule_and_a_checklist_source():
    assert {rule.dataset for rule in RULES} == OSM_DATASETS
    assert len(BY_DATASET) == len(RULES)
    for dataset_id in OSM_DATASETS:
        dataset = DATASETS[dataset_id]
        assert dataset.open_output and dataset.open_output.provider == OSM_PROVIDER
        assert dataset.open_output.key == f"osm.{dataset_id}"
        assert not dataset.band and not dataset.feature  # PangeAI stays first


def test_query_names_every_selector_of_a_category():
    text = query("transit", BBOX)
    assert text.startswith("[out:json]") and text.endswith("out geom;")
    assert '(37.7,-122.52,37.83,-122.35)' in text
    assert 'relation["type"="route"]["route"~"^(bus|trolleybus)$"]' in text
    assert 'nwr["railway"~"^(station|halt)$"]' in text


ELEMENTS = {"elements": [
    {"type": "relation", "id": 1, "tags": {"type": "route", "route": "bus", "ref": "38", "name": "Geary"},
     "members": [{"type": "way", "role": "", "geometry": [{"lat": 37.78, "lon": -122.45}, {"lat": 37.78, "lon": -122.40}]},
                 {"type": "node", "role": "stop", "lat": 37.78, "lon": -122.45}]},
    {"type": "relation", "id": 2, "tags": {"type": "route", "route": "subway"},
     "members": [{"type": "way", "role": "", "geometry": [{"lat": 37.76, "lon": -122.42}, {"lat": 37.79, "lon": -122.40}]}]},
    {"type": "node", "id": 3, "lat": 37.79, "lon": -122.39, "tags": {"public_transport": "station", "name": "Embarcadero"}},
    {"type": "way", "id": 4, "bounds": {"minlat": 37.77, "minlon": -122.42, "maxlat": 37.78, "maxlon": -122.41},
     "geometry": [{"lat": 37.77, "lon": -122.42}, {"lat": 37.78, "lon": -122.42}, {"lat": 37.78, "lon": -122.41},
                  {"lat": 37.77, "lon": -122.42}], "tags": {"railway": "station", "name": "Civic Center"}},
    {"type": "node", "id": 5, "lat": 10.0, "lon": 10.0, "tags": {"railway": "station", "name": "Far away"}},
]}


def test_convert_picks_matching_elements_with_their_shape():
    buses = convert(BY_DATASET["bus-routes"], ELEMENTS)
    assert [f["properties"]["ref"] for f in buses] == ["38"]
    assert buses[0]["geometry"]["type"] == "MultiLineString"
    assert [f["properties"]["osm_id"] for f in convert(BY_DATASET["metro-lines"], ELEMENTS)] == ["relation/2"]
    stations = convert(BY_DATASET["stations"], ELEMENTS)
    assert {f["properties"]["name"] for f in stations} == {"Embarcadero", "Civic Center", "Far away"}
    assert all(f["geometry"]["type"] == "Point" for f in stations)


def test_adapter_writes_one_layer_per_dataset_with_receipts(tmp_path):
    calls = []

    class FakeFetcher(Fetcher):
        def _http(self, source, method, url, params, body, headers):
            calls.append(body)
            return json.dumps(ELEMENTS if "route" in str(body) else {"elements": []}).encode()

    fetcher = FakeFetcher(tmp_path / "log", mode="live", replay_root=None)
    ctx = Context("sf", "San Francisco", BBOX, BOUNDARY, fetcher, tmp_path / "work")
    out = OsmCatalogAdapter().run(ctx)
    assert len(calls) == len(CATEGORIES)
    keys = {layer.key: layer for layer in out.layers}
    assert set(keys) == {"osm.bus-routes", "osm.metro-lines", "osm.stations"}
    stations = json.loads(keys["osm.stations"].path.read_text())["features"]
    assert {f["properties"]["name"] for f in stations} == {"Embarcadero", "Civic Center"}  # clipped
    assert keys["osm.stations"].receipt_ids and all(r.startswith("src_") for r in keys["osm.stations"].receipt_ids)
    assert keys["osm.stations"].title == "Stations (OpenStreetMap)"


@pytest.mark.parametrize(("extent", "ok"), [
    ([[-122.5, 37.7], [-122.3, 37.8]], True),
    ([[-104.9, 39.5], [-104.7, 39.7]], False),  # Centennial, Colorado
    ([[-125.0, 24.0], [-66.0, 49.0]], False),  # all of the United States
    (None, False),
    ("bad", False),
])
def test_catalogue_record_must_lie_on_the_city(extent, ok):
    assert discovery.covers_city(extent, BBOX) is ok


def test_graph_retries_a_failed_download_but_not_a_permanent_error():
    attempts = []

    async def discover():
        return None

    async def flaky():
        attempts.append(1)
        if len(attempts) < 2:
            raise OSError("connection reset")

    async def publish():
        return 3

    assert asyncio.run(ingestion.run_graph(discover, flaky, publish, retry_interval=0.01)) == 3
    assert len(attempts) == 2

    class Permanent(RuntimeError):
        pass

    tries = []

    async def broken():
        tries.append(1)
        raise Permanent("required export failed")

    with pytest.raises(Permanent):
        asyncio.run(ingestion.run_graph(discover, broken, publish, permanent=(Permanent,), retry_interval=0.01))
    assert len(tries) == 1
