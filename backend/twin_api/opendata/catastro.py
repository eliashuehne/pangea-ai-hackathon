"""Buildings of the Spanish cadastre (Catastro INSPIRE download service).

The Dirección General del Catastro publishes every building of Spain outside the
Basque Country and Navarre as INSPIRE GML, one zip per municipality, listed in ATOM
feeds:

- the national feed ``ES.SDGC.BU.atom.xml`` lists one entry per province, linking
  the province feed ``<PP>/ES.SDGC.bu.atom_<PP>.xml``;
- a province feed lists one entry per municipality with a bbox (``georss:polygon``
  or ``georss:box``, latitude first) and a link to ``A.ES.SDGC.BU.<INE>.zip``.

The adapter runs only for projects whose bbox centre lies in Spain (rough boxes for
the mainland, the Balearic and Canary Islands, Ceuta and Melilla, without Portugal,
Andorra and France). It takes the provinces whose bbox overlaps the project bbox
(every province in feed order, until one has a match, when the national feed has no
bboxes), then the municipalities whose bbox covers at least 20 % of the project
bbox, at most six, largest cover first.

Each zip holds ``A.ES.SDGC.BU.<INE>.building.gml`` and ``...buildingpart.gml``
(GML 3.2, bu-ext2d 2.0, projected in the ETRS89 UTM zone named by ``srsName``,
EPSG:25829, 25830 or 25831, or REGCAN95 EPSG:4083 in the Canaries). Both members are
read straight from the zip with ``iterparse`` and cleared after each feature, so
Valencia (36 MB zip, 180 MB and 563 MB of GML) streams in constant memory. A
feature is kept when its bbox intersects the project bbox and, when the project has
a boundary, its centroid lies inside the boundary.

Outputs:

- layer ``es.catastro.buildings``: building footprints in lon/lat (6 decimals) with
  ``ref`` (cadastral reference), ``use`` (INSPIRE currentUse code such as
  ``1_residential``), ``dwellings``, ``units``, ``floor_area_m2`` (official gross floor
  area), ``year_built``, ``floors_max`` (the most floors above ground of the
  building's parts), ``height_m`` and ``condition``. ``height_m`` is ``floors_max``
  times 3.0 m, an assumed storey height: Catastro records floors, not heights.
- asset ``catastro.parts``: every building part as GeoJSON with ``ref``, ``floors``
  (floors above ground) and ``building`` (the cadastral reference of its building),
  written one feature per line so the city build can stream it.
- numbers: building count, dwellings, floor area, median floors, median year of
  construction and the residential share.

Projection to EPSG:4326 uses pyproj (dependency group ``lidar`` of the backend).
"""

from __future__ import annotations

import io
import json
import re
import statistics
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Any, Iterator

from .base import AdapterResult, AssetOut, Context, LayerOut, source_number
from .fetch import Fetcher, FetchError, SourceReceipt
from .geo import Clip

NATIONAL_FEED = "https://www.catastro.hacienda.gob.es/INSPIRE/buildings/ES.SDGC.BU.atom.xml"
PROVINCE_FEED = "https://www.catastro.hacienda.gob.es/INSPIRE/buildings/{pp}/ES.SDGC.bu.atom_{pp}.xml"
SOURCE = "catastro-inspire"
LICENSE = "Catastro: free use with attribution"
ATTRIBUTION = "Dirección General del Catastro (Ministerio de Hacienda)"
LAYER_KEY = "es.catastro.buildings"
LAYER_TITLE = "Buildings (Catastro)"
PARTS_KEY = "catastro.parts"
STOREY_HEIGHT_M = 3.0  # assumed height of one floor above ground for height_m
MIN_COVER = 0.2  # share of the project bbox a municipality must cover ...
MIN_INSIDE = 0.5  # ... or share of the municipality's own bbox that lies inside the project bbox

Box = tuple[float, float, float, float]  # west, south, east, north

# Rough boxes (west, south, east, north) of Spain and of its neighbours inside them.
SPAIN_BOXES: list[Box] = [
    (-9.4, 35.9, 3.4, 43.85),  # mainland
    (1.1, 38.6, 4.4, 40.15),  # Balearic Islands
    (-18.2, 27.6, -13.3, 29.5),  # Canary Islands
    (-5.40, 35.86, -5.27, 35.93),  # Ceuta
    (-2.97, 35.26, -2.92, 35.32),  # Melilla
]
NOT_SPAIN_BOXES: list[Box] = [
    (-9.6, 36.9, -7.45, 41.9),  # Portugal, west of the Guadiana
    (-7.45, 38.2, -7.0, 41.9),  # Portugal, Alentejo and Beira border strip
    (-7.0, 40.8, -6.3, 41.95),  # Portugal, Trás-os-Montes
    (-8.25, 41.8, -6.3, 42.16),  # Portugal, north of the Douro up to the Minho
    (1.40, 42.42, 1.79, 42.66),  # Andorra
    (-1.8, 43.4, 3.5, 44.0),  # France, Aquitaine coast
    (-1.3, 43.05, 3.5, 43.4),  # France, north of the western Pyrenees
    (0.0, 42.86, 1.8, 43.05),  # France, Ariège
    (1.8, 42.45, 3.5, 43.05),  # France, Roussillon
]


def _in(box: Box, lon: float, lat: float) -> bool:
    return box[0] <= lon <= box[2] and box[1] <= lat <= box[3]


def in_spain(bbox: list[float]) -> bool:
    """True when the centre of a west, south, east, north bbox lies in the rough boxes of Spain."""
    lon, lat = (bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2
    if any(_in(b, lon, lat) for b in NOT_SPAIN_BOXES):
        return False
    return any(_in(b, lon, lat) for b in SPAIN_BOXES)


# ---------------------------------------------------------------- ATOM feeds

def _local(tag: Any) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


@dataclass
class FeedEntry:
    title: str
    id: str
    links: list[str]
    bbox: Box | None  # west, south, east, north


def _floats(text: str | None) -> list[float]:
    out = []
    for tok in (text or "").replace(",", " ").split():
        try:
            out.append(float(tok))
        except ValueError:
            return []
    return out


def _georss_bbox(entry: ET.Element) -> Box | None:
    """bbox of georss:polygon (lat lon pairs), georss:box (lat lon lat lon) or a gml:Envelope."""
    for el in entry.iter():
        name = _local(el.tag)
        if name == "polygon":
            v = _floats(el.text)
            if len(v) >= 4 and len(v) % 2 == 0:
                lats, lons = v[0::2], v[1::2]
                return min(lons), min(lats), max(lons), max(lats)
        elif name == "box":
            v = _floats(el.text)
            if len(v) == 4:
                return min(v[1], v[3]), min(v[0], v[2]), max(v[1], v[3]), max(v[0], v[2])
        elif name == "Envelope":
            lower = upper = None
            for child in el:
                if _local(child.tag) == "lowerCorner":
                    lower = _floats(child.text)
                elif _local(child.tag) == "upperCorner":
                    upper = _floats(child.text)
            if lower and upper and len(lower) == 2 and len(upper) == 2:
                return min(lower[1], upper[1]), min(lower[0], upper[0]), max(lower[1], upper[1]), \
                    max(lower[0], upper[0])
    return None


def parse_feed(data: bytes) -> list[FeedEntry]:
    """Entries of an ATOM feed: title, id, every link href (any rel) and the bbox, if any."""
    root = ET.fromstring(data)
    out = []
    for entry in root.iter():
        if _local(entry.tag) != "entry":
            continue
        title = ident = ""
        links: list[str] = []
        for child in entry:
            name = _local(child.tag)
            if name == "title":
                title = (child.text or "").strip()
            elif name == "id":
                ident = (child.text or "").strip()
            elif name == "link" and child.get("href"):
                links.append(child.get("href", "").strip())
        out.append(FeedEntry(title=title, id=ident, links=links, bbox=_georss_bbox(entry)))
    return out


def overlap_share(a: Box, b: Box) -> float:
    """Area of the intersection of boxes a and b as a share of b's area (in degrees)."""
    w, s = max(a[0], b[0]), max(a[1], b[1])
    e, n = min(a[2], b[2]), min(a[3], b[3])
    area_b = (b[2] - b[0]) * (b[3] - b[1])
    if e <= w or n <= s or area_b <= 0:
        return 0.0
    return (e - w) * (n - s) / area_b


def province_feed_url(entry: FeedEntry) -> str | None:
    """The province feed of a national feed entry: its .xml link, else built from a two-digit code."""
    for href in entry.links:
        if href.lower().split("?")[0].endswith(".xml"):
            return href
    for text in [*entry.links, entry.id, entry.title]:
        m = re.search(r"(?:atom_|/buildings/)(\d{2})(?:\D|$)", text, re.IGNORECASE) or \
            re.match(r"\s*(\d{2})\b", text)
        if m:
            return PROVINCE_FEED.format(pp=m.group(1))
    return None


def zip_link(entry: FeedEntry) -> str | None:
    for href in entry.links:
        if href.lower().split("?")[0].endswith(".zip"):
            return href
    return None


def ine_code(entry: FeedEntry, href: str) -> str:
    """Five-digit INE municipality code from the zip name or the title (``46900-VALENCIA``)."""
    for text in (href, entry.title, entry.id):
        m = re.search(r"BU\.(\d{5})\.zip", text, re.IGNORECASE) or re.search(r"(?<!\d)(\d{5})(?!\d)", text)
        if m:
            return m.group(1)
    return re.sub(r"[^A-Za-z0-9]+", "-", entry.title)[:20] or "unknown"


@dataclass
class Municipality:
    ine: str
    title: str
    url: str
    cover: float


def pick_municipalities(entries: list[FeedEntry], bbox: Box) -> list[Municipality]:
    """Municipalities that cover at least MIN_COVER of the project bbox or lie mostly inside it.

    No fixed count: a metropolitan area made of many small municipalities gets all of them,
    a city that is one large municipality gets one.
    """
    found = []
    for entry in entries:
        href = zip_link(entry)
        if not href or entry.bbox is None:
            continue
        cover = overlap_share(entry.bbox, bbox)
        if cover >= MIN_COVER or overlap_share(bbox, entry.bbox) >= MIN_INSIDE:
            found.append(Municipality(ine_code(entry, href), entry.title, href, cover))
    found.sort(key=lambda m: (-m.cover, m.ine))
    return found


# ---------------------------------------------------------------- GML

@dataclass
class GmlFeature:
    kind: str  # Building or BuildingPart
    gml_id: str
    fields: dict[str, str | None]
    polygons: list[list[list[float]]]  # polygons of rings of flat x y lists, exterior first
    srs: str | None


SIMPLE_FIELDS = {"localId", "currentUse", "numberOfBuildingUnits", "numberOfDwellings",
                 "numberOfFloorsAboveGround", "numberOfFloorsBelowGround", "heightBelowGround",
                 "conditionOfConstruction"}


def _poslist(ring_el: ET.Element) -> list[float]:
    """Flat x y list of a gml:LinearRing (posList, or a run of gml:pos)."""
    for el in ring_el.iter():
        if _local(el.tag) == "posList":
            dim = int(el.get("srsDimension") or 2)
            v = _floats(el.text)
            if dim == 2:
                return v
            return [c for i in range(0, len(v) - dim + 1, dim) for c in v[i:i + 2]]
    out: list[float] = []
    for el in ring_el.iter():
        if _local(el.tag) == "pos":
            out.extend(_floats(el.text)[:2])
    return out


def _feature_of(elem: ET.Element, kind: str) -> GmlFeature:
    fields: dict[str, str | None] = {}
    polygons: list[list[list[float]]] = []
    srs = None
    gml_id = ""
    for k, v in elem.attrib.items():
        if _local(k) == "id":
            gml_id = v
    for el in elem.iter():
        name = _local(el.tag)
        if name in SIMPLE_FIELDS:
            if name not in fields:
                fields[name] = (el.text or "").strip() or None
        elif name == "value" and "officialArea" not in fields:
            fields["officialArea"] = (el.text or "").strip() or None
        elif name in ("beginning", "end") and name not in fields:
            fields[name] = (el.text or "").strip() or None
        elif name in ("Surface", "MultiSurface", "Polygon") and srs is None:
            srs = el.get("srsName")
        if name in ("PolygonPatch", "Polygon"):
            rings: list[list[float]] = []
            for child in el:
                cname = _local(child.tag)
                if cname in ("exterior", "interior"):
                    pts = _poslist(child)
                    if len(pts) >= 6:
                        if cname == "exterior":
                            rings.insert(0, pts)
                        else:
                            rings.append(pts)
            if rings:
                polygons.append(rings)
    return GmlFeature(kind, gml_id, fields, polygons, srs)


def iter_features(fh: IO[bytes], kinds: tuple[str, ...] = ("Building", "BuildingPart")) -> Iterator[GmlFeature]:
    """Stream the features of a Catastro GML member, clearing each one after use."""
    root = None
    for event, elem in ET.iterparse(fh, events=("start", "end")):
        if event == "start":
            if root is None:
                root = elem
            continue
        name = _local(elem.tag)
        if name in kinds:
            # A Building nested in another feature does not occur in Catastro files.
            yield _feature_of(elem, name)
            elem.clear()
            if root is not None:
                root.clear()


def epsg_of(srs: str | None) -> int | None:
    m = re.search(r"EPSG(?:::|:|/)(?:[\d.]*[:/])?(\d{4,5})\s*$", srs or "", re.IGNORECASE)
    return int(m.group(1)) if m else None


def _int(v: str | None) -> int | None:
    try:
        return int(float(v)) if v not in (None, "") else None
    except ValueError:
        return None


def _num(v: str | None) -> float | int | None:
    try:
        f = float(v) if v not in (None, "") else None
    except ValueError:
        return None
    if f is None:
        return None
    return int(f) if f.is_integer() else f


def _year(v: str | None) -> int | None:
    m = re.match(r"\s*(\d{4})", v or "")
    return int(m.group(1)) if m else None


def _ref(gml_id: str, local_id: str | None) -> str:
    if local_id:
        return local_id
    return gml_id.split("ES.SDGC.BU.", 1)[-1]


class Projector:
    """EPSG:<code> to lon/lat through pyproj, with the project bbox in the source CRS."""

    def __init__(self, epsg: int, bbox: list[float]) -> None:
        from pyproj import Transformer

        self.to_ll = Transformer.from_crs(epsg, 4326, always_xy=True)
        to_src = Transformer.from_crs(4326, epsg, always_xy=True)
        w, s, e, n = bbox
        lons = [w + (e - w) * i / 8 for i in range(9)]
        lats = [s + (n - s) * i / 8 for i in range(9)]
        xs, ys = to_src.transform([lo for lo in lons for _ in lats], [la for _ in lons for la in lats])
        pad = 50.0
        self.src_box = (min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)

    def maybe_inside(self, xmin: float, ymin: float, xmax: float, ymax: float) -> bool:
        b = self.src_box
        return xmin <= b[2] and xmax >= b[0] and ymin <= b[3] and ymax >= b[1]

    def ring(self, flat: list[float]) -> list[list[float]]:
        lons, lats = self.to_ll.transform(flat[0::2], flat[1::2])
        return [[round(lo, 6), round(la, 6)] for lo, la in zip(lons, lats)]


def _close(ring: list[list[float]]) -> list[list[float]]:
    if ring and ring[0] != ring[-1]:
        ring.append(list(ring[0]))
    return ring


class Reader:
    """Projects and filters the features of the members of one or more zips."""

    def __init__(self, bbox: list[float], boundary: dict[str, Any] | None) -> None:
        self.bbox = bbox
        self.clip = Clip(boundary)
        self.projectors: dict[int, Projector] = {}

    def geometry(self, f: GmlFeature) -> dict[str, Any] | None:
        """GeoJSON geometry in lon/lat when the feature intersects the bbox and its centroid is inside
        the boundary, else None."""
        if not f.polygons:
            return None
        epsg = epsg_of(f.srs) or 25830
        proj = self.projectors.get(epsg)
        if proj is None:
            proj = self.projectors[epsg] = Projector(epsg, self.bbox)
        ext = [r[0] for r in f.polygons]
        xs = [v for r in ext for v in r[0::2]]
        ys = [v for r in ext for v in r[1::2]]
        if not proj.maybe_inside(min(xs), min(ys), max(xs), max(ys)):
            return None
        polys = [[_close(proj.ring(r)) for r in rings] for rings in f.polygons]
        lons = [p[0] for poly in polys for p in poly[0]]
        lats = [p[1] for poly in polys for p in poly[0]]
        w, s, e, n = self.bbox
        if min(lons) > e or max(lons) < w or min(lats) > n or max(lats) < s:
            return None
        if self.clip.active:
            cx, cy = _centroid([poly[0] for poly in polys])
            if not self.clip.contains(cx, cy):
                return None
        if len(polys) == 1:
            return {"type": "Polygon", "coordinates": polys[0]}
        return {"type": "MultiPolygon", "coordinates": polys}


def _centroid(rings: list[list[list[float]]]) -> tuple[float, float]:
    ax = ay = aw = 0.0
    for ring in rings:
        a = cx = cy = 0.0
        for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
            f = x1 * y2 - x2 * y1
            a += f
            cx += (x1 + x2) * f
            cy += (y1 + y2) * f
        if abs(a) > 1e-18:
            w = abs(a) / 2
            ax, ay, aw = ax + cx / (3 * a) * w, ay + cy / (3 * a) * w, aw + w
    if aw > 0:
        return ax / aw, ay / aw
    pts = [p for r in rings for p in r]
    return sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)


def _member(zf: zipfile.ZipFile, suffix: str) -> str | None:
    for name in zf.namelist():
        if name.lower().endswith(suffix):
            return name
    return None


@dataclass
class Collected:
    buildings: list[dict[str, Any]] = field(default_factory=list)
    parts: int = 0
    floors_by_building: dict[str, int] = field(default_factory=dict)


def read_parts(zf: zipfile.ZipFile, reader: Reader, out: IO[str], collected: Collected, first: bool) -> bool:
    """Write the kept building parts of a zip as GeoJSON lines; record floors per building for all parts.
    Returns whether the next written feature is still the first one."""
    name = _member(zf, ".buildingpart.gml")
    if name is None:
        return first
    with zf.open(name) as fh:
        for f in iter_features(fh, ("BuildingPart",)):
            ref = _ref(f.gml_id, None)
            building = ref.split("_part", 1)[0]
            floors = _int(f.fields.get("numberOfFloorsAboveGround"))
            if floors is not None:
                prev = collected.floors_by_building.get(building)
                if prev is None or floors > prev:
                    collected.floors_by_building[building] = floors
            geom = reader.geometry(f)
            if geom is None:
                continue
            feature = {"type": "Feature", "geometry": geom,
                       "properties": {"ref": ref, "floors": floors, "building": building}}
            out.write(("" if first else ",\n") + json.dumps(feature, separators=(",", ":"), ensure_ascii=False))
            first = False
            collected.parts += 1
    return first


def read_buildings(zf: zipfile.ZipFile, reader: Reader, collected: Collected) -> None:
    name = _member(zf, ".building.gml")
    if name is None:
        return
    with zf.open(name) as fh:
        for f in iter_features(fh, ("Building",)):
            geom = reader.geometry(f)
            if geom is None:
                continue
            ref = _ref(f.gml_id, f.fields.get("localId"))
            floors = _int(f.fields.get("numberOfFloorsAboveGround"))
            fmax = collected.floors_by_building.get(ref)
            if floors is not None and (fmax is None or floors > fmax):
                fmax = floors
            props = {
                "ref": ref,
                "use": f.fields.get("currentUse"),
                "dwellings": _int(f.fields.get("numberOfDwellings")),
                "units": _int(f.fields.get("numberOfBuildingUnits")),
                "floor_area_m2": _num(f.fields.get("officialArea")),
                "year_built": _year(f.fields.get("beginning") or f.fields.get("end")),
                "floors_max": fmax,
                "height_m": round(fmax * STOREY_HEIGHT_M, 1) if fmax is not None else None,
                "condition": f.fields.get("conditionOfConstruction"),
            }
            collected.buildings.append({"type": "Feature", "geometry": geom, "properties": props})


PARTS_HEADER = '{"type":"FeatureCollection","features":[\n'
PARTS_FOOTER = "\n]}\n"


# ---------------------------------------------------------------- adapter

class CatastroAdapter:
    """Building footprints, floors, dwellings and ages of the Spanish cadastre (INSPIRE)."""

    key = "catastro"
    title = "Catastro buildings (Spain)"
    replaces: tuple[str, ...] = ()

    def __init__(self, national_feed: str = NATIONAL_FEED) -> None:
        self.national_feed = national_feed

    def _fetch(self, fetcher: Fetcher, url: str, name: str, summary: str) -> tuple[bytes, SourceReceipt]:
        return fetcher.fetch(SOURCE, "inspire-atom" if name.endswith(".xml") else "inspire-download", url,
                             license=LICENSE, attribution=ATTRIBUTION, name=name, summary=summary)

    def municipalities(self, ctx: Context, result: AdapterResult) -> list[Municipality]:
        bbox: Box = (ctx.bbox[0], ctx.bbox[1], ctx.bbox[2], ctx.bbox[3])
        data, receipt = self._fetch(ctx.fetcher, self.national_feed, "catastro_national.xml",
                                    "Catastro INSPIRE buildings national ATOM feed")
        result.receipts.append(receipt)
        provinces = parse_feed(data)
        with_bbox = [p for p in provinces if p.bbox is not None]
        if with_bbox:
            candidates = sorted((p for p in with_bbox if overlap_share(p.bbox, bbox) > 0),
                                key=lambda p: -overlap_share(p.bbox, bbox))
            stop_at_first = False
        else:
            candidates = provinces
            stop_at_first = True
        found: list[Municipality] = []
        for prov in candidates:
            url = province_feed_url(prov)
            if not url:
                continue
            code = re.search(r"(\d{2})\D*$", url)
            try:
                pdata, preceipt = self._fetch(ctx.fetcher, url, f"catastro_{code.group(1) if code else 'pp'}.xml",
                                              f"Catastro INSPIRE buildings province feed {prov.title}")
            except FetchError as exc:
                result.skipped.append(f"province feed {prov.title}: {exc}")
                continue
            result.receipts.append(preceipt)
            picked = pick_municipalities(parse_feed(pdata), bbox)
            found.extend(picked)
            if picked and stop_at_first:
                break
        found.sort(key=lambda m: (-m.cover, m.ine))
        return found

    def run(self, ctx: Context) -> AdapterResult:
        result = AdapterResult()
        if not in_spain(ctx.bbox):
            result.skipped.append("not in Spain")
            return result
        try:
            munis = self.municipalities(ctx, result)
        except (FetchError, ET.ParseError) as exc:
            result.skipped.append(f"feeds: {exc}")
            return result
        if not munis:
            result.skipped.append(f"no Catastro municipality covers {round(MIN_COVER * 100)} % of the project bbox")
            return result

        ctx.workdir.mkdir(parents=True, exist_ok=True)
        reader = Reader(ctx.bbox, ctx.boundary)
        collected = Collected()
        zip_receipts: list[SourceReceipt] = []
        parts_path = ctx.workdir / "es.catastro.parts.geojson"
        with open(parts_path, "w", encoding="utf-8") as out:
            out.write(PARTS_HEADER)
            first = True
            for muni in munis:
                try:
                    data, receipt = self._fetch(ctx.fetcher, muni.url, f"catastro_{muni.ine}.zip",
                                                f"Catastro INSPIRE buildings of {muni.title}")
                except FetchError as exc:
                    result.skipped.append(f"{muni.title}: {exc}")
                    continue
                try:
                    with zipfile.ZipFile(io.BytesIO(data)) as zf:
                        first = read_parts(zf, reader, out, collected, first)
                        read_buildings(zf, reader, collected)
                except (zipfile.BadZipFile, ET.ParseError) as exc:
                    result.skipped.append(f"{muni.title}: {type(exc).__name__}: {exc}")
                    continue
                finally:
                    del data
                result.receipts.append(receipt)
                zip_receipts.append(receipt)
                collected.floors_by_building.clear()
            out.write(PARTS_FOOTER)
        if not zip_receipts:
            parts_path.unlink(missing_ok=True)
            return result

        ids = [r.call_id for r in zip_receipts]
        layer_path = ctx.workdir / f"{LAYER_KEY}.geojson"
        layer_path.write_text(json.dumps({"type": "FeatureCollection", "features": collected.buildings},
                                         separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
        result.layers.append(LayerOut(key=LAYER_KEY, title=LAYER_TITLE, receipt_ids=ids, path=layer_path))
        result.assets.append(AssetOut(
            key=PARTS_KEY, kind="geojson", title="Building parts with floors (Catastro)", path=parts_path,
            media_type="application/geo+json", receipt_ids=list(ids),
            meta={"count": collected.parts, "storey_height_m": STOREY_HEIGHT_M}))
        result.numbers.extend(catastro_numbers(ctx, collected.buildings, zip_receipts, munis))
        return result


def catastro_numbers(ctx: Context, buildings: list[dict[str, Any]], receipts: list[SourceReceipt],
                     munis: list[Municipality]) -> list[dict[str, Any]]:
    props = [b["properties"] for b in buildings]
    day = (receipts[0].ts_utc or "")[:10] if receipts else ""
    where = f"within the {ctx.name} boundary" if ctx.boundary else f"within the {ctx.name} bounding box"
    via = (f"in the Catastro INSPIRE buildings dataset of the Dirección General del Catastro, downloaded "
           f"on {day} for {', '.join(m.title for m in munis)}")
    n = len(props)
    dwellings = sum(p["dwellings"] or 0 for p in props)
    area = round(sum(p["floor_area_m2"] or 0 for p in props))
    floors = [p["floors_max"] for p in props if p["floors_max"] is not None]
    years = [p["year_built"] for p in props if p["year_built"] is not None]
    residential = sum(1 for p in props if p["use"] == "1_residential")
    pid = ctx.project_id
    out = [
        source_number(pid, "catastro.buildings.count", n, "count",
                      f"{n} buildings {where} {via}.", receipts, "count of bu-ext2d:Building features"),
        source_number(pid, "catastro.dwellings.total", dwellings, "count",
                      f"{dwellings} dwellings in the {n} buildings {where}, the sum of numberOfDwellings {via}.",
                      receipts, "sum of numberOfDwellings"),
        source_number(pid, "catastro.floor_area_m2.total", area, "m2",
                      f"{area} m2 of official gross floor area in the {n} buildings {where}, the sum of "
                      f"officialArea {via}.", receipts, "sum of officialArea (grossFloorArea)"),
    ]
    if floors:
        med = statistics.median(floors)
        out.append(source_number(
            pid, "catastro.floors.median", med, "floors",
            f"The median building {where} has {med} floors above ground, the most floors of its building "
            f"parts, over {len(floors)} buildings {via}.", receipts,
            "median over buildings of the maximum numberOfFloorsAboveGround of their BuildingParts"))
    if years:
        med_y = statistics.median(years)
        out.append(source_number(
            pid, "catastro.year_built.median", med_y, "year",
            f"The median year of construction of {len(years)} buildings {where} is {med_y}, from "
            f"dateOfConstruction {via}.", receipts, "median of the year of dateOfConstruction beginning"))
    if n:
        share = round(residential / n, 3)
        out.append(source_number(
            pid, "catastro.residential.share", share, "share",
            f"{residential} of {n} buildings {where} ({round(share * 100, 1)} %) have the main use "
            f"1_residential {via}.", receipts, "buildings with currentUse 1_residential divided by all buildings"))
    return out


def read_parts_file(path: Path) -> Iterator[dict[str, Any]]:
    """Features of a parts file, one line at a time when it has the line layout written here."""
    with open(path, encoding="utf-8") as fh:
        head = fh.readline()
        if head != PARTS_HEADER:
            fh.seek(0)
            yield from json.load(fh).get("features") or []
            return
        for line in fh:
            line = line.strip().rstrip(",")
            if line.startswith("{"):
                yield json.loads(line)
