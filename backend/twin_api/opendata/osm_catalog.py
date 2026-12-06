"""Checklist datasets that OpenStreetMap maps for any city, fetched through Overpass.

PangeAI has no layer for bus routes, stations, bridges, cycleways, schools, wetlands
and many other items of the import checklist (``twin_api.city_datasets``). OSM maps
them in almost every city with the same tags, so one rule per dataset turns them into
a layer ``osm.<dataset id>``. PangeAI stays first: the checklist only picks this source
for datasets without a PangeAI band or feature.

There is one Overpass request per checklist category (split into quadrants for large
areas by ``OsmAdapter.fetch_area``), so a failed category does not stop the others.
Every layer lists the receipts of its category's requests. Features are clipped to
the project boundary like the other OSM themes.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Literal

from ..city_datasets import DATASETS, OSM_PROVIDER
from .base import AdapterResult, Context, LayerOut
from .fetch import FetchError
from .geo import Clip
from .osm import OsmAdapter, _bb, _line, _osm_id, collection, element_multiline, element_polygon

Shape = Literal["point", "line", "polygon"]
# (key, op, value): op "=" exact, "~" anchored regex, "" key exists, "!=" not equal.
Cond = tuple[str, str, str]


@dataclass(frozen=True)
class Rule:
    dataset: str
    category: str
    shape: Shape
    selectors: tuple[tuple[str, tuple[Cond, ...]], ...]  # (element types, conditions)
    keep: tuple[str, ...] = ()  # tags copied into the feature properties

    @property
    def key(self) -> str:
        return f"osm.{self.dataset}"


def _r(dataset: str, category: str, shape: Shape, *selectors: tuple[str, tuple[Cond, ...]],
       keep: tuple[str, ...] = ()) -> Rule:
    return Rule(dataset, category, shape, tuple(selectors), keep)


def _eq(key: str, value: str) -> Cond:
    return (key, "=", value)


def _re(key: str, value: str) -> Cond:
    return (key, "~", value)


def _has(key: str) -> Cond:
    return (key, "", "")


ROADS, TRANSIT, WATER, DRAIN = "roads", "transit", "water", "drainage"
ENERGY, LAND, GREEN, SERVICES, ECONOMY = "energy", "land", "green", "services", "economy"
HIGHWAY = _re("highway", "motorway|trunk|primary|secondary|tertiary|unclassified|residential|"
                         "motorway_link|trunk_link|primary_link|secondary_link|tertiary_link|living_street|service")
RULES: tuple[Rule, ...] = (
    _r("bridges", ROADS, "line", ("way", (_has("bridge"), _has("highway"))),
       ("way", (_has("bridge"), _has("railway"))), keep=("highway", "railway", "bridge")),
    _r("tunnels", ROADS, "line", ("way", (_has("tunnel"), _has("highway"))),
       ("way", (_has("tunnel"), _has("railway"))), keep=("highway", "railway", "tunnel")),
    _r("sidewalks", ROADS, "line", ("way", (_eq("highway", "footway"), _eq("footway", "sidewalk")))),
    _r("cycleways", ROADS, "line", ("way", (_eq("highway", "cycleway"),)),
       ("way", (_re("cycleway", "lane|track|separate|shared_lane"),)), keep=("highway", "cycleway")),
    _r("pedestrian-crossings", ROADS, "point", ("node", (_eq("highway", "crossing"),)), keep=("crossing",)),
    _r("speed-limits", ROADS, "line", ("way", (HIGHWAY, _has("maxspeed"))), keep=("highway", "maxspeed")),
    _r("lanes", ROADS, "line", ("way", (HIGHWAY, _has("lanes"))), keep=("highway", "lanes")),
    _r("bus-routes", TRANSIT, "line", ("relation", (_eq("type", "route"), _re("route", "bus|trolleybus"))),
       keep=("route", "operator", "network")),
    _r("tram-lines", TRANSIT, "line", ("relation", (_eq("type", "route"), _re("route", "tram|light_rail"))),
       ("way", (_re("railway", "tram|light_rail"),)), keep=("route", "railway", "operator")),
    _r("metro-lines", TRANSIT, "line", ("relation", (_eq("type", "route"), _eq("route", "subway"))),
       ("way", (_eq("railway", "subway"),)), keep=("route", "railway", "operator")),
    _r("stations", TRANSIT, "point", ("nwr", (_eq("public_transport", "station"),)),
       ("nwr", (_re("railway", "station|halt"),)), ("nwr", (_eq("amenity", "bus_station"),)),
       keep=("railway", "station", "operator")),
    _r("transit-depots", TRANSIT, "point", ("nwr", (_eq("railway", "depot"),)),
       ("nwr", (_eq("amenity", "bus_depot"),)), ("nwr", (_eq("landuse", "depot"),)), keep=("operator",)),
    _r("canals", WATER, "line", ("way", (_eq("waterway", "canal"),))),
    _r("streams", WATER, "line", ("way", (_re("waterway", "stream|brook|ditch"),)), keep=("waterway",)),
    _r("lakes", WATER, "polygon", ("wr", (_eq("natural", "water"), _re("water", "lake|pond|lagoon|oxbow"))),
       keep=("water",)),
    _r("shoreline", WATER, "line", ("way", (_eq("natural", "coastline"),))),
    _r("wetlands", WATER, "polygon", ("wr", (_eq("natural", "wetland"),)), keep=("wetland",)),
    _r("reservoirs", WATER, "polygon", ("wr", (_eq("water", "reservoir"),)),
       ("wr", (_eq("landuse", "reservoir"),)), ("wr", (_eq("man_made", "reservoir_covered"),))),
    _r("water-mains", DRAIN, "line", ("way", (_eq("man_made", "pipeline"), _eq("substance", "water"))),
       keep=("operator", "diameter")),
    _r("water-sources", DRAIN, "point", ("nwr", (_re("man_made", "water_well|water_works"),)),
       ("node", (_eq("natural", "spring"),)), keep=("man_made", "natural")),
    _r("pumping-stations", DRAIN, "point", ("nwr", (_eq("man_made", "pumping_station"),)), keep=("operator",)),
    _r("treatment-plants", DRAIN, "polygon", ("wr", (_re("man_made", "wastewater_plant|water_works"),)),
       keep=("man_made", "operator")),
    _r("sewer-network", DRAIN, "line", ("way", (_eq("man_made", "pipeline"), _re("substance", "sewage|rainwater"))),
       keep=("substance", "diameter")),
    _r("storm-drains", DRAIN, "point", ("node", (_eq("manhole", "drain"),)),
       ("node", (_eq("man_made", "storm_drain"),))),
    _r("outfalls", DRAIN, "point", ("node", (_eq("man_made", "outfall"),))),
    _r("distribution-lines", ENERGY, "line", ("way", (_re("power", "minor_line|cable"),)), keep=("power", "voltage")),
    _r("power-plants", ENERGY, "polygon", ("wr", (_eq("power", "plant"),)),
       keep=("plant:source", "plant:output:electricity", "operator")),
    _r("storage-sites", ENERGY, "point", ("nwr", (_eq("plant:source", "battery"),)),
       ("nwr", (_eq("generator:source", "battery"),)), keep=("operator",)),
    _r("industrial-areas", LAND, "polygon", ("wr", (_eq("landuse", "industrial"),))),
    _r("commercial-areas", LAND, "polygon", ("wr", (_re("landuse", "commercial|retail"),)), keep=("landuse",)),
    _r("heritage-sites", LAND, "point", ("nwr", (_has("heritage"),)),
       ("nwr", (_re("historic", "monument|castle|building|archaeological_site|church|memorial"),)),
       keep=("historic", "heritage")),
    _r("brownfields", LAND, "polygon", ("wr", (_eq("landuse", "brownfield"),))),
    _r("tree-canopy", GREEN, "polygon", ("wr", (_eq("natural", "wood"),)), ("wr", (_eq("landuse", "forest"),))),
    _r("habitat-areas", GREEN, "polygon", ("wr", (_eq("leisure", "nature_reserve"),)),
       ("wr", (_re("natural", "scrub|heath|grassland"),)), keep=("leisure", "natural")),
    _r("playgrounds", GREEN, "point", ("nwr", (_eq("leisure", "playground"),))),
    _r("sports-facilities", GREEN, "point", ("nwr", (_re("leisure", "sports_centre|stadium|pitch|swimming_pool|track"),)),
       keep=("leisure", "sport")),
    _r("hospitals", SERVICES, "point", ("nwr", (_eq("amenity", "hospital"),)), keep=("operator", "beds")),
    _r("clinics", SERVICES, "point", ("nwr", (_re("amenity", "clinic|doctors"),)), keep=("amenity",)),
    _r("schools", SERVICES, "point", ("nwr", (_re("amenity", "school|kindergarten"),)), keep=("amenity",)),
    _r("fire-stations", SERVICES, "point", ("nwr", (_eq("amenity", "fire_station"),))),
    _r("police-stations", SERVICES, "point", ("nwr", (_eq("amenity", "police"),))),
    _r("libraries", SERVICES, "point", ("nwr", (_eq("amenity", "library"),))),
    _r("cooling-centers", SERVICES, "point", ("nwr", (_eq("social_facility", "cooling_centre"),)),
       ("nwr", (_eq("emergency", "cooling_centre"),))),
    _r("freight-terminals", ECONOMY, "polygon", ("wr", (_eq("landuse", "railway"), _eq("railway", "yard"))),
       ("wr", (_eq("industrial", "logistics"),)), ("wr", (_eq("building", "warehouse"), _has("name")))),
    _r("ports", ECONOMY, "polygon", ("wr", (_eq("landuse", "port"),)), ("wr", (_eq("industrial", "port"),)),
       ("wr", (_eq("harbour", "yes"),))),
    _r("airports", ECONOMY, "polygon", ("wr", (_eq("aeroway", "aerodrome"),)), keep=("iata", "icao")),
    _r("waste-facilities", ECONOMY, "point", ("nwr", (_re("amenity", "waste_transfer_station|recycling"),)),
       ("wr", (_eq("landuse", "landfill"),)), ("nwr", (_eq("man_made", "wastewater_plant"),)),
       keep=("amenity", "landuse", "recycling_type")),
    _r("telecommunications", ECONOMY, "point", ("nwr", (_eq("tower:type", "communication"),)),
       ("nwr", (_eq("telecom", "exchange"),)), ("nwr", (_eq("man_made", "mast"),)), keep=("operator",)),
    _r("district-heating", ECONOMY, "line", ("way", (_eq("man_made", "pipeline"), _re("substance", "hot_water|heat|steam"))),
       keep=("substance", "operator")),
    _r("fuel-networks", ECONOMY, "line", ("way", (_eq("man_made", "pipeline"), _re("substance", "gas|oil|fuel"))),
       keep=("substance", "operator")),
)
BY_DATASET = {rule.dataset: rule for rule in RULES}
CATEGORIES = tuple(dict.fromkeys(rule.category for rule in RULES))


def _cond_text(cond: Cond) -> str:
    key, op, value = cond
    if op == "":
        return f'["{key}"]'
    if op == "~":
        return f'["{key}"~"^({value})$"]'
    return f'["{key}"{op}"{value}"]'


def query(category: str, bbox: list[float]) -> str:
    b = _bb(bbox)
    lines = [f"  {types}{''.join(_cond_text(c) for c in conds)}{b};"
             for rule in RULES if rule.category == category for types, conds in rule.selectors]
    return "[out:json][timeout:240];\n(\n" + "\n".join(lines) + "\n);\nout geom;"


TYPES = {"node": {"node"}, "way": {"way"}, "relation": {"relation"}, "wr": {"way", "relation"},
         "nwr": {"node", "way", "relation"}}


def _holds(tags: dict[str, str], cond: Cond) -> bool:
    key, op, value = cond
    if op == "":
        return key in tags and tags[key] != "no"
    if key not in tags:
        return op == "!="
    if op == "~":
        return re.fullmatch(value, tags[key]) is not None
    return (tags[key] == value) == (op == "=")


def matches(rule: Rule, el: dict[str, Any]) -> bool:
    tags = el.get("tags") or {}
    return any(el.get("type") in TYPES[types] and all(_holds(tags, c) for c in conds)
               for types, conds in rule.selectors)


def geometry(rule: Rule, el: dict[str, Any]) -> dict[str, Any] | None:
    kind = el.get("type")
    if rule.shape == "point":
        if kind == "node" and "lat" in el:
            return {"type": "Point", "coordinates": [el["lon"], el["lat"]]}
        b = el.get("bounds")
        if b:
            return {"type": "Point", "coordinates": [(b["minlon"] + b["maxlon"]) / 2, (b["minlat"] + b["maxlat"]) / 2]}
        return None
    if rule.shape == "polygon":
        return element_polygon(el)
    if kind == "way":
        line = _line(el.get("geometry") or [])
        return {"type": "LineString", "coordinates": line} if len(line) >= 2 else None
    if kind == "relation":
        return element_multiline(el)
    return None


def convert(rule: Rule, data: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for el in data.get("elements", []):
        if not matches(rule, el):
            continue
        geom = geometry(rule, el)
        if geom is None:
            continue
        tags = el.get("tags") or {}
        props = {"osm_id": _osm_id(el), "name": tags.get("name"), "ref": tags.get("ref")}
        props.update({k: tags[k] for k in rule.keep if k in tags})
        out.append({"type": "Feature", "geometry": geom, "properties": {k: v for k, v in props.items() if v}})
    return out


class OsmCatalogAdapter:
    """One OSM layer per checklist dataset that PangeAI lacks, one Overpass request per category."""

    key = "osm-catalog"
    title = f"Checklist datasets ({OSM_PROVIDER})"
    replaces: tuple[str, ...] = ()

    def __init__(self, osm: OsmAdapter | None = None) -> None:
        self.osm = osm or OsmAdapter()

    def run(self, ctx: Context) -> AdapterResult:
        result = AdapterResult()
        ctx.workdir.mkdir(parents=True, exist_ok=True)
        clip = Clip(ctx.boundary)
        for category in CATEGORIES:
            name = f"osm.catalog.{category}"
            try:
                data, receipts = self.osm.fetch_area(ctx.fetcher, name, lambda bbox, c=category: query(c, bbox),
                                                     ctx.bbox)
            except FetchError as exc:
                result.skipped.append(f"{name}: {exc}")
                continue
            result.receipts.extend(receipts)
            ids = [r.call_id for r in receipts]
            for rule in (r for r in RULES if r.category == category):
                features = [f for f in convert(rule, data) if clip.keeps(f["geometry"])]
                if not features:
                    continue
                path = ctx.workdir / f"{rule.key}.geojson"
                path.write_text(json.dumps(collection(features), separators=(",", ":"), ensure_ascii=False),
                                encoding="utf-8")
                title = f"{DATASETS[rule.dataset].title} (OpenStreetMap)"
                result.layers.append(LayerOut(key=rule.key, title=title, receipt_ids=ids, path=path))
        return result
