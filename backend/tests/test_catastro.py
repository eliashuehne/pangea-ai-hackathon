"""Catastro INSPIRE buildings adapter, run offline on a small zip in tmp_path.

The first run answers the adapter's requests from fixture bytes (``Fetcher._http``
is replaced) in live mode; a second run in replay mode must find every request in
tmp_path/data/sourcelog.jsonl and give identical receipts, as in test_opendata.py.
"""

import io
import json
import zipfile

import pytest

from twin_api.city import build as city_build
from twin_api.city.models import MODELS
from twin_api.opendata import Context, Fetcher, FetchError
from twin_api.opendata.catastro import (
    NATIONAL_FEED,
    CatastroAdapter,
    epsg_of,
    in_spain,
    iter_features,
    parse_feed,
    pick_municipalities,
    province_feed_url,
    read_parts_file,
)
from twin_api.opendata.registry import ADAPTERS

BBOX = [-0.39, 39.50, -0.36, 39.53]
PROVINCE_URL = "https://www.catastro.hacienda.gob.es/INSPIRE/buildings/46/ES.SDGC.bu.atom_46.xml"
ZIP_URL = "https://www.catastro.hacienda.gob.es/INSPIRE/Buildings/46/46900-VALENCIA/A.ES.SDGC.BU.46900.zip"

NS = ('xmlns:gml="http://www.opengis.net/gml/3.2" '
      'xmlns:bu-ext2d="http://inspire.jrc.ec.europa.eu/schemas/bu-ext2d/2.0" '
      'xmlns:bu-core2d="http://inspire.jrc.ec.europa.eu/schemas/bu-core2d/2.0" '
      'xmlns:base="urn:x-inspire:specification:gmlas:BaseTypes:3.2" '
      'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"')


def rect(x0, y0, x1, y1):
    return [x0, y0, x1, y0, x1, y1, x0, y1, x0, y0]


def geometry(exterior, interiors=()):
    def ring(tag, pts):
        pos = " ".join(f"{v}" for v in pts)
        return (f"<gml:{tag}><gml:LinearRing><gml:posList srsDimension=\"2\" count=\"{len(pts) // 2}\">"
                f"{pos}</gml:posList></gml:LinearRing></gml:{tag}>")
    rings = ring("exterior", exterior) + "".join(ring("interior", r) for r in interiors)
    return ("<bu-ext2d:geometry><bu-core2d:BuildingGeometry><bu-core2d:geometry>"
            "<gml:Surface gml:id=\"s1\" srsName=\"urn:ogc:def:crs:EPSG::25830\"><gml:patches><gml:PolygonPatch>"
            f"{rings}</gml:PolygonPatch></gml:patches></gml:Surface></bu-core2d:geometry>"
            "</bu-core2d:BuildingGeometry></bu-ext2d:geometry>")


def building(ref, ext, use, dwellings, area, year, interiors=()):
    return (
        f'<gml:featureMember><bu-ext2d:Building gml:id="ES.SDGC.BU.{ref}">'
        "<bu-core2d:conditionOfConstruction>functional</bu-core2d:conditionOfConstruction>"
        "<bu-core2d:dateOfConstruction><bu-core2d:DateOfEvent>"
        f"<bu-core2d:beginning>{year}-01-01T00:00:00</bu-core2d:beginning>"
        "</bu-core2d:DateOfEvent></bu-core2d:dateOfConstruction>"
        f"<bu-core2d:inspireId><base:Identifier><base:localId>{ref}</base:localId>"
        "<base:namespace>ES.SDGC.BU</base:namespace></base:Identifier></bu-core2d:inspireId>"
        f"{geometry(ext, interiors)}"
        f"<bu-ext2d:currentUse>{use}</bu-ext2d:currentUse>"
        f"<bu-ext2d:numberOfBuildingUnits>{dwellings + 1}</bu-ext2d:numberOfBuildingUnits>"
        f"<bu-ext2d:numberOfDwellings>{dwellings}</bu-ext2d:numberOfDwellings>"
        '<bu-ext2d:numberOfFloorsAboveGround xsi:nil="true" nilReason="other:unpopulated">'
        "</bu-ext2d:numberOfFloorsAboveGround>"
        "<bu-ext2d:officialArea><bu-ext2d:OfficialArea>"
        "<bu-ext2d:officialAreaReference>grossFloorArea</bu-ext2d:officialAreaReference>"
        f'<bu-ext2d:value uom="m2">{area}</bu-ext2d:value></bu-ext2d:OfficialArea></bu-ext2d:officialArea>'
        "</bu-ext2d:Building></gml:featureMember>"
    )


def part(ref, n, ext, floors, interiors=()):
    return (
        f'<gml:featureMember><bu-ext2d:BuildingPart gml:id="ES.SDGC.BU.{ref}_part{n}">'
        f"<bu-core2d:inspireId><base:Identifier><base:localId>{ref}_part{n}</base:localId>"
        "</base:Identifier></bu-core2d:inspireId>"
        f"{geometry(ext, interiors)}"
        f"<bu-ext2d:numberOfFloorsAboveGround>{floors}</bu-ext2d:numberOfFloorsAboveGround>"
        '<bu-ext2d:heightBelowGround uom="m">0</bu-ext2d:heightBelowGround>'
        "<bu-ext2d:numberOfFloorsBelowGround>0</bu-ext2d:numberOfFloorsBelowGround>"
        "</bu-ext2d:BuildingPart></gml:featureMember>"
    )


def collection(members):
    return (f'<?xml version="1.0" encoding="ISO-8859-1"?>\n<gml:FeatureCollection {NS} gml:id="ES.SDGC.BU">'
            + "".join(members) + "</gml:FeatureCollection>").encode("iso-8859-1")


A = rect(725590, 4377130, 725610, 4377150)
B = rect(725650, 4377150, 725670, 4377170)
B_HOLE = rect(725657, 4377157, 725663, 4377163)
C = rect(735590, 4377130, 735600, 4377140)  # about 10 km east: outside the bbox


def fixture_zip():
    buildings = collection([
        building("000100100YJ27F", A, "1_residential", 6, 1201, 1890),
        building("000200200YJ27F", B, "4_2_retail", 0, 300, 1975, [B_HOLE]),
        building("000300300YJ37F", C, "1_residential", 2, 90, 2001),
    ])
    parts = collection([
        part("000100100YJ27F", 1, rect(725590, 4377130, 725598, 4377150), 1),
        part("000100100YJ27F", 2, rect(725598, 4377130, 725610, 4377150), 4),
        part("000200200YJ27F", 1, B, 2, [B_HOLE]),
        part("000300300YJ37F", 1, C, 7),
    ])
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("A.ES.SDGC.BU.46900.building.gml", buildings)
        zf.writestr("A.ES.SDGC.BU.46900.buildingpart.gml", parts)
        zf.writestr("A.ES.SDGC.BU.46900.otherconstruction.gml", collection([]))
    return buf.getvalue()


ATOM = ('<?xml version="1.0" encoding="UTF-8"?>\n<feed xmlns="http://www.w3.org/2005/Atom" '
        'xmlns:georss="http://www.georss.org/georss" xmlns:inspire_dls="http://inspire.ec.europa.eu/schemas/'
        'inspire_dls/1.0">\n<title>Catastro</title>\n{}</feed>')


def national_feed(with_bbox=True):
    def entry(code, name, box):
        geo = f"<georss:polygon>{box}</georss:polygon>" if with_bbox else ""
        return (f"<entry><title>Territorial office {code} {name}</title>"
                f"<link rel=\"alternate\" type=\"application/atom+xml\" href=\"https://www.catastro.hacienda.gob.es/"
                f"INSPIRE/buildings/{code}/ES.SDGC.bu.atom_{code}.xml\"/>"
                f"<id>https://www.catastro.hacienda.gob.es/INSPIRE/buildings/{code}/ES.SDGC.bu.atom_{code}.xml</id>"
                f"{geo}</entry>\n")
    return ATOM.format(
        entry("28", "Madrid", "39.88 -4.58 39.88 -3.05 41.17 -3.05 41.17 -4.58 39.88 -4.58")
        + entry("46", "Valencia", "38.68 -1.53 38.68 0.03 40.21 0.03 40.21 -1.53 38.68 -1.53")
    ).encode()


def province_feed():
    def entry(code, name, poly=None, box=None):
        geo = f"<georss:polygon>{poly}</georss:polygon>" if poly else f"<georss:box>{box}</georss:box>"
        return (f"<entry><title>{code}-{name}</title><link rel=\"enclosure\" type=\"application/zip\" "
                f"href=\"https://www.catastro.hacienda.gob.es/INSPIRE/Buildings/46/{code}-{name}/"
                f"A.ES.SDGC.BU.{code}.zip\" length=\"1\"/><id>{code}</id>{geo}</entry>\n")
    return ATOM.format(
        entry("46900", "VALENCIA", poly="39.2791 -0.4427 39.2791 -0.2647 39.5675 -0.2647 39.5675 -0.4427 "
                                        "39.2791 -0.4427")
        + entry("46190", "PATERNA", box="39.49 -0.50 39.51 -0.38")  # covers 1/9 of the bbox: too little
        + entry("46001", "ADEMUZ", box="40.0 -1.3 40.2 -1.1")
    ).encode()


@pytest.fixture
def fake_http(monkeypatch):
    calls = []
    state = {"with_bbox": True}
    body = fixture_zip()

    def _http(self, source, method, url, params, body_, headers):
        calls.append(url)
        if url == NATIONAL_FEED:
            return national_feed(state["with_bbox"])
        if url.endswith("atom_46.xml"):
            return province_feed()
        if url.endswith("atom_28.xml"):
            return ATOM.format("").encode()
        if url == ZIP_URL:
            return body
        raise FetchError(f"{source}: HTTP 404 from {url}")

    monkeypatch.setattr(Fetcher, "_http", _http)
    return calls, state


def ctx_for(tmp_path, mode, bbox=BBOX, boundary=None):
    fetcher = Fetcher(tmp_path, mode=mode, replay_root=None, min_interval_s=0)
    return Context(project_id="vlc", name="Valencia", bbox=bbox, boundary=boundary, fetcher=fetcher,
                   workdir=tmp_path / "work")


def test_in_spain():
    def box(lon, lat):
        return [lon - 0.05, lat - 0.05, lon + 0.05, lat + 0.05]
    for lon, lat in [(-0.376, 39.47), (-3.70, 40.42), (2.17, 41.39), (-15.43, 28.12), (2.65, 39.57),
                     (-8.72, 42.24), (-6.97, 38.88), (-5.98, 37.39), (-7.40, 37.20)]:
        assert in_spain(box(lon, lat)), (lon, lat)
    for lon, lat in [(-9.14, 38.72), (-8.61, 41.15), (1.52, 42.51), (13.4, 52.5), (2.89, 42.69),
                     (-1.48, 43.49), (-5.80, 35.77)]:
        assert not in_spain(box(lon, lat)), (lon, lat)


def test_feed_parsing():
    provinces = parse_feed(national_feed())
    assert [p.bbox for p in provinces][1] == (-1.53, 38.68, 0.03, 40.21)
    assert province_feed_url(provinces[1]) == PROVINCE_URL
    bare = parse_feed(national_feed(with_bbox=False))
    assert bare[1].bbox is None and province_feed_url(bare[1]) == PROVINCE_URL

    munis = parse_feed(province_feed())
    assert munis[0].title == "46900-VALENCIA" and munis[0].links == [ZIP_URL]
    assert munis[0].bbox == (-0.4427, 39.2791, -0.2647, 39.5675)
    assert munis[1].bbox == (-0.50, 39.49, -0.38, 39.51)  # georss:box, latitude first
    picked = pick_municipalities(munis, tuple(BBOX))
    assert [(m.ine, m.cover) for m in picked] == [("46900", 1.0)]
    assert epsg_of("urn:ogc:def:crs:EPSG::25830") == 25830
    assert epsg_of("http://www.opengis.net/def/crs/EPSG/0/4083") == 4083


def test_gml_streaming():
    with zipfile.ZipFile(io.BytesIO(fixture_zip())) as zf:
        with zf.open("A.ES.SDGC.BU.46900.building.gml") as fh:
            feats = list(iter_features(fh, ("Building",)))
    assert [f.gml_id for f in feats] == ["ES.SDGC.BU.000100100YJ27F", "ES.SDGC.BU.000200200YJ27F",
                                         "ES.SDGC.BU.000300300YJ37F"]
    a, b = feats[0], feats[1]
    assert a.fields["localId"] == "000100100YJ27F" and a.fields["numberOfFloorsAboveGround"] is None
    assert a.fields["officialArea"] == "1201" and a.fields["beginning"].startswith("1890")
    assert a.srs == "urn:ogc:def:crs:EPSG::25830"
    assert len(b.polygons) == 1 and len(b.polygons[0]) == 2  # exterior and one interior ring


def test_adapter_live_then_replay(tmp_path, fake_http):
    calls, _ = fake_http
    live = CatastroAdapter().run(ctx_for(tmp_path, "live"))
    assert live.skipped == []
    assert calls == [NATIONAL_FEED, PROVINCE_URL, ZIP_URL]  # Madrid's bbox does not overlap
    assert len(live.receipts) == 3
    zip_receipt = live.receipts[-1]
    assert zip_receipt.files[0]["path"].endswith("catastro_46900.zip")
    assert zip_receipt.license == "Catastro: free use with attribution"
    assert zip_receipt.attribution == "Dirección General del Catastro (Ministerio de Hacienda)"
    assert zip_receipt.source == "catastro-inspire"

    layer = live.layers[0]
    assert layer.key == "es.catastro.buildings" and layer.title == "Buildings (Catastro)"
    assert layer.receipt_ids == [zip_receipt.call_id]
    feats = json.loads(layer.path.read_text())["features"]
    assert [f["properties"]["ref"] for f in feats] == ["000100100YJ27F", "000200200YJ27F"]
    a, b = (f["properties"] for f in feats)
    assert a == {"ref": "000100100YJ27F", "use": "1_residential", "dwellings": 6, "units": 7,
                 "floor_area_m2": 1201, "year_built": 1890, "floors_max": 4, "height_m": 12.0,
                 "condition": "functional"}
    assert b["floors_max"] == 2 and b["year_built"] == 1975
    lon, lat = feats[0]["geometry"]["coordinates"][0][0]
    assert lon == pytest.approx(-0.376, abs=0.002) and lat == pytest.approx(39.514, abs=0.002)
    assert len(str(lon).split(".")[1]) <= 6
    assert len(feats[1]["geometry"]["coordinates"]) == 2  # the courtyard stays a hole

    asset = live.assets[0]
    assert (asset.key, asset.kind, asset.media_type) == ("catastro.parts", "geojson", "application/geo+json")
    assert asset.path.name == "es.catastro.parts.geojson"
    parts = list(read_parts_file(asset.path))
    assert json.loads(asset.path.read_text())["features"] == parts  # valid GeoJSON as a whole
    assert [p["properties"] for p in parts] == [
        {"ref": "000100100YJ27F_part1", "floors": 1, "building": "000100100YJ27F"},
        {"ref": "000100100YJ27F_part2", "floors": 4, "building": "000100100YJ27F"},
        {"ref": "000200200YJ27F_part1", "floors": 2, "building": "000200200YJ27F"},
    ]

    nums = {n["id"]: n for n in live.numbers}
    assert nums["vlc.catastro.buildings.count"]["value"] == 2
    assert nums["vlc.catastro.dwellings.total"]["value"] == 6
    assert nums["vlc.catastro.floor_area_m2.total"]["value"] == 1501
    assert nums["vlc.catastro.floors.median"]["value"] == 3
    assert nums["vlc.catastro.year_built.median"]["value"] == 1932.5
    assert nums["vlc.catastro.residential.share"]["value"] == 0.5
    for n in nums.values():
        assert n["call_id"] == zip_receipt.call_id and n["source"]["kind"] == "open_data"
        assert "Catastro INSPIRE" in n["text"] and zip_receipt.ts_utc[:10] in n["text"]
        assert "\u2014" not in n["text"]

    calls.clear()
    replay = CatastroAdapter().run(ctx_for(tmp_path, "replay"))
    assert calls == []
    assert [r.call_id for r in replay.receipts] == [r.call_id for r in live.receipts]
    assert [n["value"] for n in replay.numbers] == [n["value"] for n in live.numbers]


def test_adapter_boundary_clip(tmp_path, fake_http):
    # A boundary around building B only.
    boundary = {"type": "Polygon", "coordinates": [[[-0.3755, 39.5140], [-0.3745, 39.5140], [-0.3745, 39.5160],
                                                    [-0.3755, 39.5160], [-0.3755, 39.5140]]]}
    res = CatastroAdapter().run(ctx_for(tmp_path, "live", boundary=boundary))
    feats = json.loads(res.layers[0].path.read_text())["features"]
    assert [f["properties"]["ref"] for f in feats] == ["000200200YJ27F"]
    assert "boundary" in res.numbers[0]["text"]


def test_national_feed_without_bboxes(tmp_path, fake_http):
    calls, state = fake_http
    state["with_bbox"] = False
    res = CatastroAdapter().run(ctx_for(tmp_path, "live"))
    assert res.layers and calls[1].endswith("atom_28.xml") and calls[2] == PROVINCE_URL


def test_not_in_spain(tmp_path, fake_http):
    calls, _ = fake_http
    res = CatastroAdapter().run(ctx_for(tmp_path, "live", bbox=[-9.2, 38.7, -9.1, 38.8]))
    assert res.skipped == ["not in Spain"] and res.layers == [] and calls == []


def test_registered():
    assert "catastro" in [a.key for a in ADAPTERS]


def test_city_heights_from_catastro(tmp_path, fake_http):
    res = CatastroAdapter().run(ctx_for(tmp_path, "live"))
    parts_asset = res.assets[0]
    layer = json.loads(res.layers[0].path.read_text())["features"]
    # PangeAI footprints: the two Catastro outlines without heights, plus one with num_floors.
    pangeai = [{"type": "Feature", "properties": {}, "geometry": {"type": "Polygon",
                                                                   "coordinates": [f["geometry"]["coordinates"][0]]}}
               for f in layer]
    pangeai.append({"type": "Feature", "properties": {"num_floors": 2}, "geometry": {
        "type": "Polygon", "coordinates": [[[-0.37, 39.52], [-0.3698, 39.52], [-0.3698, 39.5202],
                                            [-0.37, 39.5202], [-0.37, 39.52]]]}})
    path = tmp_path / "b.geojson"
    path.write_text(json.dumps({"type": "FeatureCollection", "features": pangeai}))
    buildings = city_build.Source(path, ["bbbb000000000001"])
    parts = city_build.Source(parts_asset.path, list(parts_asset.receipt_ids))

    inputs = city_build.inputs_from_import("vlc", "ref", BBOX, {
        "features.buildings": type("R", (), {"files": [path], "call_id": "bbbb000000000001"})()},
        None, {"catastro.parts": parts})
    assert inputs.catastro_parts is parts

    out = city_build.build_parts(city_build.CityInputs("vlc", "ref", BBOX, buildings, catastro_parts=parts))
    b = out["buildings"]
    # A's centroid lies in its 4-floor part; B's centroid lies in the courtyard, so it falls back.
    assert [row[0] for row in b["buildings"]] == [12.8, city_build.FLOOR_HEIGHT_M, 6.4]
    assert b["height_sources"] == {"height_m": 0, "num_floors": 1, "building_height_100m": 0,
                                   "catastro": 1, "default": 1}
    assert b["receipt_ids"] == ["bbbb000000000001", *parts.receipt_ids]
    assert "Catastro" in b["note"]
    MODELS["buildings"].model_validate(b)

    plain = city_build.build_parts(city_build.CityInputs("vlc", "ref", BBOX, buildings))["buildings"]
    assert "catastro" not in plain["height_sources"] and plain["receipt_ids"] == ["bbbb000000000001"]


def test_pick_municipalities_has_no_fixed_count():
    """A metro area of many small municipalities keeps all of them that lie mostly inside it."""
    from twin_api.opendata.catastro import FeedEntry

    big = (-1.0, 39.0, 1.0, 41.0)
    entries = []
    for i in range(20):
        w = -1.0 + i * 0.1
        entries.append(FeedEntry(id=f"{46000 + i}", title=f"{46000 + i}-M{i}", links=[f"https://x/{46000 + i}.zip"],
                                 bbox=(w, 39.5, w + 0.08, 39.6)))
    picked = pick_municipalities(entries, big)
    assert len(picked) == 20
