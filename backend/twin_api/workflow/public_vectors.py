"""Acquire bounded, openly licensed vector data from compatible catalogue records."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

import httpx
from pydantic import ValidationError

from ..opendata.base import AdapterResult, Context, LayerOut
from ..opendata.fetch import FetchError, Fetcher, USER_AGENT
from ..opendata.geo import Clip, all_coords
from ..paths import REPO_ROOT
from ..save_city.models import SceneFeature
from . import discovery
from .import_status import Dataset

ITEM = re.compile(r"https://www\.arcgis\.com/home/item\.html\?id=([0-9a-f]{32})", re.IGNORECASE)
SERVICE = re.compile(
    r"https://services[0-9]*\.arcgis\.com/[a-zA-Z0-9]+/arcgis/rest/services/[a-zA-Z0-9_-]+/FeatureServer(?:/[0-9]{1,4})?"
)
MAX_BYTES = 32 * 1024 * 1024  # per response
MAX_FEATURES = 50_000  # per dataset, fetched in pages of the service's maxRecordCount
PAGE = 2000
MAX_DATASETS = 24  # catalogue records tried per import
# A vector catalogue cannot supply the raster, temporal, or scalar data
# requested by other checklist items, even when their titles match.
VECTOR_DATASETS = frozenset({
    "bridges", "tunnels", "sidewalks", "cycleways", "pedestrian-crossings", "stations",
    "transit-depots", "canals", "streams", "lakes", "shoreline", "catchments", "wetlands",
    "water-mains", "reservoirs", "pumping-stations", "treatment-plants", "sewer-network",
    "storm-drains", "outfalls", "distribution-lines", "power-plants", "land-parcels", "zoning",
    "industrial-areas", "commercial-areas", "heritage-sites", "brownfields", "habitat-areas",
    "green-corridors", "playgrounds", "sports-facilities", "hospitals", "clinics", "schools",
    "emergency-shelters", "fire-stations", "police-stations", "cooling-centers", "libraries",
    "emergency-routes", "freight-terminals", "ports", "airports", "waste-facilities",
    # Gaps that OpenStreetMap does not map either: city and census vector data.
    "bus-routes", "tram-lines", "metro-lines", "intersections", "contours", "soil-type", "bedrock",
    "tidal-extent", "flood-storage", "service-areas", "households", "residential-density", "building-use",
    "housing-tenure", "vacancy", "age-distribution", "building-permits", "service-catchments",
    "waste-collection-routes", "employment-centers", "broadband-coverage", "district-heating",
})
# Reference in the item's licenseInfo (case-folded) -> licence code. First match wins.
LICENSES = {
    "creativecommons.org/licenses/by/4.0": "CC-BY-4.0",
    "creativecommons.org/licenses/by/3.0": "CC-BY-3.0",
    "creativecommons.org/licenses/by/2.0": "CC-BY-2.0",
    "creativecommons.org/publicdomain/zero/1.0": "CC0-1.0",
    "creativecommons.org/publicdomain/mark": "Public-Domain",
    "opendatacommons.org/licenses/odbl": "ODbL-1.0",
    "opendatacommons.org/licenses/pddl": "PDDL-1.0",
    "opendatacommons.org/licenses/by": "ODC-BY-1.0",
    "nationalarchives.gov.uk/doc/open-government-licence/version/3": "OGL-UK-3.0",
    "cc by 4.0": "CC-BY-4.0",
    "cc0": "CC0-1.0",
    "public domain": "Public-Domain",
    "open government licence": "OGL",
    "licence ouverte": "Etalab-2.0",
    "datenlizenz deutschland": "DL-DE",
}


class CatalogueFetcher(Fetcher):
    """Keep the existing receipt/replay behavior with bounded, non-redirecting HTTP."""

    def _http(self, source, method, url, params, body, headers):
        try:
            with httpx.stream(method, url, params=params, content=body, headers={"User-Agent": USER_AGENT, **headers},
                              follow_redirects=False, timeout=httpx.Timeout(5, connect=2)) as response:
                response.raise_for_status()
                data = bytearray()
                for chunk in response.iter_bytes(chunk_size=65536):
                    if len(data) + len(chunk) > MAX_BYTES:
                        raise FetchError(f"{source}: catalogue response exceeds the download limit")
                    data.extend(chunk)
                return bytes(data)
        except httpx.HTTPError as exc:
            raise FetchError(f"{source}: catalogue request did not complete") from exc


def open_catalogue_fetcher() -> CatalogueFetcher:
    return CatalogueFetcher(Path(os.environ.get("CALLLOG_ROOT") or REPO_ROOT),
                            mode=os.environ.get("OPENDATA_MODE", "auto"))


def can_download(row: Dataset) -> bool:
    return row.status == "candidate" and row.id in VECTOR_DATASETS and bool(ITEM.fullmatch(row.url or ""))


def download(row: Dataset, ctx: Context) -> AdapterResult:
    """Use only public feature services with a known reuse license and complete local results."""
    result = AdapterResult()
    match = ITEM.fullmatch(row.url or "")
    if not match or row.id not in VECTOR_DATASETS or not ctx.boundary:
        return result

    def read(url: str, params: dict[str, Any], tool: str, license: str = "Catalogue metadata",
             attribution: str = "ArcGIS Online") -> dict[str, Any]:
        data, receipt = ctx.fetcher.fetch("arcgis-open-data", tool, url, params=params, license=license,
                                          attribution=attribution, name=f"{row.id}-{tool}.json")
        result.receipts.append(receipt)
        value = json.loads(data)
        return value if isinstance(value, dict) else {}

    item = read(f"https://www.arcgis.com/sharing/rest/content/items/{match[1]}", {"f": "json"}, "item")
    service = item.get("url")
    terms = str(item.get("licenseInfo") or "").casefold()
    license = next((code for reference, code in LICENSES.items() if reference in terms), None)
    if (item.get("type") != "Feature Service" or item.get("access") != "public" or not license
            or not isinstance(service, str) or not SERVICE.fullmatch(service)
            or not discovery.matches_dataset(row, str(item.get("title") or ""))):
        return result
    attribution = str(item.get("accessInformation") or item.get("owner") or "ArcGIS Open Data")[:300]
    if service.endswith("/FeatureServer"):
        layers = read(service, {"f": "json"}, "service").get("layers")
        if not isinstance(layers, list) or len(layers) != 1 or not isinstance(layers[0], dict) or type(layers[0].get("id")) is not int:
            return result
        service += f"/{layers[0]['id']}"

    params = {"where": "1=1", "geometry": ",".join(map(str, ctx.bbox)), "geometryType": "esriGeometryEnvelope",
              "inSR": 4326, "spatialRel": "esriSpatialRelIntersects"}
    count = read(f"{service}/query", {**params, "f": "json", "returnCountOnly": "true"}, "count").get("count")
    if type(count) is not int or not 0 < count <= MAX_FEATURES:
        return result
    features: list[Any] = []
    while len(features) < count:
        page = read(f"{service}/query", {**params, "f": "geojson", "outSR": 4326, "outFields": "*",
                                         "returnZ": "false", "returnM": "false",
                                         "resultOffset": len(features), "resultRecordCount": PAGE},
                    "features" if not features else f"features-{len(features)}", license, attribution)
        got = page.get("features")
        if page.get("type") != "FeatureCollection" or not isinstance(got, list) or not got:
            return result
        features += got
    if len(features) != count:
        return result
    clip = Clip(ctx.boundary)
    valid = []
    for feature in features:
        if not isinstance(feature, dict) or feature.get("type") != "Feature":
            return result
        if feature.get("geometry") is None:
            continue
        try:
            parsed = SceneFeature.model_validate(feature)
        except ValidationError:
            continue
        geom = parsed.geometry.model_dump()
        kind, coordinates = geom["type"], geom["coordinates"]
        polygons = [coordinates] if kind == "Polygon" else coordinates if kind == "MultiPolygon" else []
        lines = [coordinates] if kind == "LineString" else coordinates if kind == "MultiLineString" else []
        if (any(len(line) < 2 for line in lines)
                or any(len(ring) < 4 or ring[0] != ring[-1] for polygon in polygons for ring in polygon)):
            continue
        if all(len(point) == 2 for point in all_coords(geom)) and clip.keeps(geom):
            valid.append(parsed.model_dump(exclude_none=True))
    if not valid:
        return result
    ctx.workdir.mkdir(parents=True, exist_ok=True)
    key = f"public.{row.id}"
    path = ctx.workdir / f"{key}.geojson"
    path.write_text(json.dumps({"type": "FeatureCollection", "features": valid}, allow_nan=False), encoding="utf-8")
    result.layers.append(LayerOut(key, row.title, [receipt.call_id for receipt in result.receipts], path))
    return result
