"""Discover public data for a located city. Only configured adapters import files."""

from __future__ import annotations

import asyncio
import logging
import re
import unicodedata
from collections.abc import Iterable
from typing import Any

import httpx

from ..city_datasets import DATASETS, DISCOVERY_CATEGORIES
from . import recipe
from .import_status import Dataset

log = logging.getLogger(__name__)
# A portal is a place to search, never evidence that a particular asset exists.
EU = frozenset("AT BE BG HR CY CZ DK EE FI FR DE GR HU IE IT LV LT LU MT NL PL PT RO SK SI ES SE".split())
COUNTRY_ALIASES = {"SPAIN": "ES", "ESP": "ES", "UNITED STATES": "US", "USA": "US",
                   "UNITED KINGDOM": "GB", "UK": "GB", "PAKISTAN": "PK"}
ARCGIS_URL = "https://www.arcgis.com/sharing/rest/search"
EU_URL = "https://data.europa.eu/api/hub/search/search"
DATA_GOV_URL = "https://catalog.data.gov/api/3/action/package_search"
PUBLIC_ITEM = re.compile(r"[0-9a-f]{32}", re.IGNORECASE)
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
    code = country_code(country)
    rows = []
    for category, datasets in DISCOVERY_CATEGORIES.items():
        for dataset in datasets:
            output = dataset.open_output
            source = None
            if (dataset.band in listed or (dataset.feature and f"features.{dataset.feature}" in keys)
                    or (dataset.scene and dataset.scene in keys)):
                source = "PangeAI"
            elif output and (output.country is None or code == output.country):
                source = output.provider
            rows.append(Dataset(id=dataset.id, category=category, title=dataset.title, source=source,
                                status="planned" if source else "unavailable"))
    return rows


def export_keys(row: Dataset, steps: Iterable[recipe.Step]) -> set[str]:
    dataset = DATASETS.get(row.id)
    if row.source != "PangeAI" or dataset is None:
        return set()
    if dataset.scene:
        return {dataset.scene}
    if dataset.feature:
        return {f"features.{dataset.feature}"}
    return {step.key for step in steps if dataset.band and dataset.band in step.args.get("layers", [])}


def search_terms(row: Dataset) -> tuple[str, ...]:
    dataset = DATASETS.get(row.id)
    return (row.title, *dataset.aliases) if dataset else (row.title,)


def search_text(value: str) -> str:
    folded = unicodedata.normalize("NFKD", value.casefold())
    return " ".join(re.findall(r"[^\W_]+", "".join(c for c in folded if not unicodedata.combining(c))))


def matches_dataset(row: Dataset, title: str) -> bool:
    text = f" {search_text(title)} "
    return any(f" {search_text(term)} " in text for term in search_terms(row))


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


# A record whose extent is this many times larger than the project bbox is a national or
# global listing; its title matched, not its place.
MAX_EXTENT_RATIO = 400.0


def covers_city(extent: Any, bbox: list[float]) -> bool:
    """True when an ArcGIS extent [[xmin, ymin], [xmax, ymax]] overlaps the project bbox
    and is not far larger than it. The catalogue's own bbox filter also returns records
    elsewhere (a Centennial, Colorado record for San Francisco), so this is checked here."""
    try:
        (xmin, ymin), (xmax, ymax) = ((float(a), float(b)) for a, b in extent)
    except (TypeError, ValueError):
        return False
    west, south, east, north = (float(v) for v in bbox)
    if xmax <= west or xmin >= east or ymax <= south or ymin >= north:
        return False
    area = max((east - west) * (north - south), 1e-9)
    return (xmax - xmin) * (ymax - ymin) <= MAX_EXTENT_RATIO * area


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
        q = " OR ".join(f'title:"{term}"' for row in terms for term in search_terms(row))
        body = await query(ARCGIS_URL, {"q": f"({q}) AND access:public", "bbox": region, "f": "json", "num": 18})
        items = []
        for row in records(body):
            if (PUBLIC_ITEM.fullmatch(str(row.get("id", ""))) and isinstance(row.get("title"), str)
                    and covers_city(row.get("extent"), bbox)):
                provider = f"ArcGIS Online: {row['title']}"[:160]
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
        groups = [[row for row in gaps if row.category == category] for category in DISCOVERY_CATEGORIES]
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
        dataset = DATASETS.get(row.id)
        if dataset is None:
            continue
        ids = None
        provider = row.source
        if kind := dataset.feature:
            ids = stored.get(f"osm.{kind}")
            provider = "PangeAI"
        elif band := dataset.band:
            ids = bands.get(band)
            provider = "PangeAI"
        elif dataset.scene and any(key in city_parts for key in dataset.storage_keys("city")):
            ids = row.receipt_ids
        elif (dataset.open_output and dataset.open_output.kind == "city"
              and dataset.open_output.key in city_parts and row.status == "downloaded"):
            ids = row.receipt_ids
        elif output := dataset.open_output:
            provider = output.provider
            ids = stored.get(output.key)
        public_ids = stored.get(dataset.public_layer)
        if public_ids:
            ids = public_ids
            provider = row.source
        if ids:
            row.status = "imported"
            row.source = provider
            row.receipt_ids = sorted(set(ids))
            if not public_ids:
                row.url = None
        elif row.status in ("downloaded", "planned", "downloading"):
            row.status = "skipped"  # a source was chosen but gave nothing for this city
