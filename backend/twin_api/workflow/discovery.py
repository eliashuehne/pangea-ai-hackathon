"""Discover public data for a located city. Only configured adapters import files."""

from __future__ import annotations

import asyncio
import logging
import re
import unicodedata
from collections.abc import Iterable
from typing import Any

import httpx

from . import recipe
from .import_status import Dataset

log = logging.getLogger(__name__)
CATALOGUE = {
    "Terrain and imagery": "Elevation|Slope|Aspect|Contours|Terrain roughness|Soil type|Bedrock|LiDAR|Aerial imagery|Satellite imagery",
    "Roads and streets": "Road centerlines|Road class|Intersections|Bridges|Tunnels|Speed limits|Lanes|Sidewalks|Cycleways|Pedestrian crossings",
    "Public transport": "Transit stops|Bus routes|Rail lines|Tram lines|Metro lines|Stations|Timetables|Service frequency|Ridership|Transit depots",
    "Rivers and coast": "River centerlines|Canals|Streams|Lakes|Shoreline|Tidal extent|Catchments|Wetlands|Flood storage|Surface water occurrence",
    "Drinking water and drainage": "Water mains|Water sources|Reservoirs|Pumping stations|Treatment plants|Sewer network|Storm drains|Outfalls|Service areas|Water quality",
    "Electricity and energy": "Power lines|Distribution lines|Substations|Power plants|Line voltage|Grid capacity|Solar potential|Wind potential|Energy demand|Storage sites",
    "Population and housing": "Population|Housing footprints|Building heights|Building parts|Households|Residential density|Building use|Floor area|Housing tenure|Vacancy|Age distribution",
    "Land use and buildings": "Land cover|Land parcels|Cadastral building footprints|Zoning|Building permits|Impervious surface|Industrial areas|Commercial areas|Heritage sites|Protected areas|Brownfields",
    "Parks and ecology": "Park boundaries|Street trees|Tree canopy|Tree height|Greenness|Biomass|Soil carbon|Habitat areas|Green corridors|Playgrounds|Sports facilities",
    "Hazards and climate": "River flood depth|Coastal flood depth|Heat projections|Wildfire zones|Seismic shaking|Liquefaction|Landslides|Rainfall|Wind climate|Air quality",
    "Public services": "Hospitals|Clinics|Schools|Emergency shelters|Fire stations|Police stations|Cooling centers|Libraries|Emergency routes|Service catchments",
    "Economy and utilities": "Employment centers|Freight terminals|Ports|Airports|Waste facilities|Waste collection routes|Telecommunications|Broadband coverage|District heating|Fuel networks",
}
GRID_BANDS = {
    "elevation": "elevation", "slope": "slope", "population": "population",
    "building-heights": "building_height_100m", "land-cover": "land_cover",
    "surface-water-occurrence": "water_occurrence", "river-flood-depth": "flood_river",
    "coastal-flood-depth": "flood_coast", "heat-projections": "hot_days", "wildfire-zones": "wildfire",
    "seismic-shaking": "quake_pga", "liquefaction": "liquefaction", "landslides": "landslide",
    "solar-potential": "solar_pvout", "wind-potential": "wind_power_100m", "greenness": "greenness",
    "biomass": "biomass", "tree-height": "tree_height",
}
FEATURE_EXPORTS = {
    "road-centerlines": "roads", "river-centerlines": "waterways", "rail-lines": "railways",
    "power-lines": "power_lines", "substations": "substations", "housing-footprints": "buildings",
    "protected-areas": "protected_areas",
}
OPEN_OUTPUTS = {
    "transit-stops": ("OpenStreetMap via Overpass", "osm.transit_stops"),
    "park-boundaries": ("OpenStreetMap via Overpass", "osm.parks"),
    "street-trees": ("OpenStreetMap via Overpass", "osm.trees"),
    "air-quality": ("Open-Meteo", "air.openmeteo"),
    "aerial-imagery": ("Spanish IGN / PNOA", "ortho"),
    "cadastral-building-footprints": ("Spanish Cadastre", "es.catastro.buildings"),
    "building-parts": ("Spanish Cadastre", "catastro.parts"),
}
# A portal is a place to search, never evidence that a particular asset exists.
EU = frozenset("AT BE BG HR CY CZ DK EE FI FR DE GR HU IE IT LV LT LU MT NL PL PT RO SK SI ES SE".split())
COUNTRY_ALIASES = {"SPAIN": "ES", "ESP": "ES", "UNITED STATES": "US", "USA": "US",
                   "UNITED KINGDOM": "GB", "UK": "GB", "PAKISTAN": "PK"}
ARCGIS_URL = "https://www.arcgis.com/sharing/rest/search"
EU_URL = "https://data.europa.eu/api/hub/search/search"
DATA_GOV_URL = "https://catalog.data.gov/api/3/action/package_search"
PUBLIC_ITEM = re.compile(r"[0-9a-f]{32}", re.IGNORECASE)
ALIASES = {
    "cycleways": ("carril bici", "carriles bici", "pistes cyclables", "radwege"),
    "storm-drains": ("desagües pluviales", "eaux pluviales", "regenwasserkanäle"),
    "sewer-network": ("red de saneamiento", "réseau d’assainissement"),
    "water-mains": ("red de abastecimiento", "réseau d’eau potable"),
    "land-parcels": ("parcelas catastrales", "parcelles cadastrales"),
    "building-permits": ("licencias de obra", "permis de construire"),
    "wetlands": ("humedales", "zones humides"),
    "hospitals": ("hospitales", "hôpitaux", "krankenhäuser"),
    "schools": ("centros educativos", "écoles", "schulen"),
}
DATA_GOV_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,180}", re.IGNORECASE)


def country_code(country: str) -> str:
    code = country.strip().upper()
    return COUNTRY_ALIASES.get(code, code)


def catalogue_hints(country: str) -> list[tuple[str, str]]:
    code = country_code(country)
    hints = []
    if code == "US":
        hints.append(("Data.gov", "https://catalog.data.gov/dataset/"))
    if code in EU:
        hints.append(("European Data Portal", "https://data.europa.eu/"))
    if code == "ES":
        hints.append(("Spain’s national geographic portal", "https://centrodedescargas.cnig.es/"))
    if code == "GB":
        hints.append(("UK Government Data", "https://www.data.gov.uk/"))
    return [*hints, ("ArcGIS Open Data", "https://hub.arcgis.com/search")]


def checklist(steps: Iterable[recipe.Step], listed: set[str], country: str) -> list[Dataset]:
    keys = {step.key for step in steps}
    rows = []
    for category, names in CATALOGUE.items():
        for title in names.split("|"):
            key = title.lower().replace(" ", "-")
            band, kind = GRID_BANDS.get(key), FEATURE_EXPORTS.get(key)
            source = None
            if band in listed or (kind and f"features.{kind}" in keys) or (key == "satellite-imagery" and "find_scenes" in keys):
                source = "PangeAI"
            elif key in OPEN_OUTPUTS and (key not in {"aerial-imagery", "cadastral-building-footprints", "building-parts"} or country_code(country) == "ES"):
                source = OPEN_OUTPUTS[key][0]
            rows.append(Dataset(id=key, category=category, title=title, source=source,
                                status="planned" if source else "unavailable"))
    return rows


def export_keys(row: Dataset, steps: Iterable[recipe.Step]) -> set[str]:
    if row.source != "PangeAI":
        return set()
    if row.id == "satellite-imagery":
        return {"find_scenes"}
    if kind := FEATURE_EXPORTS.get(row.id):
        return {f"features.{kind}"}
    band = GRID_BANDS.get(row.id)
    return {step.key for step in steps if band and band in step.args.get("layers", [])}


def search_text(value: str) -> str:
    folded = unicodedata.normalize("NFKD", value.casefold())
    return " ".join(re.findall(r"[^\W_]+", "".join(c for c in folded if not unicodedata.combining(c))))


def matches_dataset(row: Dataset, title: str) -> bool:
    text = f" {search_text(title)} "
    return any(f" {search_text(term)} " in text for term in (row.title, *ALIASES.get(row.id, ())))


def _match(rows: list[Dataset], items: list[tuple[str, str, str]]) -> dict[str, Dataset]:
    found = {}
    for row in rows:
        if row.status != "unavailable":
            continue
        for title, provider, url in items:
            if matches_dataset(row, title):
                found[row.id] = row.model_copy(update={"source": provider, "url": url, "status": "candidate"})
                break
    return found


async def search(city: str, country: str, bbox: list[float], rows: list[Dataset],
                 *, client: httpx.AsyncClient | None = None) -> dict[str, Dataset]:
    """Search known catalogue endpoints for locally relevant metadata, never item-supplied URLs."""
    region = ",".join(str(round(float(v), 5)) for v in bbox)
    limiter = asyncio.Semaphore(3)
    # ArcGIS search syntax is obtained from known titles, with a bounded city term.
    place = search_text(city)[:120]
    if not place:
        return {}

    async def query(url: str, params: dict[str, Any]) -> dict[str, Any]:
        async with limiter:
            try:
                response = await http.get(url, params=params, follow_redirects=False)
                response.raise_for_status()
                body = response.json()
                return body if isinstance(body, dict) else {}
            except (httpx.HTTPError, ValueError):
                log.info("Public catalogue search unavailable: %s", url)
                return {}

    def records(body: dict[str, Any]) -> list[dict[str, Any]]:
        results = body.get("results")
        return [row for row in results if isinstance(row, dict)] if isinstance(results, list) else []

    async def arcgis(terms: list[Dataset]) -> list[tuple[str, str, str]]:
        q = " OR ".join(f'title:"{term}"' for row in terms for term in (row.title, *ALIASES.get(row.id, ())))
        body = await query(ARCGIS_URL, {"q": f"({q}) AND access:public", "bbox": region, "f": "json", "num": 18})
        items = []
        for row in records(body):
            if PUBLIC_ITEM.fullmatch(str(row.get("id", ""))) and isinstance(row.get("title"), str):
                provider = str(row.get("owner") or "ArcGIS Open Data")[:120]
                items.append((row["title"], provider, f"https://www.arcgis.com/home/item.html?id={row['id']}"))
        return items

    async def data_gov() -> list[tuple[str, str, str]]:
        body = await query(DATA_GOV_URL, {"q": f'"{place}"', "rows": 30})
        payload = body.get("result")
        items = []
        for row in records(payload if isinstance(payload, dict) else {}):
            if DATA_GOV_ID.fullmatch(str(row.get("name", ""))) and isinstance(row.get("title"), str):
                items.append((row["title"], "Data.gov", f"https://catalog.data.gov/dataset/{row['name']}"))
        return items

    async def european_portal() -> list[tuple[str, str, str]]:
        body = await query(EU_URL, {"q": place, "filter": "dataset", "limit": 30})
        payload = body.get("result")
        items = []
        for row in records(payload if isinstance(payload, dict) else {}):
            if not DATA_GOV_ID.fullmatch(str(row.get("id", ""))):
                continue
            publisher_country = row.get("country")
            if not isinstance(publisher_country, dict) or publisher_country.get("id") != country_code(country).lower():
                continue
            titles = row.get("title")
            if isinstance(titles, dict):
                items.extend((title, "European Data Portal", f"https://data.europa.eu/data/datasets/{row['id']}")
                             for title in titles.values() if isinstance(title, str))
        return items

    async with httpx.AsyncClient(timeout=httpx.Timeout(4, connect=2)) as default:
        http = client or default
        gaps = [row for row in rows if row.status == "unavailable"]
        groups = [[row for row in gaps if row.category == category] for category in CATALOGUE]
        searches = [arcgis(group) for group in groups if group]
        if country_code(country) == "US":
            searches.append(data_gov())
        if country_code(country) in EU:
            searches.append(european_portal())
        if not searches:
            return {}
        tasks = [asyncio.create_task(lookup) for lookup in searches]
        try:
            done, _ = await asyncio.wait(tasks, timeout=16)
            # Preserve source priority, independent of provider latency.
            batches = [task.result() for task in tasks if task in done]
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
    return _match(rows, [item for batch in batches for item in batch])


def mark_imported(rows: list[Dataset], layers, assets, city_parts: dict[str, bytes]) -> None:
    """Only label material that made it into the published baseline as imported."""
    stored = {key: receipts for key, _title, receipts, _path in layers}
    stored.update({asset["key"]: asset["receipt_ids"] for asset in assets})
    bands: dict[str, set[str]] = {}
    for asset in assets:
        for band in (asset.get("meta") or {}).get("bands", []):
            if name := band.get("layer"):
                bands.setdefault(name, set()).update(asset["receipt_ids"])

    for row in rows:
        ids = None
        provider = row.source
        if kind := FEATURE_EXPORTS.get(row.id):
            ids = stored.get(f"osm.{kind}")
            provider = "PangeAI"
        elif band := GRID_BANDS.get(row.id):
            ids = bands.get(band)
            provider = "PangeAI"
        elif row.id == "satellite-imagery" and "ortho/sentinel2.png" in city_parts:
            ids = row.receipt_ids
        elif row.id == "aerial-imagery" and "ortho" in city_parts and row.status == "downloaded":
            ids = row.receipt_ids
        elif mapping := OPEN_OUTPUTS.get(row.id):
            provider, key = mapping
            ids = stored.get(key)
        public_ids = stored.get(f"public.{row.id}")
        if public_ids:
            ids = public_ids
            provider = row.source
        if ids:
            row.status = "imported"
            row.source = provider
            row.receipt_ids = sorted(set(ids))
            if not public_ids:
                row.url = None
        elif row.status == "downloaded":
            row.status = "skipped"
