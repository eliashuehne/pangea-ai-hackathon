"""PNOA orthophotos of IGN Spain (twin_api.opendata.pnoa), offline with a fake WMS."""

from __future__ import annotations

import json
import urllib.parse
from pathlib import Path
from types import SimpleNamespace

import pytest

from twin_api.city.models import CityOrtho
from twin_api.opendata import registry
from twin_api.opendata.base import AdapterResult, Context
from twin_api.opendata.fetch import Fetcher
from twin_api.opendata.pnoa import PnoaOrthoAdapter, in_spain, plan

VALENCIA = [-0.4325512, 39.2784496, -0.2725205, 39.566609]
# Smallest useful stand-in: SOI, APP0 marker, EOI.
TINY_JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
WMS_ERROR = (b'<?xml version="1.0"?><ServiceExceptionReport version="1.3.0"><ServiceException>'
             b"Invalid BBOX</ServiceException></ServiceExceptionReport>")


def ctx_for(tmp_path, bbox=VALENCIA):
    fetcher = Fetcher(tmp_path, mode="live", replay_root=None, min_interval_s=0)
    return Context(project_id="valencia", name="Valencia", bbox=bbox, boundary=None, fetcher=fetcher,
                   workdir=tmp_path / "work")


@pytest.fixture
def fake_wms(monkeypatch):
    calls = []
    answers = {}

    def _http(self, source, method, url, params, body, headers):
        calls.append((source, method, url, params))
        assert source == "ign-pnoa" and method == "GET" and url == "https://www.ign.es/wms-inspire/pnoa-ma"
        return answers.get(params["WIDTH"] + "x" + params["HEIGHT"], TINY_JPEG)

    monkeypatch.setattr(Fetcher, "_http", _http)
    return calls, answers


def test_plan_for_valencia():
    images = plan(VALENCIA)
    names = [im.file for im in images]
    assert names[:2] == ["far.jpg", "city.jpg"]
    assert names[2:] == [f"core_r{r}_c{c}.jpg" for r in range(3) for c in range(3)]
    far, city, core = images[0], images[1], images[2:]
    assert max(far.width, far.height) == 2048
    assert max(city.width, city.height) == 4096
    assert all(1 <= im.width <= 4096 and 1 <= im.height <= 4096 for im in images)
    # Coarsest first, finest last.
    res = [im.m_per_px for im in images]
    assert res[0] > res[1] > res[2] and len(set(res[2:])) == 1
    assert all(im.m_per_px == pytest.approx(0.25, abs=0.005) for im in core)
    assert core[0].width == core[0].height == 4000
    # The far image covers the bbox with a margin of half its size on each side.
    w, s, e, n = VALENCIA
    assert far.bounds[0] == pytest.approx(w - (e - w) / 2) and far.bounds[3] == pytest.approx(n + (n - s) / 2)
    assert list(city.bounds) == pytest.approx(VALENCIA)
    # The core grid is a square of about 3 km around the bbox centre, rows north to south.
    cw, cn = core[0].bounds[0], core[0].bounds[3]
    ce, cs = core[-1].bounds[2], core[-1].bounds[1]
    assert (cw + ce) / 2 == pytest.approx((w + e) / 2, abs=1e-6)
    assert (cs + cn) / 2 == pytest.approx((s + n) / 2, abs=1e-6)
    assert (cn - cs) * 110_574 == pytest.approx(3000, abs=1)
    assert core[0].bounds[1] == pytest.approx(core[3].bounds[3])
    assert core[0].bounds[2] == pytest.approx(core[1].bounds[0])
    params = city.params()
    assert params["CRS"] == "EPSG:4326" and params["STYLES"] == "" and params["FORMAT"] == "image/jpeg"
    assert params["BBOX"] == "39.2784496,-0.4325512,39.566609,-0.2725205"  # lat,lon in WMS 1.3.0


def test_in_spain():
    for lon, lat in [(-0.376, 39.47), (-3.70, 40.42), (2.17, 41.39), (-8.54, 42.88), (-6.97, 38.88),
                     (-5.98, 37.39), (2.65, 39.57), (-15.43, 28.12), (-16.25, 28.46), (-1.98, 43.32),
                     (-5.31, 35.89), (-2.94, 35.29)]:
        assert in_spain(lon, lat), (lon, lat)
    for lon, lat in [(-9.14, 38.72), (-8.61, 41.15), (-7.16, 38.88), (-8.43, 40.21), (1.52, 42.51),
                     (1.44, 43.60), (-1.47, 43.48), (2.35, 48.86), (-5.80, 35.77), (13.4, 52.5)]:
        assert not in_spain(lon, lat), (lon, lat)


def test_fetch_builds_the_ortho_part(tmp_path, fake_wms):
    calls, _ = fake_wms
    out = PnoaOrthoAdapter().run(ctx_for(tmp_path))
    assert out.skipped == []
    assert len(calls) == 11
    files = [f"ortho/{im.file}" for im in plan(VALENCIA)]
    assert set(out.city_parts) == set(files) | {"ortho"}
    assert all(out.city_parts[f] == TINY_JPEG for f in files)
    ortho = CityOrtho.model_validate(json.loads(out.city_parts["ortho"]))
    assert ortho.attribution == "PNOA CC BY 4.0 scne.es"
    assert [im.file for im in ortho.images] == [f.removeprefix("ortho/") for f in files]
    assert ortho.receipt_ids == [r.call_id for r in out.receipts]
    assert all(r.startswith("src_") for r in ortho.receipt_ids) and len(set(ortho.receipt_ids)) == 11
    assert all(r.license == "CC BY 4.0" and r.attribution == "PNOA CC BY 4.0 scne.es" and r.tool == "wms_getmap"
               for r in out.receipts)
    assert "no number" in ortho.note
    request = urllib.parse.urlsplit(ortho.images[1].request)
    assert dict(urllib.parse.parse_qsl(request.query, keep_blank_values=True))["LAYERS"] == "OI.OrthoimageCoverage"
    assert (tmp_path / "data" / "sourcelog.jsonl").read_text().count("ign-pnoa") == 11


def test_xml_error_is_skipped(tmp_path, fake_wms):
    _, answers = fake_wms
    city = plan(VALENCIA)[1]
    answers[f"{city.width}x{city.height}"] = WMS_ERROR
    out = PnoaOrthoAdapter().run(ctx_for(tmp_path))
    assert len(out.skipped) == 1 and out.skipped[0].startswith("city.jpg: the WMS answered with no JPEG")
    assert "ortho/city.jpg" not in out.city_parts
    ortho = CityOrtho.model_validate(json.loads(out.city_parts["ortho"]))
    assert "city.jpg" not in [im.file for im in ortho.images] and len(ortho.images) == 10


def test_every_image_failing_gives_no_part(tmp_path, monkeypatch):
    monkeypatch.setattr(Fetcher, "_http", lambda *a: WMS_ERROR)
    out = PnoaOrthoAdapter(core_km=0.5).run(ctx_for(tmp_path))
    assert out.city_parts == {}
    assert out.skipped[-1] == "no PNOA image could be fetched"


def test_download_cap(tmp_path, fake_wms):
    out = PnoaOrthoAdapter(max_bytes=2 * len(TINY_JPEG)).run(ctx_for(tmp_path))
    assert [k for k in out.city_parts if k != "ortho"] == ["ortho/far.jpg", "ortho/city.jpg"]
    assert "download cap" in out.skipped[0] and "core_r2_c2.jpg" in out.skipped[0]


def test_outside_spain_is_skipped(tmp_path, fake_wms):
    calls, _ = fake_wms
    lisbon = [-9.23, 38.69, -9.09, 38.80]
    out = PnoaOrthoAdapter().run(ctx_for(tmp_path, lisbon))
    assert out.skipped == ["not in Spain"] and out.city_parts == {} and calls == []


def test_registered():
    assert any(isinstance(a, PnoaOrthoAdapter) for a in registry.ADAPTERS)
    pnoa = next(a for a in registry.ADAPTERS if isinstance(a, PnoaOrthoAdapter))
    assert pnoa.key == "pnoa" and pnoa.replaces == ()


# --- pipeline -------------------------------------------------------------------------


class FakePnoa:
    key = "pnoa"
    title = "PNOA orthophotos (Spain)"
    replaces = ()

    def run(self, ctx):
        part = {"schema": 1, "source": "PNOA", "licence": "CC BY 4.0 scne.es",
                "attribution": "PNOA CC BY 4.0 scne.es", "fetched": "2026-12-06", "note": "picture",
                "receipt_ids": ["src_00000000000000bb"],
                "images": [{"file": "city.jpg", "bounds_lonlat": VALENCIA, "width": 2, "height": 2,
                            "m_per_px": 8.0, "request": "https://www.ign.es/wms-inspire/pnoa-ma?x"}]}
        return AdapterResult(city_parts={"ortho": json.dumps(part).encode(), "ortho/city.jpg": TINY_JPEG})


class NoOrtho:
    key = "none"
    title = "Nothing"
    replaces = ()

    def run(self, ctx):
        return AdapterResult()


def _run_pipeline(monkeypatch, tmp_path, adapters):
    from twin_api.pangeai.toolkit import ToolResult
    from twin_api.workflow import pipeline

    sentinel_calls = []

    def ortho_from_scene(*args, **kwargs):
        sentinel_calls.append(args)
        return ({"schema": 1, "source": "Sentinel-2"}, {"ortho/sentinel2.png": b"\x89PNG"}, [])

    meta = {"frame": {"origin": {"lon": -0.35, "lat": 39.42, "m_per_deg_lon": 86000.0,
                                 "m_per_deg_lat": 110574.0}}, "parts": {}}
    monkeypatch.setattr(registry, "ADAPTERS", adapters)
    monkeypatch.setattr(pipeline.city_build, "inputs_from_import", lambda *a: None)
    monkeypatch.setattr(pipeline.city_build, "build_parts", lambda inputs: {"meta": meta, "roads": {}})
    monkeypatch.setattr(pipeline.imagery, "ortho_from_scene", ortho_from_scene)
    monkeypatch.setattr(pipeline, "_agreement", lambda *a: None)
    monkeypatch.setattr(pipeline, "_analysis", lambda *a: None)
    scene = ToolResult(tool="find_scenes", args={}, status="finished", call_id="ddcfed174bfed339",
                       data_version=None, summary=None, payload={"scene": {"href": "https://example/TCI.tif"}},
                       retry_after_s=None, message=None)
    project = {"id": "valencia", "name": "Valencia", "boundary_ref": "b", "place": {"bbox": VALENCIA}}
    fetcher = Fetcher(tmp_path, mode="live", replay_root=None, min_interval_s=0)
    extras = pipeline.run_stages(project=project, boundary=None, results={"find_scenes": scene},
                                 feature_layers=[], check_numbers=[], progress=lambda s: None,
                                 workdir=Path(tmp_path), fetcher=fetcher, storage=SimpleNamespace(root=Path(tmp_path)))
    return extras, sentinel_calls


def test_pipeline_prefers_pnoa_over_sentinel(monkeypatch, tmp_path):
    extras, sentinel_calls = _run_pipeline(monkeypatch, tmp_path, [FakePnoa()])
    assert sentinel_calls == []
    assert json.loads(extras.city_parts["ortho"])["attribution"] == "PNOA CC BY 4.0 scne.es"
    assert extras.city_parts["ortho/city.jpg"] == TINY_JPEG
    assert "ortho/sentinel2.png" not in extras.city_parts
    assert "meta" in extras.city_parts and "roads" in extras.city_parts


def test_pipeline_uses_sentinel_without_pnoa(monkeypatch, tmp_path):
    extras, sentinel_calls = _run_pipeline(monkeypatch, tmp_path, [NoOrtho()])
    assert len(sentinel_calls) == 1
    assert json.loads(extras.city_parts["ortho"])["source"] == "Sentinel-2"
    assert "ortho/sentinel2.png" in extras.city_parts


def test_core_follows_the_densest_built_up_area():
    from twin_api.opendata.pnoa import plan

    images = plan([-0.4325512, 39.2784496, -0.2725205, 39.566609], 3.0, focus=(-0.3763, 39.4699))
    core = [im for im in images if im.file.startswith("core_")]
    west = min(im.bounds[0] for im in core)
    east = max(im.bounds[2] for im in core)
    south = min(im.bounds[1] for im in core)
    north = max(im.bounds[3] for im in core)
    assert west < -0.3763 < east and south < 39.4699 < north


def test_built_focus_picks_the_densest_cell(tmp_path):
    import json

    from twin_api.workflow.pipeline import built_focus

    def square(lon, lat):
        return {"type": "Feature", "properties": {}, "geometry": {"type": "Polygon", "coordinates": [[
            [lon, lat], [lon + 1e-4, lat], [lon + 1e-4, lat + 1e-4], [lon, lat]]]}}

    feats = [square(-0.3763 + i * 1e-4, 39.4699) for i in range(20)] + [square(-0.40, 39.30)]
    path = tmp_path / "b.geojson"
    path.write_text(json.dumps({"type": "FeatureCollection", "features": feats}))

    class R:
        files = [path]
        call_id = "x"

    lon, lat = built_focus({"features.buildings": R()})
    assert abs(lon - -0.375) < 0.006 and abs(lat - 39.465) < 0.006
