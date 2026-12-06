"""The analyze stage on the real Valencia exports, with small synthetic open-data layers."""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from twin_api.analyze import AnalyzeInput, Input, analyze
from twin_api.city.build import VALENCIA
from twin_api.grid import read_grid
from twin_api.paths import REPO_ROOT
from twin_api.workflow import check

RAW = REPO_ROOT / "data" / "raw"
CALLLOG = REPO_ROOT / "data" / "calllog.jsonl"
HAZARDS = "6b9539797ece4388"
CHECK = "9924905561477caa"  # check_city of boundary e39384d8b7900f24 (Valencia)
SRC = "src_test0000000001"


def calllog() -> dict[str, dict]:
    out = {}
    for line in CALLLOG.read_text(encoding="utf-8").splitlines():
        if line.strip():
            e = json.loads(line)
            if e.get("status") == "finished" and e.get("call_id"):
                out.setdefault(e["call_id"], e)
    return out


LOG = calllog()


def raw(call_id: str) -> Input:
    path = next(RAW.glob(f"{call_id}_*"))
    return Input(path, [call_id], LOG[call_id].get("data_version"))


def check_numbers() -> list[dict]:
    e = LOG[CHECK]
    return check.numbers("valencia", "Valencia", e["response"]["payload"], CHECK, e.get("data_version"))


def square(lon: float, lat: float, half_m: float) -> dict:
    dx, dy = half_m / 85900.0, half_m / 110574.0
    ring = [[lon - dx, lat - dy], [lon + dx, lat - dy], [lon + dx, lat + dy], [lon - dx, lat + dy],
            [lon - dx, lat - dy]]
    return {"type": "Polygon", "coordinates": [ring]}


def write(path: Path, feats: list[dict]) -> Path:
    path.write_text(json.dumps({"type": "FeatureCollection", "features": feats}), encoding="utf-8")
    return path


def flood_point() -> tuple[float, float]:
    """Centre of a populated grid.hazards cell with river flood depth above 0 and no other zone."""
    names, bands, m = read_grid(str(raw(HAZARDS).path))
    col = {n: i for i, n in enumerate(names)}
    for i in range(m["width"] * m["height"]):
        if bands[col["population"]][i] > 50 and bands[col["flood_river"]][i] > 0.5:
            y, x = divmod(i, m["width"])
            return m["west"] + (x + 0.5) * m["pixel_deg"], m["north"] - (y + 0.5) * m["pixel_deg"]
    raise AssertionError("no flooded populated cell")


def open_data(tmp: Path) -> dict[str, Input]:
    fl = flood_point()
    centre = (-0.3763, 39.4699)  # Plaza del Ayuntamiento
    pt = lambda lon, lat, **p: {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
                                "properties": p}
    amenities = [
        pt(*centre, category="hospital", name="H centre"),
        pt(*fl, category="hospital", name="H flood"),
        pt(*fl, category="school", name="S flood"),
        pt(centre[0] + 0.01, centre[1], category="school", name="S east"),
        pt(centre[0] - 0.01, centre[1] + 0.01, category="fire_station", name="F"),
        pt(*centre, category="police", name="ignored category"),
    ]
    parks = [
        {"type": "Feature", "geometry": square(*centre, 60.0), "properties": {"name": "1.44 ha"}},
        {"type": "Feature", "geometry": square(centre[0] + 0.02, centre[1], 20.0), "properties": {"name": "0.16 ha"}},
    ]
    trees = [pt(centre[0] + k * 1e-4, centre[1]) for k in range(50)]
    return {
        "osm.amenities": Input(write(tmp / "amenities.geojson", amenities), [SRC]),
        "osm.parks": Input(write(tmp / "parks.geojson", parks), ["src_test0000000002"]),
        "osm.trees": Input(write(tmp / "trees.geojson", trees), ["src_test0000000003"]),
    }


def valencia_input(tmp: Path, grids: dict | None = None, features: dict | None = None) -> AnalyzeInput:
    if grids is None:
        grids = {"grid.hazards": raw(HAZARDS), "grid.cover": raw(VALENCIA["cover_grid"]),
                 "grid.flood": raw(VALENCIA["flood_grid"])}
        for k, cid in enumerate(VALENCIA["wildfire_grids"]):
            grids[f"grid.wildfire.{k + 1}"] = raw(cid)
    if features is None:
        features = {"osm.buildings": raw(VALENCIA["buildings"]), "osm.roads": raw(VALENCIA["roads"]),
                    **open_data(tmp)}
    return AnalyzeInput(project_id="valencia", name="Valencia", bbox=[-0.433, 39.278, -0.272, 39.567],
                        grids=grids, features=features, check_numbers=check_numbers())


@pytest.fixture(scope="module")
def full(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("analyze")
    t0 = time.monotonic()
    res = analyze(valencia_input(tmp), tmp / "work")
    return res, time.monotonic() - t0


def by_id(res) -> dict[str, dict]:
    return {n["id"]: n for n in res.numbers}


def test_runs_fast_and_every_module_reports(full):
    res, seconds = full
    assert seconds < 60, seconds
    assert not [s for s in res.skipped if "failed" in s], res.skipped
    modules = {n["id"].split(".")[2] for n in res.numbers}
    assert modules == {"exposure", "buildings", "services", "green", "heat"}
    assert {k for k, *_ in res.layers} == {"analysis.buildings_at_risk", "analysis.services_at_risk",
                                           "analysis.heat_priority"}
    # categories absent from the synthetic layer are reported, not invented
    assert any("no shelter" in s for s in res.skipped)


def test_numbers_have_receipts_and_entry_shape(full):
    res, _ = full
    for n in res.numbers:
        assert n["id"].startswith("valencia.analysis."), n["id"]
        assert set(n) >= {"id", "value", "unit", "text", "verified", "call_id", "data_version", "source"}
        assert n["verified"] is True and n["text"] and "\u2014" not in n["text"]
        src = n["source"]
        assert src["kind"] == "derived" and src["method"] and src["receipt_ids"]
        assert n["call_id"] == src["receipt_ids"][0]
        for r in src["receipt_ids"]:
            assert r.startswith("src_") or r in LOG, r
    ids = by_id(res)
    # a number that combines a PangeAI grid and open data lists both receipts, the grid first
    hosp = ids["valencia.analysis.services.hospital.flood_river.count"]
    assert hosp["call_id"] == HAZARDS and SRC in hosp["source"]["receipt_ids"]
    assert ids["valencia.analysis.exposure.flood_river.residents"]["data_version"] == "2026-12-02b"


def test_values_are_plausible(full):
    res, _ = full
    v = {k: n["value"] for k, n in by_id(res).items()}
    p = "valencia.analysis."
    total = v[p + "exposure.population.residents"]
    assert 700_000 < total < 900_000
    assert v[p + "exposure.any_zone.residents_lower"] <= v[p + "exposure.any_zone.residents_upper"] <= total
    assert v[p + "exposure.outside_zones.residents"] + v[p + "exposure.any_zone.residents_lower"] <= total + 1
    b_total = v[p + "buildings.total.count"]
    assert 30_000 < b_total < 60_000
    assert 0 < v[p + "buildings.flood_river.count"] <= v[p + "buildings.any_zone.count"] < b_total
    assert v[p + "buildings.flood_river.footprint_m2"] > 0
    # synthetic layer: one hospital and one school sit on a flooded cell
    assert v[p + "services.hospital.count"] == 2
    assert v[p + "services.hospital.flood_river.count"] == 1
    assert v[p + "services.school.flood_river.count"] == 1
    assert 0 < v[p + "services.school.within_1200m.share"] < 1
    assert 0 < v[p + "green.park_300m.share"] < 0.2
    assert v[p + "green.parks.count"] == 2
    assert v[p + "green.trees.count"] == 50
    assert 0 < v[p + "heat.priority.share"] < 1


def test_layers_hold_only_at_risk_features(full):
    res, _ = full
    layers = {k: (title, rids, path) for k, title, rids, path in res.layers}
    _, rids, path = layers["analysis.buildings_at_risk"]
    feats = json.loads(Path(path).read_text())["features"]
    assert feats and all(f["properties"]["hazards"] for f in feats)
    assert VALENCIA["buildings"] in rids and HAZARDS in rids
    flooded = [f for f in feats if "flood_river" in f["properties"]["hazards"]]
    assert flooded and all(f["properties"]["flood_depth_m"] is not None for f in flooded)
    _, rids, path = layers["analysis.services_at_risk"]
    names = {f["properties"]["name"] for f in json.loads(Path(path).read_text())["features"]}
    assert {"H flood", "S flood"} <= names and SRC in rids
    _, rids, path = layers["analysis.heat_priority"]
    cells = json.loads(Path(path).read_text())["features"]
    assert cells and VALENCIA["cover_grid"] in rids


def test_exposure_matches_check_city(full):
    """Tolerance 2 %: both sum population x flood_river:in_zone over the same 100 m cells
    of boundary e39384d8b7900f24; the export rounds band values to float32."""
    res, _ = full
    n = by_id(res)["valencia.analysis.exposure.flood_river.residents"]
    want = next(c for c in check_numbers() if c["id"] == "valencia.today.flood_river.residents_in_zone")
    assert n["value"] == pytest.approx(want["value"], rel=0.02)
    assert n["source"]["cross_check"]["call_id"] == CHECK
    assert "check_city 9924905561477caa reports" in n["text"]


def test_missing_inputs_go_to_skipped(tmp_path):
    inp = valencia_input(tmp_path, grids={"grid.hazards": raw(HAZARDS)}, features={})
    res = analyze(inp, tmp_path / "work")
    skipped = " | ".join(res.skipped)
    for module in ("buildings", "services", "green", "heat"):
        assert f"{module}:" in skipped
    assert "osm.buildings" in skipped and "grid.cover" in skipped
    assert {n["id"].split(".")[2] for n in res.numbers} == {"exposure"}


def test_nothing_raises_without_any_input(tmp_path):
    inp = AnalyzeInput("x", "X", [0, 0, 1, 1], {}, {}, [])
    res = analyze(inp, tmp_path)
    assert res.numbers == [] and len(res.skipped) == 5


def test_broken_file_is_skipped_not_raised(tmp_path):
    bad = tmp_path / "bad.tif"
    bad.write_bytes(b"not a tiff")
    res = analyze(AnalyzeInput("x", "X", [0, 0, 1, 1], {"grid.hazards": Input(bad, ["c"])}, {}, []), tmp_path)
    assert res.numbers == [] and any("failed" in s for s in res.skipped)
