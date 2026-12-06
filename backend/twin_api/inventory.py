"""What the database holds for a project, grouped by what the data is about.

The Data page of the web app shows it. Topics (hazards, people, buildings, mobility,
green and water, energy, imagery and terrain, the 3D city, plan and numbers) list
items such as "River flood, 1-in-500 years" or "Building footprints". Each item says
whether the current revision has it, how much there is, and where it came from
(PangeAI call ids, OpenStreetMap through a PangeAI export, derived numbers).

The evidence for an item is whatever the data source serves for the project: vector
layers, grid bands of the stored GeoTIFFs, 3D city parts, register numbers, the
check_city answer and the receipts of the PangeAI calls. A new kind of data shows up
through the shared city dataset registry. Models and the legacy inventory
groupings are below. Example:
contracts/examples/project-inventory.json.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from pydantic import BaseModel
from sqlalchemy import func, select

from .agreement.models import Comparison
from .city_datasets import DATASETS, DISCOVERY_CATEGORIES, dataset_id_for_storage
from .db import projects, receipts, revision_city_parts, revision_layers, revisions
from .sources import AssetInfo, DataSource, GridMeta, LayerInfo, PostGISSource


class Source(BaseModel):
    kind: str  # pangeai, osm, open_data, derived, imagery
    label: str
    call_ids: list[str] = []
    license: str | None = None  # open data: from the receipts table
    attribution: str | None = None


class InventoryItem(BaseModel):
    key: str
    title: str
    status: str  # available, partial (hazard not modelled here), missing
    summary: str | None = None  # the one line that matters, e.g. residents in the zone
    details: list[str] = []  # how much: features, cells, bands, sizes
    sources: list[Source] = []
    layer_keys: list[str] = []  # GeoJSON layers to open (/layers/{key})
    asset_keys: list[str] = []  # grid files (/assets/{key})
    bytes: int | None = None
    comparisons: list[Comparison] = []  # source agreement results for this item
    dataset_ids: list[str] = []  # canonical source dataset identities


class InventoryTopic(BaseModel):
    key: str
    title: str
    items: list[InventoryItem]

    @property
    def available(self) -> int:
        return sum(1 for i in self.items if i.status == "available")


class DatasetCategory(BaseModel):
    """One category of the shared import checklist (twin_api.city_datasets)."""

    title: str
    dataset_ids: list[str]
    dataset_titles: list[str]


class Inventory(BaseModel):
    project_id: str
    source: str
    revision: int | None
    revision_created_at: datetime | None
    data_version: str | None
    topics: list[InventoryTopic]
    categories: list[DatasetCategory] = []  # the 12 checklist categories, for coverage tiles


CATEGORIES = [
    DatasetCategory(title=title, dataset_ids=[d.id for d in datasets], dataset_titles=[d.title for d in datasets])
    for title, datasets in DISCOVERY_CATEGORIES.items()
]


@dataclass(frozen=True)
class Entry:
    topic: str
    key: str
    title: str
    layers: tuple[str, ...] = ()  # layer keys of the revision
    bands: tuple[str, ...] = ()  # export_grid band layers, before any ":" (e.g. land_cover)
    city: tuple[str, ...] = ()  # 3D city parts
    city_prefix: str | None = None  # city parts by prefix (aerial photos)
    city_exclude: tuple[str, ...] = ()  # parts under city_prefix that another item lists
    hazard: str | None = None  # check_city hazard layer
    numbers: tuple[str, ...] = ()  # register number id fragments
    assets: tuple[str, ...] = ()  # revision asset keys (images, JSON), not grid bands
    search_tool: str | None = None  # search receipts are provenance for the stored item
    note: str | None = None  # shown when missing
    dataset_id: str | None = None  # registry-generated entries may have no adapter yet

    @property
    def dataset_ids(self) -> list[str]:
        if self.dataset_id:
            return [self.dataset_id]
        city = (*self.city, self.city_prefix.rstrip("/")) if self.city_prefix else self.city
        return list(dict.fromkeys(
            dataset_id for kind, keys in (("band", self.bands), ("layer", self.layers),
                                           ("asset", self.assets), ("city", city))
            for key in keys if (dataset_id := dataset_id_for_storage(kind, key))
        ))


TOPICS = [
    ("hazards", "Hazards (worst cases)"),
    ("people", "People and housing"),
    ("buildings", "Buildings and land"),
    ("mobility", "Mobility"),
    ("green", "Green and water"),
    ("energy", "Energy and services"),
    ("imagery", "Imagery and terrain"),
    ("city3d", "3D city model"),
    ("plan", "Plan and numbers"),
]

CATALOGUE = [
    Entry("hazards", "flood_river", "River flood, 1-in-500 years", bands=("flood_river",), hazard="flood_river",
          numbers=(".flood_river.",)),
    Entry("hazards", "flood_coast", "Coastal flood, worst case", bands=("flood_coast",), hazard="flood_coast",
          numbers=(".flood_coast.",)),
    Entry("hazards", "wildfire", "Wildfire (wildland-urban interface)", bands=("wildfire",), hazard="wildfire",
          numbers=(".wildfire.",)),
    Entry("hazards", "quake_pga", "Earthquake shaking", bands=("quake_pga",), hazard="quake_pga", numbers=(".quake_pga.",)),
    Entry("hazards", "liquefaction", "Liquefaction", bands=("liquefaction",), hazard="liquefaction",
          numbers=(".liquefaction.",)),
    Entry("hazards", "landslide", "Landslide", bands=("landslide",), hazard="landslide", numbers=(".landslide.",)),
    Entry("hazards", "hot_days", "Heat (hot days)", bands=("hot_days", "cooling_degree_days"), hazard="hot_days",
          numbers=(".hot_days.", ".heat.")),
    Entry("hazards", "heat_priority", "Heat priority areas (analysis)", layers=("analysis.heat_priority",),
          numbers=(".analysis.heat_priority.",)),
    Entry("hazards", "climate", "Climate (Open-Meteo)", assets=("climate.openmeteo",), numbers=(".climate.",)),
    Entry("hazards", "air", "Air quality (Open-Meteo)", assets=("air.openmeteo",), numbers=(".air.",)),
    Entry("people", "population", "Population per cell", bands=("population",),
          numbers=(".population.residents",)),
    Entry("people", "built_surface", "Built surface", bands=("built_surface",)),
    Entry("people", "housing_plan", "Housing plan districts", layers=("plan.districts", "plan.freed_land", "plan.phases"),
          numbers=(".plan.",)),
    Entry("people", "exposure", "Residents exposed (analysis)", numbers=(".exposure.", ".today.any_zone.")),
    Entry("buildings", "footprints", "Building footprints", layers=("osm.buildings",), city=("buildings",)),
    Entry("buildings", "heights", "Building heights", bands=("building_height_100m",)),
    Entry("buildings", "land_cover", "Land cover", bands=("land_cover",)),
    Entry("buildings", "at_risk", "Buildings at risk (analysis)", layers=("analysis.buildings_at_risk",),
          numbers=(".analysis.buildings_at_risk.",)),
    Entry("buildings", "protected", "Protected areas", layers=("osm.protected_areas",)),
    Entry("mobility", "roads", "Roads and paths", layers=("osm.roads",), city=("roads",)),
    Entry("mobility", "railways", "Railways", layers=("osm.railways",)),
    Entry("mobility", "transit", "Public transport stops and routes", layers=("osm.transit_stops", "osm.transit_routes"),
          numbers=(".osm.transit",)),
    Entry("mobility", "shelter_routes", "Routes to shelters", layers=("systems.shelter_routes",)),
    Entry("green", "trees", "Trees and tree height", layers=("osm.trees",), bands=("tree_height",), city=("trees",)),
    Entry("green", "parks", "Parks and green spaces", layers=("osm.parks", "plan.green_access_gaps")),
    Entry("green", "greenness", "Greenness and biomass", bands=("greenness", "biomass")),
    Entry("green", "waterways", "Rivers and canals", layers=("osm.waterways",)),
    Entry("green", "water_occurrence", "Permanent water", bands=("water_occurrence",)),
    Entry("energy", "power_lines", "Power lines", layers=("osm.power_lines",)),
    Entry("energy", "substations", "Substations", layers=("osm.substations",)),
    Entry("energy", "solar_wind", "Solar and wind potential", bands=("solar_pvout", "wind_power_100m")),
    Entry("energy", "systems", "City systems sites (energy, shelters, shade)", layers=("systems.sites",)),
    Entry("energy", "amenities", "Schools, hospitals and other services", layers=("osm.amenities",),
          numbers=(".osm.amenities",)),
    Entry("energy", "services_at_risk", "Services at risk (analysis)", layers=("analysis.services_at_risk",),
          numbers=(".analysis.services_at_risk.",)),
    Entry("imagery", "elevation", "Elevation and slope", bands=("elevation", "slope")),
    Entry("imagery", "aerial", "Aerial photos", city_prefix="ortho/", city_exclude=("ortho/sentinel2.png",),
          note="Not stored yet; the 3D twin's city seed adds them."),
    Entry("imagery", "satellite", "Sentinel-2 satellite image", city=("ortho/sentinel2.png",), search_tool="find_scenes",
          note="No Sentinel-2 image is stored for this revision."),
    Entry("plan", "utopia", "Proposal features", layers=("features.utopia",)),
    Entry("city3d", "meta", "Frame and extent", city=("meta",)),
    Entry("city3d", "city_buildings", "Buildings with heights", city=("buildings",)),
    Entry("city3d", "city_roads", "Road and path network", city=("roads",)),
    Entry("city3d", "city_trees", "Trees", city=("trees",)),
    Entry("city3d", "city_grids", "Ground cover and hazard grids", city=("grids",)),
]


@dataclass
class Evidence:
    layers: dict[str, dict[str, Any]] = field(default_factory=dict)  # key -> {title, receipts, count}
    bands: dict[str, list[dict[str, Any]]] = field(default_factory=dict)  # band -> assets
    assets: dict[str, dict[str, Any]] = field(default_factory=dict)  # asset key -> record
    city: dict[str, int] = field(default_factory=dict)  # part -> bytes
    hazards: dict[str, dict[str, Any]] = field(default_factory=dict)
    check_call: str | None = None
    numbers: list[Any] = field(default_factory=list)
    receipts: dict[str, list[str]] = field(default_factory=dict)  # tool -> call ids
    providers: dict[str, dict[str, Any]] = field(default_factory=dict)  # call id -> {source, license, attribution}


SOURCE_KINDS = {"pangeai", "osm", "open_data", "derived", "imagery"}


def _providers(ids: list[str], ev: Evidence) -> dict[str, list[str]]:
    """Group open-data receipt ids by provider (receipts.source), or one 'Open data' group."""
    groups: dict[str, list[str]] = {}
    for i in ids:
        provider = (ev.providers.get(i) or {}).get("source")
        label = f"Open data: {provider}" if provider and provider != "pangeai" else "Open data"
        groups.setdefault(label, []).append(i)
    return groups


def _fmt(n: float) -> str:
    return f"{n:,.0f}"


def _size(n: int) -> str:
    for unit, step in (("GB", 1e9), ("MB", 1e6), ("kB", 1e3)):
        if n >= step:
            return f"{n / step:.1f} {unit}"
    return f"{n} B"


def _item(entry: Entry, ev: Evidence) -> InventoryItem:
    found = 0
    details: list[str] = []
    sources: dict[tuple[str, str], set[str]] = {}
    layer_keys: list[str] = []
    asset_keys: list[str] = []
    size = 0

    def add_source(kind: str, label: str, ids) -> None:
        sources.setdefault((kind, label), set()).update(i for i in ids if i)

    dataset_ids = entry.dataset_ids
    public_layers = tuple(DATASETS[dataset_id].public_layer for dataset_id in dataset_ids)
    for key in (*entry.layers, *public_layers):
        layer = ev.layers.get(key)
        if layer:
            found += 1
            layer_keys.append(key)
            if layer.get("count") is not None:
                details.append(f"{_fmt(layer['count'])} features in {key}")
            ids = [i for i in layer["receipts"] if i]
            open_ids = ids if key.startswith("public.") else [i for i in ids if i.startswith("src_")]
            if open_ids:
                for label, group in _providers(open_ids, ev).items():
                    add_source("open_data", label, group)
            if key.startswith("osm.") and len(open_ids) < len(ids):
                add_source("osm", "OpenStreetMap / Overture via PangeAI export_features",
                           [i for i in ids if i not in open_ids])
            elif not key.startswith(("osm.", "public.")):
                add_source("derived", "Analysis", [i for i in ids if i not in open_ids])
    for band in entry.bands:
        assets = ev.bands.get(band)
        if assets:
            found += 1
            for a in assets:
                if a["key"] not in asset_keys:
                    asset_keys.append(a["key"])
                    size += a["bytes"]
                    details.append(f"{band}: {a['detail']} in {a['key']}")
                add_source("pangeai", "PangeAI export_grid", a["receipts"])
    for key in entry.assets:
        record = ev.assets.get(key)
        if record:
            found += 1
            if key not in asset_keys:
                asset_keys.append(key)
                size += record["bytes"]
            details.append(f"{key}: {_size(record['bytes'])}")
            ids = [i for i in record["receipts"] if i]
            if any(i.startswith("src_") for i in ids):
                for label, group in _providers(ids, ev).items():
                    add_source("open_data", label, group)
            else:
                add_source("pangeai", f"PangeAI ({key})", ids)
    for part in entry.city:
        if part in ev.city:
            found += 1
            size += ev.city[part]
            details.append(f"3D part {part}: {_size(ev.city[part])}")
            add_source("derived", "3D city build", [])
    if entry.city_prefix:
        parts = {k: v for k, v in ev.city.items()
                 if k.startswith(entry.city_prefix) and k not in entry.city_exclude}
        if parts:
            found += 1
            size += sum(parts.values())
            details.append(f"{len(parts)} parts, {_size(sum(parts.values()))}")
            add_source("imagery", "Aerial photos", [])
    if entry.search_tool and (ids := ev.receipts.get(entry.search_tool)):
        details.append(f"{len(ids)} {entry.search_tool} calls")
        add_source("pangeai", f"PangeAI {entry.search_tool}", ids)

    summary = None
    if entry.hazard and entry.hazard in ev.hazards:
        h = ev.hazards[entry.hazard]
        if h.get("modelled"):
            residents = h.get("residents_in_zone")
            parts = []
            if residents is not None:
                parts.append(f"{_fmt(residents)} residents in the zone today")
            if h.get("meets_threshold") is not None:
                parts.append("meets the hazard threshold" if h["meets_threshold"] else "below the hazard threshold")
            summary = "; ".join(parts) or None
        else:
            summary = f"Not modelled here: {h.get('reason') or 'no reason given'}"
        add_source("pangeai", "PangeAI check_city", [ev.check_call])
        found += 1 if h.get("modelled") else 0
    matching = [n for n in ev.numbers if any(f in n.id for f in entry.numbers)] if entry.numbers else []
    if matching:
        details.append(f"{len(matching)} register numbers")
        by_kind: dict[str, list[str]] = {}
        for n in matching:
            by_kind.setdefault((n.source or {}).get("kind") or "derived", []).append(n.call_id)
        for kind, ids in by_kind.items():
            add_source(kind if kind in SOURCE_KINDS else "derived", f"Register numbers ({kind})", ids[:20])
        found += 1

    # Partial marks a hazard the toolkit does not model here although other data exists.
    hazard = ev.hazards.get(entry.hazard) if entry.hazard else None
    if found == 0:
        status = "missing"
    elif hazard is not None and not hazard.get("modelled"):
        status = "partial"
    else:
        status = "available"
    if status == "missing" and entry.note:
        summary = summary or entry.note
    return InventoryItem(
        key=entry.key, title=entry.title, status=status, summary=summary, details=details,
        sources=[_source(k, label, ids, ev) for (k, label), ids in sources.items()],
        layer_keys=layer_keys, asset_keys=asset_keys, bytes=size or None, dataset_ids=dataset_ids,
    )


def _source(kind: str, label: str, ids: set[str], ev: Evidence) -> Source:
    """A source row; open data carries the license and attribution of its receipts."""
    licenses = {ev.providers[i].get("license") for i in ids if i in ev.providers} - {None}
    credits = {ev.providers[i].get("attribution") for i in ids if i in ev.providers} - {None}
    return Source(kind=kind, label=label, call_ids=sorted(ids),
                  license="; ".join(sorted(licenses)) or None, attribution="; ".join(sorted(credits)) or None)


def build(source: DataSource, project_id: str, *, layers: list[LayerInfo] | None = None,
          assets: list[AssetInfo] | None = None) -> Inventory | None:
    if layers is None:
        layers = source.list_layers(project_id)
    if layers is None:
        return None
    ev = Evidence()
    for layer in layers:
        if layer.available:
            ev.layers[layer.key] = {"title": layer.title, "receipts": layer.receipt_ids, "count": None}
    if assets is None:
        assets = source.list_assets(project_id) or []
    for asset in assets:
        if asset.kind == "thumbnail":  # the gallery preview is not data
            continue
        record = {"key": asset.key, "bytes": asset.bytes, "receipts": asset.receipt_ids, "detail": asset.kind}
        ev.assets[asset.key] = record
        if not isinstance(asset.meta, GridMeta):
            continue
        meta = asset.meta
        record["detail"] = f"{meta.width} x {meta.height} cells" + (f" of {meta.cell_m:g} m" if meta.cell_m else "")
        for band in meta.bands:
            ev.bands.setdefault(band.layer.split(":", 1)[0], [])
            if record not in ev.bands[band.layer.split(":", 1)[0]]:
                ev.bands[band.layer.split(":", 1)[0]].append(record)
    ev.numbers = source.list_numbers(project_id) or []

    revision = created = data_version = None
    if not isinstance(source, PostGISSource):
        from .city.models import CITY_PARTS

        for part in CITY_PARTS:
            body = source.get_city(project_id, part)
            if body is not None:
                ev.city[part] = len(body)
    if isinstance(source, PostGISSource):
        with source.engine.connect() as connection:
            project = connection.execute(select(projects).where(projects.c.id == project_id)).mappings().one()
            pinned = source._project_row(connection, project_id)
            revision = pinned.current_revision
            check = project["check"] or {}
            if revision == project["current_revision"]:
                ev.check_call = check.get("call_id")
                ev.hazards = {h["layer"]: h for h in check.get("hazards") or []}
            rev = None
            if revision is not None:
                rev = connection.execute(select(revisions).where(
                    revisions.c.project_id == project_id, revisions.c.revision == revision)).mappings().one()
                created, data_version = rev["created_at"], rev["data_version"]
                for key, count in connection.execute(
                    select(revision_layers.c.key, revision_layers.c.feature_count)
                    .where(revision_layers.c.project_id == project_id, revision_layers.c.revision == revision)
                ):
                    if key in ev.layers:
                        ev.layers[key]["count"] = count
                ev.city = dict(connection.execute(
                    select(revision_city_parts.c.part, func.length(revision_city_parts.c.body))
                    .where(revision_city_parts.c.project_id == project_id,
                           revision_city_parts.c.revision == revision)
                ).all())
            extra = [c for c in ("source", "license", "attribution") if c in receipts.c]
            receipt_query = select(receipts.c.tool, receipts.c.call_id, *(receipts.c[c] for c in extra)).where(
                receipts.c.project_id == project_id,
            )
            if rev is not None and revision != project["current_revision"]:
                recorded = set(rev["receipt_ids"])
                for entry in (*ev.layers.values(), *ev.assets.values()):
                    recorded.update(entry["receipts"])
                recorded.update(n.call_id for n in ev.numbers if n.call_id)
                receipt_query = receipt_query.where(receipts.c.call_id.in_(recorded))
            for row in connection.execute(receipt_query).mappings():
                ev.receipts.setdefault(row["tool"], []).append(row["call_id"])
                if extra:
                    ev.providers[row["call_id"]] = {c: row[c] for c in extra}

    comparisons = source.comparisons(project_id) or []
    topics = [
        InventoryTopic(key=key, title=title, items=[_item(e, ev) for e in CATALOGUE if e.topic == key])
        for key, title in TOPICS
    ]
    represented = {dataset_id for topic in topics for item in topic.items for dataset_id in item.dataset_ids}
    for category, datasets in DISCOVERY_CATEGORIES.items():
        key = f"dataset:{datasets[0].id}"
        items = [
            _item(Entry(key, dataset.id, dataset.title, layers=dataset.storage_keys("layer"),
                        bands=dataset.storage_keys("band"), assets=dataset.storage_keys("asset"),
                        city=dataset.storage_keys("city"), dataset_id=dataset.id), ev)
            for dataset in datasets if dataset.id not in represented
        ]
        if items:
            topics.append(InventoryTopic(key=key, title=category, items=items))
    for topic in topics:
        for item in topic.items:
            item.comparisons = [c for c in comparisons if c.item == item.key]
    plan = next(t for t in topics if t.key == "plan")
    verified = sum(1 for n in ev.numbers if n.verified)
    plan.items.append(InventoryItem(
        key="numbers", title="Register numbers", status="available" if ev.numbers else "missing",
        summary=f"{verified} of {len(ev.numbers)} verified with a call id" if ev.numbers else None,
        sources=[Source(kind="derived", label="Register (data/numbers.json or check_city)")],
    ))
    return Inventory(project_id=project_id, source=source.name, revision=revision,
                     revision_created_at=created, data_version=data_version, topics=topics,
                     categories=CATEGORIES)
