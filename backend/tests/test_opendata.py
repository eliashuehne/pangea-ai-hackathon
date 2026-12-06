"""Open-data adapters (OSM through Overpass, Open-Meteo) run offline on recorded answers.

The first run of each test answers the adapter's own requests from fixture bytes
(``Fetcher._http`` is replaced) in live mode, which writes receipts to
tmp_path/data/sourcelog.jsonl and bodies to tmp_path/data/sources/. A second run in
replay mode must then find every request in that log and give identical receipts.
"""

import json
import urllib.parse

import pytest

from twin_api.opendata import Context, Fetcher, FetchError
from twin_api.opendata import geo
from twin_api.opendata.openmeteo import (
    AirQualityAdapter,
    OpenMeteoAdapter,
    air_stats,
    climate_stats,
    heatwave_days,
    percentile,
)
from twin_api.opendata.osm import (
    OsmAdapter,
    convert_parks,
    convert_transit_routes,
    element_polygon,
    parse_height_m,
)
from twin_api.opendata.registry import ADAPTERS, select

BOUNDARY = {"type": "Polygon", "coordinates": [[[0, 0], [0.1, 0], [0.1, 0.1], [0, 0.1], [0, 0]]]}
BBOX = [-0.05, -0.05, 0.15, 0.15]


def node(i, lon, lat, **tags):
    return {"type": "node", "id": i, "lat": lat, "lon": lon, "tags": tags}


def g(*pts):
    return [{"lat": lat, "lon": lon} for lon, lat in pts]


SQUARE = [(0.01, 0.01), (0.02, 0.01), (0.02, 0.02), (0.01, 0.02), (0.01, 0.01)]

OVERPASS = {
    "amenity": {"elements": [
        node(1, 0.05, 0.05, amenity="hospital", name="Hospital A"),
        {"type": "way", "id": 2, "center": {"lat": 0.03, "lon": 0.03}, "tags": {"amenity": "school", "name": "S"}},
        node(3, 0.2, 0.2, amenity="fire_station"),  # outside the boundary
        node(4, 0.06, 0.06, amenity="fire_station"),
        node(5, 0.07, 0.07, emergency="assembly_point"),
        node(6, 0.08, 0.08, amenity="shelter"),
        node(7, 0.09, 0.09, amenity="doctors"),
    ]},
    "leisure": {"elements": [
        {"type": "way", "id": 10, "tags": {"leisure": "park", "name": "Big park"}, "geometry": g(*SQUARE)},
        {"type": "way", "id": 11, "tags": {"leisure": "playground"},
         "geometry": g((0.014, 0.014), (0.016, 0.014), (0.016, 0.016), (0.014, 0.016), (0.014, 0.014))},
        {"type": "way", "id": 12, "tags": {"landuse": "grass"},
         "geometry": g((0.05, 0.05), (0.06, 0.05), (0.06, 0.06))},  # not closed: dropped
        {"type": "relation", "id": 13, "tags": {"type": "multipolygon", "landuse": "forest"}, "members": [
            {"type": "way", "ref": 100, "role": "outer", "geometry": g((0.04, 0.04), (0.06, 0.04), (0.06, 0.06))},
            {"type": "way", "ref": 101, "role": "outer", "geometry": g((0.04, 0.04), (0.04, 0.06), (0.06, 0.06))},
            {"type": "way", "ref": 102, "role": "inner",
             "geometry": g((0.045, 0.045), (0.05, 0.045), (0.05, 0.05), (0.045, 0.05), (0.045, 0.045))},
        ]},
    ]},
    "public_transport": {"elements": [
        node(20, 0.02, 0.02, highway="bus_stop", name="Stop 1"),
        node(21, 0.03, 0.03, railway="station", train="yes", public_transport="station", name="Central"),
        node(22, 0.5, 0.5, railway="tram_stop"),  # outside
    ]},
    "route": {"elements": [
        {"type": "relation", "id": 30, "tags": {"type": "route", "route": "bus", "ref": "7", "name": "Line 7"},
         "members": [
             {"type": "node", "ref": 20, "role": "stop", "lat": 0.02, "lon": 0.02},
             {"type": "way", "ref": 300, "role": "", "geometry": g((0.01, 0.01), (0.03, 0.01))},
             {"type": "way", "ref": 301, "role": "", "geometry": g((0.03, 0.01), (0.03, 0.03))},
             {"type": "way", "ref": 302, "role": "platform", "geometry": g((0.02, 0.02), (0.021, 0.02))},
         ]},
        {"type": "relation", "id": 31, "tags": {"type": "route", "route": "train", "ref": "C1"},
         "members": [{"type": "way", "ref": 310, "role": "", "geometry": g((0.3, 0.3), (0.4, 0.4))}]},
    ]},
    "natural": {"elements": [
        node(40, 0.01, 0.01, natural="tree", height="12 m", species="Platanus x hispanica"),
        node(41, 0.02, 0.01, natural="tree"),
        node(42, 0.9, 0.9, natural="tree"),  # outside
    ]},
}


def _theme(body):
    query = urllib.parse.parse_qs(body)["data"][0]
    for key in ("route", "natural", "public_transport", "leisure", "amenity"):
        if f'["{key}"' in query:
            return key
    raise AssertionError(query)


def climate_answer():
    times = [f"2000-06-0{d}" for d in range(1, 7)] + [f"2001-08-0{d}" for d in range(1, 5)]
    return {"latitude": 0.05, "longitude": 0.05, "elevation": 10.0, "timezone": "GMT",
            "daily": {"time": times,
                      "temperature_2m_max": [30, 36, 37, 38, 25, 36.5, 34, 39, 40, 41],
                      "temperature_2m_min": [18, 20, 21, 22, 15, None, 19, 20.5, 19, 23],
                      "apparent_temperature_max": [31] * 10}}


def air_answer():
    times = [f"2026-09-01T{h:02d}:00" for h in range(24)] + [f"2026-09-02T{h:02d}:00" for h in range(24)] \
        + [f"2026-09-03T{h:02d}:00" for h in range(5)]
    pm25 = [10.0] * 24 + [20.0] * 24 + [30.0] * 5
    return {"hourly_units": {"pm2_5": "μg/m³"},
            "hourly": {"time": times, "pm2_5": pm25, "pm10": [20.0] * 53, "nitrogen_dioxide": [12.0] * 53,
                       "ozone": [60.0] * 52 + [None]}}


@pytest.fixture
def fake_http(monkeypatch):
    calls = []
    fail = set()

    def _http(self, source, method, url, params, body, headers):
        calls.append((source, method, url, params, body, headers))
        if "overpass" in url:
            assert method == "POST" and headers == {"Content-Type": "application/x-www-form-urlencoded"}
            theme = _theme(body)
            if theme in fail:
                raise FetchError(f"{source}: HTTP 504 from {url}: timeout")
            return json.dumps(OVERPASS[theme]).encode()
        if "archive-api" in url:
            return json.dumps(climate_answer()).encode()
        if "air-quality-api" in url:
            return json.dumps(air_answer()).encode()
        raise AssertionError(url)

    monkeypatch.setattr(Fetcher, "_http", _http)
    return calls, fail


def ctx_for(tmp_path, mode, boundary=BOUNDARY):
    fetcher = Fetcher(tmp_path, mode=mode, replay_root=None, min_interval_s=0)
    return Context(project_id="testcity", name="Testcity", bbox=BBOX, boundary=boundary, fetcher=fetcher,
                   workdir=tmp_path / "work")


def numbers(res):
    return {n["id"]: n for n in res.numbers}


def read_fc(path):
    return json.loads(path.read_text())["features"]


# ---------------------------------------------------------------- OSM


def test_osm_live_then_replay(tmp_path, fake_http):
    calls, _ = fake_http
    live = OsmAdapter().run(ctx_for(tmp_path, "live"))
    assert live.skipped == []
    assert [l.key for l in live.layers] == ["osm.amenities", "osm.parks", "osm.transit_stops",
                                            "osm.transit_routes", "osm.trees"]
    assert len(calls) == 5
    body = calls[0][4]
    q = urllib.parse.parse_qs(body)["data"][0]
    assert q.startswith("[out:json][timeout:180];")
    assert "(-0.05,-0.05,0.15,0.15)" in q  # south,west,north,east

    log = (tmp_path / "data/sourcelog.jsonl").read_text().splitlines()
    assert len(log) == 5
    entry = json.loads(log[0])
    assert entry["license"] == "ODbL-1.0" and entry["call_id"].startswith("src_")
    assert (tmp_path / entry["files"][0]["path"]).is_file()

    calls.clear()
    replay = OsmAdapter().run(ctx_for(tmp_path, "replay"))
    assert calls == []
    assert [l.receipt_ids for l in replay.layers] == [l.receipt_ids for l in live.layers]
    assert numbers(replay).keys() == numbers(live).keys()
    assert [n["value"] for n in replay.numbers] == [n["value"] for n in live.numbers]

    layers = {l.key: l for l in live.layers}
    amen = read_fc(layers["osm.amenities"].path)
    cats = sorted(f["properties"]["category"] for f in amen)
    assert cats == ["clinic", "fire_station", "hospital", "school", "shelter", "shelter"]
    school = next(f for f in amen if f["properties"]["category"] == "school")
    assert school["geometry"] == {"type": "Point", "coordinates": [0.03, 0.03]}
    assert school["properties"]["osm_id"] == "way/2"

    stops = read_fc(layers["osm.transit_stops"].path)
    assert {f["properties"]["name"]: f["properties"]["mode"] for f in stops} == {"Stop 1": "bus", "Central": "rail"}

    routes = read_fc(layers["osm.transit_routes"].path)
    assert len(routes) == 1 and routes[0]["properties"]["ref"] == "7"

    trees = read_fc(layers["osm.trees"].path)
    assert len(trees) == 2
    assert trees[0]["properties"] == {"osm_id": "node/40", "height": 12.0, "species": "Platanus x hispanica"}

    nums = numbers(live)
    assert nums["testcity.osm.amenities.hospital.count"]["value"] == 1
    assert nums["testcity.osm.amenities.school.count"]["value"] == 1
    assert nums["testcity.osm.amenities.fire_station.count"]["value"] == 1
    assert nums["testcity.osm.amenities.shelter.count"]["value"] == 2
    assert nums["testcity.osm.transit_stops.count"]["value"] == 2
    assert nums["testcity.osm.trees.count"]["value"] == 1 + 1
    hosp = nums["testcity.osm.amenities.hospital.count"]
    assert hosp["source"]["kind"] == "open_data"
    assert hosp["call_id"] == layers["osm.amenities"].receipt_ids[0]
    assert "OpenStreetMap" in hosp["text"] and "Overpass" in hosp["text"]
    assert "\u2014" not in hosp["text"]

    # Park area: big park plus the forest ring minus its hole; the playground is nested.
    park = geo.ring_area_m2([list(p) for p in SQUARE])
    forest_outer = geo.ring_area_m2([[0.04, 0.04], [0.06, 0.04], [0.06, 0.06], [0.04, 0.06], [0.04, 0.04]])
    hole = geo.ring_area_m2([[0.045, 0.045], [0.05, 0.045], [0.05, 0.05], [0.045, 0.05], [0.045, 0.045]])
    assert nums["testcity.osm.parks.area_m2"]["value"] == round(park + forest_outer - hole)
    assert park == pytest.approx(1112 * 1112, rel=0.01)


def test_osm_failed_theme_is_skipped(tmp_path, fake_http):
    _, fail = fake_http
    fail.add("route")
    res = OsmAdapter().run(ctx_for(tmp_path, "live"))
    assert [l.key for l in res.layers] == ["osm.amenities", "osm.parks", "osm.transit_stops", "osm.trees"]
    assert len(res.skipped) == 1 and res.skipped[0].startswith("osm.transit_routes:")
    assert "504" in res.skipped[0]


def test_osm_replay_without_log_skips_every_theme(tmp_path):
    res = OsmAdapter().run(ctx_for(tmp_path, "replay"))
    assert res.layers == [] and len(res.skipped) == 5


def test_osm_without_boundary_keeps_everything(tmp_path, fake_http):
    res = OsmAdapter().run(ctx_for(tmp_path, "live", boundary=None))
    trees = read_fc(next(l for l in res.layers if l.key == "osm.trees").path)
    assert len(trees) == 3
    assert "bounding box" in numbers(res)["testcity.osm.trees.count"]["text"]


def test_multipolygon_relation_rings():
    rel = OVERPASS["leisure"]["elements"][3]
    poly = element_polygon(rel)
    assert poly["type"] == "Polygon"
    outer, inner = poly["coordinates"]
    assert outer[0] == outer[-1] and len(outer) == 5
    assert inner[0] == [0.045, 0.045]


def test_multipolygon_two_outers():
    rel = {"type": "relation", "id": 1, "tags": {"type": "multipolygon", "leisure": "park"}, "members": [
        {"type": "way", "role": "outer", "geometry": g(*SQUARE)},
        {"type": "way", "role": "outer",
         "geometry": g((0.05, 0.05), (0.06, 0.05), (0.06, 0.06), (0.05, 0.06), (0.05, 0.05))},
    ]}
    feats = convert_parks({"elements": [rel]})
    assert feats[0]["geometry"]["type"] == "MultiPolygon"
    assert len(feats[0]["geometry"]["coordinates"]) == 2
    assert feats[0]["properties"] == {"osm_id": "relation/1", "category": "park", "name": None}


def test_route_relation_multiline():
    feats = convert_transit_routes(OVERPASS["route"])
    bus = feats[0]
    assert bus["geometry"] == {"type": "MultiLineString",
                               "coordinates": [[[0.01, 0.01], [0.03, 0.01]], [[0.03, 0.01], [0.03, 0.03]]]}
    assert bus["properties"]["mode"] == "bus"
    assert feats[1]["properties"]["mode"] == "rail"


def test_clip_helper():
    c = geo.Clip(BOUNDARY)
    assert c.contains(0.05, 0.05) and not c.contains(0.2, 0.05)
    holed = {"type": "Polygon", "coordinates": [BOUNDARY["coordinates"][0],
                                                [[0.04, 0.04], [0.06, 0.04], [0.06, 0.06], [0.04, 0.06], [0.04, 0.04]]]}
    assert not geo.Clip(holed).contains(0.05, 0.05)
    line_crossing = {"type": "LineString", "coordinates": [[-1, 0.05], [0.05, 0.05], [1, 0.05]]}
    assert c.keeps(line_crossing)
    assert geo.Clip(None).contains(50, 50)


def test_parse_height():
    assert parse_height_m("12") == 12.0
    assert parse_height_m("8,5 m") == 8.5
    assert parse_height_m("30 ft") is None
    assert parse_height_m(None) is None


# ---------------------------------------------------------------- Open-Meteo


def test_percentile_linear():
    assert percentile([1, 2, 3, 4], 50) == 2.5
    assert percentile([5], 99) == 5


def test_climate_stats_tiny_series():
    a = climate_answer()["daily"]
    s = climate_stats(a["time"], a["temperature_2m_max"], a["temperature_2m_min"])
    assert s["record_c"] == 41 and s["record_date"] == "2001-08-04"
    assert s["years"] == 2
    assert s["p99_c"] == 40.9  # sorted maxima, position 9 * 0.99 = 8.91 between 40 and 41
    assert s["days_over_35c_per_year"] == 3.5  # 7 days above 35 C in 2 years
    assert s["tropical_nights_per_year"] == 2.5  # 5 minima >= 20 C
    assert s["heatwave_threshold_c"] == pytest.approx(40.55, abs=0.06)  # 95th pct of the 10 summer maxima
    assert s["heatwave_days_per_year"] == 0.0  # only one day reaches it


def test_heatwave_runs():
    from datetime import date
    days = [(date(2000, 6, d), hi, None) for d, hi in
            [(1, 36), (2, 37), (3, 38), (4, 20), (5, 36), (6, 36), (8, 36), (9, 36), (10, 36)]]
    # run 1-3 counts (3), 5-6 is too short, 8-10 counts (3); the gap at day 7 breaks a run.
    assert heatwave_days(days, 35) == 6


def test_air_stats_tiny_series():
    s = air_stats(air_answer()["hourly"])
    assert s["means"]["pm2_5"] == round((240 + 480 + 150) / 53, 1)
    assert s["pm2_5_days_over_who"] == 1  # day 2 at 20; day 3 has only 5 hours
    assert s["pm2_5_days_counted"] == 2
    assert s["daily"]["pm2_5"] == [10.0, 20.0, None]


def test_openmeteo_live_then_replay(tmp_path, fake_http):
    calls, _ = fake_http
    live = OpenMeteoAdapter().run(ctx_for(tmp_path, "live"))
    assert live.skipped == []
    params = calls[0][3]
    assert params["start_date"] == "1995-01-01" and params["end_date"] == "2024-12-31"
    assert params["latitude"] == 0.05 and params["longitude"] == 0.05
    nums = numbers(live)
    assert nums["testcity.climate.tmax.record_c"]["value"] == 41
    assert "2001-08-04" in nums["testcity.climate.tmax.record_c"]["text"]
    assert nums["testcity.climate.days_over_35c.per_year"]["value"] == 3.5
    assert nums["testcity.climate.tropical_nights.per_year"]["value"] == 2.5
    assert nums["testcity.climate.heatwave_days.per_year"]["value"] == 0.0
    assert nums["testcity.climate.period"]["value"] == "2000-06-01 to 2001-08-04"
    assert nums["testcity.climate.tmax.p99_c"]["source"]["license"] == "CC-BY-4.0"
    asset = live.assets[0]
    assert asset.key == "climate.openmeteo" and asset.kind == "json" and asset.media_type == "application/json"
    assert json.loads(asset.path.read_text())["daily"]["temperature_2m_max"][-1] == 41

    calls.clear()
    replay = OpenMeteoAdapter().run(ctx_for(tmp_path, "replay"))
    assert calls == [] and replay.assets[0].receipt_ids == asset.receipt_ids


def test_air_quality_live_then_replay(tmp_path, fake_http):
    calls, _ = fake_http
    live = AirQualityAdapter().run(ctx_for(tmp_path, "live"))
    assert "past_days" not in calls[0][3] and calls[0][3]["start_date"] < calls[0][3]["end_date"]
    nums = numbers(live)
    assert nums["testcity.air.pm2_5.mean_ugm3"]["value"] == 16.4
    assert nums["testcity.air.pm10.mean_ugm3"]["value"] == 20.0
    assert nums["testcity.air.no2.mean_ugm3"]["value"] == 12.0
    assert nums["testcity.air.o3.mean_ugm3"]["value"] == 60.0
    assert nums["testcity.air.pm2_5.days_over_who_15"]["value"] == 1
    assert "2026-09-01 to 2026-09-03" in nums["testcity.air.pm2_5.days_over_who_15"]["text"]
    assert live.assets[0].key == "air.openmeteo"

    calls.clear()
    replay = AirQualityAdapter().run(ctx_for(tmp_path, "replay"))
    assert calls == [] and [n["value"] for n in replay.numbers] == [n["value"] for n in live.numbers]


# ---------------------------------------------------------------- registry


def test_registry_select():
    run, notes = select(ADAPTERS, {"air_quality", "buildings"})
    assert [a.key for a in run] == ["osm", "osm-catalog", "open-meteo", "catastro", "pnoa"]
    assert notes == ["Open-Meteo CAMS air quality: PangeAI has air_quality"]
    run, notes = select(ADAPTERS, set())
    assert [a.key for a in run] == ["osm", "osm-catalog", "open-meteo", "open-meteo-air", "catastro", "pnoa"] and notes == []


def test_receipts_export_merges_source_receipts(tmp_path):
    import json as _json

    from twin_api.receipts import export

    src, dst = tmp_path / "src", tmp_path / "dst"
    (src / "data/sources").mkdir(parents=True)
    (src / "data/sources/src_1_x.json").write_text("{}")
    line = {"call_id": "src_1", "source": "open-meteo", "status": "finished",
            "files": [{"path": "data/sources/src_1_x.json"}]}
    (src / "data/sourcelog.jsonl").write_text(_json.dumps(line) + "\n")
    first = export(src, dst)
    assert first.appended == ["src_1"] and first.copied == ["data/sources/src_1_x.json"]
    assert export(src, dst).appended == []
