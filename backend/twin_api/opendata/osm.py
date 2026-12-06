"""OpenStreetMap layers that the PangeAI toolkit does not have, fetched through Overpass.

PangeAI already serves buildings, roads, railways, waterways and power lines, so this
adapter asks Overpass only for five themes the toolkit lacks:

- ``osm.amenities``: hospitals, clinics, schools, kindergartens, universities, fire
  stations, police, community centres, places of worship, shelters and emergency
  assembly points, as points (ways and relations at their centre).
- ``osm.parks``: parks, gardens, playgrounds, nature reserves, grass, forest,
  recreation grounds and village greens, as polygons.
- ``osm.transit_stops``: stop positions, platforms, stations, bus stops, tram stops,
  halts and subway entrances, as points.
- ``osm.transit_routes``: bus, tram, subway, light rail, train and ferry route
  relations, as multilines.
- ``osm.trees``: individual trees (natural=tree nodes).

There is one Overpass request per theme, so a failed theme does not stop the others.
Features are clipped to the project boundary: points must lie inside, polygons need
their centroid inside, and routes need one sampled vertex inside.

Live smoke test (needs network, writes receipts to a temporary folder)::

    uv run python -m twin_api.opendata.osm --bbox -0.43,39.43,-0.32,39.51
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
import urllib.parse
from pathlib import Path
from typing import Any, Callable

from .base import AdapterResult, Context, LayerOut, source_number
from .fetch import Fetcher, FetchError, SourceReceipt
from .geo import Clip, area_m2, assemble_rings, bounds, build_polygon, centroid, polygons_of

OVERPASS_URL = "https://overpass-api.de/api/interpreter"
SOURCE = "osm-overpass"
LICENSE = "ODbL-1.0"
ATTRIBUTION = "© OpenStreetMap contributors"
HEADERS = {"Content-Type": "application/x-www-form-urlencoded"}

Feature = dict[str, Any]


# ---------------------------------------------------------------- queries

def _bb(bbox: list[float]) -> str:
    """Overpass bbox filter: south,west,north,east from a west,south,east,north bbox."""
    w, s, e, n = bbox
    return f"({s},{w},{n},{e})"


def q_amenities(bbox: list[float]) -> str:
    b = _bb(bbox)
    return (
        "[out:json][timeout:180];\n(\n"
        f'  nwr["amenity"~"^(hospital|clinic|doctors|school|kindergarten|university|college|'
        f'fire_station|police|community_centre|place_of_worship)$"]{b};\n'
        f'  nwr["amenity"="shelter"]["shelter_type"!="public_transport"]{b};\n'
        f'  nwr["emergency"="assembly_point"]{b};\n'
        ");\nout tags center;"
    )


def q_parks(bbox: list[float]) -> str:
    b = _bb(bbox)
    return (
        "[out:json][timeout:180];\n(\n"
        f'  wr["leisure"~"^(park|garden|playground|nature_reserve)$"]{b};\n'
        f'  wr["landuse"~"^(grass|forest|recreation_ground|village_green)$"]{b};\n'
        ");\nout geom;"
    )


def q_transit_stops(bbox: list[float]) -> str:
    b = _bb(bbox)
    return (
        "[out:json][timeout:180];\n(\n"
        f'  nwr["public_transport"~"^(stop_position|platform|station)$"]{b};\n'
        f'  nwr["highway"="bus_stop"]{b};\n'
        f'  nwr["railway"~"^(station|tram_stop|halt|subway_entrance)$"]{b};\n'
        f'  nwr["amenity"="ferry_terminal"]{b};\n'
        ");\nout tags center;"
    )


def q_transit_routes(bbox: list[float]) -> str:
    b = _bb(bbox)
    return (
        "[out:json][timeout:180];\n"
        f'relation["type"="route"]["route"~"^(bus|tram|subway|light_rail|train|ferry)$"]{b};\n'
        "out geom;"
    )


def q_trees(bbox: list[float]) -> str:
    return f'[out:json][timeout:180];\nnode["natural"="tree"]{_bb(bbox)};\nout;'


# ---------------------------------------------------------------- conversion helpers

def _osm_id(el: dict[str, Any]) -> str:
    return f"{el['type']}/{el['id']}"


def element_point(el: dict[str, Any]) -> list[float] | None:
    """[lon, lat] of a node, or the centre Overpass gives for a way or relation."""
    if "lat" in el and "lon" in el:
        return [el["lon"], el["lat"]]
    c = el.get("center")
    if c:
        return [c["lon"], c["lat"]]
    return None


def _line(geom: list[dict[str, float] | None]) -> list[list[float]]:
    return [[p["lon"], p["lat"]] for p in geom if p]


def element_polygon(el: dict[str, Any]) -> dict[str, Any] | None:
    """Polygon or MultiPolygon of a closed way or a multipolygon relation (``out geom``)."""
    if el["type"] == "way":
        ring = _line(el.get("geometry") or [])
        if len(ring) >= 4 and ring[0] == ring[-1]:
            return {"type": "Polygon", "coordinates": [ring]}
        return None
    if el["type"] == "relation" and el.get("tags", {}).get("type") in ("multipolygon", "boundary"):
        outers, inners = [], []
        for m in el.get("members", []):
            if m.get("type") != "way" or not m.get("geometry"):
                continue
            (inners if m.get("role") == "inner" else outers).append(_line(m["geometry"]))
        return build_polygon(assemble_rings(outers), assemble_rings(inners))
    return None


def element_multiline(el: dict[str, Any]) -> dict[str, Any] | None:
    """MultiLineString of the way members of a route relation, without stops and platforms."""
    lines = []
    for m in el.get("members", []):
        if m.get("type") != "way" or not m.get("geometry"):
            continue
        if m.get("role", "").startswith(("platform", "stop")):
            continue
        line = _line(m["geometry"])
        if len(line) >= 2:
            lines.append(line)
    if not lines:
        return None
    return {"type": "MultiLineString", "coordinates": lines}


def _feature(geometry: dict[str, Any], props: dict[str, Any]) -> Feature:
    return {"type": "Feature", "geometry": geometry, "properties": props}


def collection(features: list[Feature]) -> dict[str, Any]:
    return {"type": "FeatureCollection", "features": features}


# ---------------------------------------------------------------- themes

AMENITY_CATEGORY = {
    "hospital": "hospital",
    "clinic": "clinic",
    "doctors": "clinic",
    "school": "school",
    "kindergarten": "kindergarten",
    "university": "university",
    "college": "university",
    "fire_station": "fire_station",
    "police": "police",
    "community_centre": "community_centre",
    "place_of_worship": "place_of_worship",
    "shelter": "shelter",
}


def amenity_category(tags: dict[str, str]) -> str | None:
    cat = AMENITY_CATEGORY.get(tags.get("amenity", ""))
    if cat:
        return cat
    if tags.get("emergency") == "assembly_point":
        return "shelter"
    return None


def convert_amenities(data: dict[str, Any]) -> list[Feature]:
    out = []
    for el in data.get("elements", []):
        tags = el.get("tags", {})
        cat = amenity_category(tags)
        pt = element_point(el)
        if not cat or not pt:
            continue
        props = {"osm_id": _osm_id(el), "category": cat, "name": tags.get("name")}
        if tags.get("emergency") == "assembly_point":
            props["kind"] = "assembly_point"
        elif tags.get("amenity") == "shelter":
            props["kind"] = "shelter"
        out.append(_feature({"type": "Point", "coordinates": pt}, props))
    return out


def park_category(tags: dict[str, str]) -> str | None:
    if tags.get("leisure") in ("park", "garden", "playground", "nature_reserve"):
        return tags["leisure"]
    if tags.get("landuse") in ("grass", "forest", "recreation_ground", "village_green"):
        return tags["landuse"]
    return None


def convert_parks(data: dict[str, Any]) -> list[Feature]:
    out = []
    for el in data.get("elements", []):
        tags = el.get("tags", {})
        cat = park_category(tags)
        if not cat:
            continue
        geom = element_polygon(el)
        if geom:
            out.append(_feature(geom, {"osm_id": _osm_id(el), "category": cat, "name": tags.get("name")}))
    return out


def stop_mode(tags: dict[str, str]) -> str:
    """bus, tram, metro, rail or ferry from the stop's tags; light rail counts as tram."""
    rw = tags.get("railway", "")
    station = tags.get("station", "")
    if tags.get("ferry") == "yes" or tags.get("amenity") == "ferry_terminal":
        return "ferry"
    if tags.get("subway") == "yes" or rw == "subway_entrance" or station == "subway":
        return "metro"
    if tags.get("tram") == "yes" or rw == "tram_stop" or tags.get("light_rail") == "yes" or station == "light_rail":
        return "tram"
    if tags.get("train") == "yes" or rw in ("station", "halt"):
        return "rail"
    if tags.get("bus") == "yes" or tags.get("highway") == "bus_stop" or tags.get("trolleybus") == "yes":
        return "bus"
    return "unknown"


def convert_transit_stops(data: dict[str, Any]) -> list[Feature]:
    out = []
    for el in data.get("elements", []):
        tags = el.get("tags", {})
        pt = element_point(el)
        if not pt:
            continue
        kind = tags.get("public_transport") or tags.get("railway") or tags.get("highway") or tags.get("amenity")
        props = {"osm_id": _osm_id(el), "mode": stop_mode(tags), "kind": kind, "name": tags.get("name")}
        out.append(_feature({"type": "Point", "coordinates": pt}, props))
    return out


ROUTE_MODE = {"bus": "bus", "tram": "tram", "light_rail": "tram", "subway": "metro", "train": "rail",
              "ferry": "ferry"}


def convert_transit_routes(data: dict[str, Any]) -> list[Feature]:
    out = []
    for el in data.get("elements", []):
        if el.get("type") != "relation":
            continue
        tags = el.get("tags", {})
        mode = ROUTE_MODE.get(tags.get("route", ""))
        geom = element_multiline(el)
        if not mode or not geom:
            continue
        props = {"osm_id": _osm_id(el), "ref": tags.get("ref"), "name": tags.get("name"), "mode": mode,
                 "route": tags.get("route")}
        out.append(_feature(geom, props))
    return out


_NUM = re.compile(r"^\s*([0-9]+(?:[.,][0-9]+)?)\s*(m|meters?|metres?)?\s*$", re.IGNORECASE)


def parse_height_m(value: str | None) -> float | None:
    """Metres from a height tag such as "12", "12.5 m" or "8,5"; other units give None."""
    if not value:
        return None
    m = _NUM.match(value)
    if not m:
        return None
    return float(m.group(1).replace(",", "."))


def convert_trees(data: dict[str, Any]) -> list[Feature]:
    out = []
    for el in data.get("elements", []):
        if el.get("type") != "node":
            continue
        tags = el.get("tags", {})
        props: dict[str, Any] = {"osm_id": _osm_id(el)}
        h = parse_height_m(tags.get("height"))
        if h is not None:
            props["height"] = h
        if tags.get("species"):
            props["species"] = tags["species"]
        out.append(_feature({"type": "Point", "coordinates": [el["lon"], el["lat"]]}, props))
    return out


THEMES: list[tuple[str, str, Callable[[list[float]], str], Callable[[dict[str, Any]], list[Feature]]]] = [
    ("osm.amenities", "Services and shelters (OpenStreetMap)", q_amenities, convert_amenities),
    ("osm.parks", "Parks and green spaces (OpenStreetMap)", q_parks, convert_parks),
    ("osm.transit_stops", "Public transport stops (OpenStreetMap)", q_transit_stops, convert_transit_stops),
    ("osm.transit_routes", "Public transport routes (OpenStreetMap)", q_transit_routes, convert_transit_routes),
    ("osm.trees", "Individual trees (OpenStreetMap)", q_trees, convert_trees),
]


def clip(features: list[Feature], boundary: dict[str, Any] | None) -> list[Feature]:
    c = Clip(boundary)
    return [f for f in features if c.keeps(f["geometry"])]


def outermost(features: list[Feature]) -> list[Feature]:
    """Polygons not nested in a larger polygon of the list (centroid test), so a
    playground inside a park is not counted twice in the green area."""
    items = sorted(((area_m2(f["geometry"]), f) for f in features), key=lambda t: -t[0])
    kept: list[tuple[tuple[float, float, float, float], Clip, Feature]] = []
    for _, f in items:
        x, y = centroid(f["geometry"])
        nested = any(bb[0] <= x <= bb[2] and bb[1] <= y <= bb[3] and c.contains(x, y) for bb, c, _ in kept)
        if not nested:
            outer = [p for poly in polygons_of(f["geometry"]) for p in poly[0]]
            kept.append((bounds(outer), Clip(f["geometry"]), f))
    return [f for _, _, f in kept]


# ---------------------------------------------------------------- adapter

# Overpass answers big areas slowly or not at all; larger bboxes are queried in quadrants.
MAX_QUERY_KM2 = 1500.0
MAX_SPLIT_DEPTH = 3


def bbox_km2(bbox: list[float]) -> float:
    import math

    west, south, east, north = bbox
    return abs(east - west) * 111.32 * math.cos(math.radians((south + north) / 2)) * abs(north - south) * 110.574


class OsmAdapter:
    """OpenStreetMap themes that PangeAI lacks, one Overpass request each."""

    key = "osm"
    title = "OpenStreetMap (Overpass)"
    replaces: tuple[str, ...] = ()

    def __init__(self, url: str = OVERPASS_URL) -> None:
        self.url = url

    def fetch_theme(self, fetcher: Fetcher, key: str, query: str) -> tuple[dict[str, Any], SourceReceipt]:
        body = urllib.parse.urlencode({"data": query})
        raw, receipt = fetcher.fetch(
            SOURCE, "overpass", self.url, body=body, method="POST", license=LICENSE,
            attribution=ATTRIBUTION, name=f"{key}.json", summary=f"Overpass query for {key}",
            headers=HEADERS,
        )
        try:
            data = json.loads(raw)
        except ValueError as exc:
            raise FetchError(f"{SOURCE}: {key} answer is not JSON: {exc}") from None
        if data.get("remark") and "error" in str(data["remark"]).lower():
            raise FetchError(f"{SOURCE}: {key}: {data['remark']}")
        return data, receipt

    def fetch_area(self, fetcher: Fetcher, key: str, query, bbox: list[float],
                   depth: int = 0) -> tuple[dict[str, Any], list[SourceReceipt]]:
        """One theme over a bbox. A bbox over MAX_QUERY_KM2, or one whose query fails
        (Overpass timeouts and memory limits grow with the area), is split into quadrants,
        up to MAX_SPLIT_DEPTH levels; the elements are merged once per OSM type and id."""
        if depth < MAX_SPLIT_DEPTH and bbox_km2(bbox) > MAX_QUERY_KM2:
            return self._split(fetcher, key, query, bbox, depth)
        try:
            data, receipt = self.fetch_theme(fetcher, key, query(bbox))
            return data, [receipt]
        except FetchError:
            if depth >= MAX_SPLIT_DEPTH or fetcher.mode == "replay":
                raise
            return self._split(fetcher, key, query, bbox, depth)

    def _split(self, fetcher, key, query, bbox, depth):
        west, south, east, north = bbox
        mx, my = (west + east) / 2, (south + north) / 2
        elements: dict[tuple[str, Any], dict[str, Any]] = {}
        receipts: list[SourceReceipt] = []
        for part in ([west, my, mx, north], [mx, my, east, north], [west, south, mx, my], [mx, south, east, my]):
            data, got = self.fetch_area(fetcher, key, query, part, depth + 1)
            receipts += got
            for el in data.get("elements", []):
                elements.setdefault((el.get("type"), el.get("id")), el)
        return {"elements": list(elements.values())}, receipts

    def run(self, ctx: Context) -> AdapterResult:
        result = AdapterResult()
        ctx.workdir.mkdir(parents=True, exist_ok=True)
        for key, title, query, convert in THEMES:
            try:
                data, receipts = self.fetch_area(ctx.fetcher, key, query, ctx.bbox)
            except FetchError as exc:
                result.skipped.append(f"{key}: {exc}")
                continue
            features = clip(convert(data), ctx.boundary)
            path = ctx.workdir / f"{key}.geojson"
            path.write_text(json.dumps(collection(features), separators=(",", ":"), ensure_ascii=False),
                            encoding="utf-8")
            ids = [r.call_id for r in receipts]
            result.layers.append(LayerOut(key=key, title=title, receipt_ids=ids, path=path))
            result.receipts.extend(receipts)
            result.numbers.extend(theme_numbers(ctx, key, features, receipts))
        return result


CATEGORY_TEXT = {
    "hospital": ("hospital", "hospitals", "amenity=hospital"),
    "school": ("school", "schools", "amenity=school"),
    "fire_station": ("fire_station", "fire stations", "amenity=fire_station"),
    "shelter": ("shelter", "shelters and emergency assembly points",
                "amenity=shelter (without public transport shelters) or emergency=assembly_point"),
}


def theme_numbers(ctx: Context, key: str, features: list[Feature],
                  receipts: SourceReceipt | list[SourceReceipt]) -> list[dict[str, Any]]:
    receipts = receipts if isinstance(receipts, list) else [receipts]
    receipt = receipts[0]
    day = (receipt.ts_utc or "")[:10]
    where = f"within the {ctx.name} boundary" if ctx.boundary else f"within the {ctx.name} bounding box"
    via = f"from OpenStreetMap through the Overpass API on {day}"
    out: list[dict[str, Any]] = []
    if key == "osm.amenities":
        for cat, (_, label, tag) in CATEGORY_TEXT.items():
            n = sum(1 for f in features if f["properties"]["category"] == cat)
            out.append(source_number(
                ctx.project_id, f"osm.amenities.{cat}.count", n, "count",
                f"{n} {label} {where}: OpenStreetMap objects tagged {tag}, {via}.",
                receipts, "count of OSM nodes, ways and relations"))
    elif key == "osm.parks":
        top = outermost(features)
        a = round(sum(area_m2(f["geometry"]) for f in top))
        out.append(source_number(
            ctx.project_id, "osm.parks.area_m2", a, "m2",
            f"{a} m2 of parks, gardens, playgrounds, nature reserves, grass, forest, recreation grounds and "
            f"village greens {where}, {via}. Polygons nested in a larger one are counted once.",
            receipts, "sum of polygon areas, local equirectangular projection, nested polygons dropped"))
    elif key == "osm.transit_stops":
        n = len(features)
        out.append(source_number(
            ctx.project_id, "osm.transit_stops.count", n, "count",
            f"{n} public transport stop positions, platforms, stations and bus, tram and subway stops {where}, "
            f"{via}. A stop mapped as both stop position and platform counts twice.",
            receipts, "count of OSM objects"))
    elif key == "osm.trees":
        n = len(features)
        out.append(source_number(
            ctx.project_id, "osm.trees.count", n, "count",
            f"{n} individual trees mapped as natural=tree {where}, {via}.",
            receipts, "count of OSM nodes"))
    return out


# ---------------------------------------------------------------- live smoke CLI

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Fetch the OSM themes for a bbox and print feature counts.")
    ap.add_argument("--bbox", required=True, help="west,south,east,north")
    ap.add_argument("--root", help="folder for receipts (default: a temporary folder)")
    ap.add_argument("--mode", default="live", choices=["live", "replay", "auto"])
    args = ap.parse_args(argv)
    bbox = [float(v) for v in args.bbox.split(",")]
    root = Path(args.root) if args.root else Path(tempfile.mkdtemp(prefix="osm-smoke-"))
    fetcher = Fetcher(root, mode=args.mode, replay_root=None)
    ctx = Context(project_id="smoke", name="smoke", bbox=bbox, boundary=None, fetcher=fetcher,
                  workdir=root / "work")
    res = OsmAdapter().run(ctx)
    for layer in res.layers:
        n = len(json.loads(layer.path.read_text())["features"])
        print(f"{layer.key}: {n} features ({layer.receipt_ids[0]})")
    for n in res.numbers:
        print(f"{n['id']} = {n['value']} {n['unit']}")
    for s in res.skipped:
        print(f"skipped {s}", file=sys.stderr)
    print(f"receipts in {root}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
