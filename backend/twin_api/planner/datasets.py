"""Dataset-to-objective/step mapping and project readiness summary."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from ..city_datasets import DATASETS, DISCOVERY_CATEGORIES, CityDataset, dataset_id_for_storage
from ..inventory import Inventory, build as build_inventory
from ..sources import DataSource, GridMeta, PostGISSource

ObjectiveKey = Literal[
    "hazard_exposure",
    "relocation_capacity",
    "receiving_suitability",
    "connectivity",
    "transit_access",
    "service_access",
    "infrastructure_risk",
    "clean_power",
    "heat_shade",
    "flood_storage",
    "habitat_carbon",
    "park_access",
    "job_access",
    "context",
]

StepKey = Literal[
    "housing",
    "roads",
    "transmission",
    "parks",
    "buildings",
    "active_travel",
    "transit",
    "clean_power",
    "heat",
    "wetlands",
    "shelters",
    "services",
    "habitat",
]

RoleKey = Literal["primary", "constraint", "fallback", "context"]

OBJECTIVES: tuple[ObjectiveKey, ...] = (
    "hazard_exposure",
    "relocation_capacity",
    "receiving_suitability",
    "connectivity",
    "transit_access",
    "service_access",
    "infrastructure_risk",
    "clean_power",
    "heat_shade",
    "flood_storage",
    "habitat_carbon",
    "park_access",
    "job_access",
    "context",
)

PLANNER_STEPS: tuple[StepKey, ...] = (
    "housing",
    "roads",
    "transmission",
    "parks",
    "buildings",
    "active_travel",
    "transit",
    "clean_power",
    "heat",
    "wetlands",
    "shelters",
    "services",
    "habitat",
)


@dataclass(frozen=True)
class DatasetMapping:
    """Planning role and objective/step bindings for one canonical CityDataset id."""

    dataset_id: str
    objectives: tuple[ObjectiveKey, ...]
    steps: tuple[StepKey, ...]
    role: RoleKey
    fallback_for: tuple[str, ...] = ()

    @property
    def dataset(self) -> CityDataset:
        return DATASETS[self.dataset_id]


def _m(
    dataset_id: str,
    objectives: tuple[ObjectiveKey, ...],
    steps: tuple[StepKey, ...],
    role: RoleKey,
    fallback_for: tuple[str, ...] = (),
) -> tuple[str, DatasetMapping]:
    return dataset_id, DatasetMapping(
        dataset_id=dataset_id,
        objectives=objectives,
        steps=steps,
        role=role,
        fallback_for=fallback_for,
    )


DATASET_MAP: dict[str, DatasetMapping] = dict([
    # Terrain and imagery (10)
    _m("elevation", ("flood_storage", "hazard_exposure"), ("wetlands", "buildings"), "primary"),
    _m("slope", ("connectivity", "receiving_suitability", "flood_storage"), ("active_travel", "housing", "wetlands"), "primary"),
    _m("aspect", ("clean_power", "heat_shade"), ("clean_power", "heat"), "context"),
    _m("contours", ("flood_storage", "context"), ("wetlands",), "fallback", ("elevation",)),
    _m("terrain-roughness", ("flood_storage", "connectivity"), ("wetlands", "active_travel"), "context"),
    _m("soil-type", ("flood_storage", "habitat_carbon", "hazard_exposure"), ("wetlands", "habitat"), "constraint"),
    _m("bedrock", ("receiving_suitability", "hazard_exposure"), ("housing", "buildings"), "context"),
    _m("lidar", ("flood_storage", "heat_shade", "relocation_capacity"), ("buildings", "wetlands", "heat"), "fallback",
       ("elevation", "building-heights", "tree-height")),
    _m("aerial-imagery", ("context",), (), "context"),
    _m("satellite-imagery", ("context", "habitat_carbon"), (), "context"),

    # Roads and streets (10)
    _m("road-centerlines", ("connectivity", "park_access", "transit_access"),
       ("roads", "parks", "active_travel", "transit"), "primary"),
    _m("road-class", ("connectivity",), ("roads", "active_travel"), "primary"),
    _m("intersections", ("connectivity",), ("roads", "active_travel"), "context"),
    _m("bridges", ("connectivity", "infrastructure_risk"), ("roads", "active_travel"), "constraint"),
    _m("tunnels", ("connectivity", "infrastructure_risk"), ("roads", "transit"), "constraint"),
    _m("speed-limits", ("connectivity",), ("roads", "active_travel"), "context"),
    _m("lanes", ("connectivity",), ("roads",), "context"),
    _m("sidewalks", ("connectivity", "park_access", "service_access"), ("active_travel", "parks"), "primary"),
    _m("cycleways", ("connectivity",), ("active_travel",), "primary"),
    _m("pedestrian-crossings", ("connectivity",), ("active_travel",), "context"),

    # Public transport (10)
    _m("transit-stops", ("transit_access",), ("transit",), "primary"),
    _m("bus-routes", ("transit_access",), ("transit",), "fallback", ("transit-routes",)),
    _m("rail-lines", ("transit_access", "connectivity"), ("transit", "roads"), "primary"),
    _m("tram-lines", ("transit_access",), ("transit",), "primary"),
    _m("metro-lines", ("transit_access",), ("transit",), "primary"),
    _m("stations", ("transit_access",), ("transit",), "fallback", ("transit-stops",)),
    _m("timetables", ("transit_access",), ("transit",), "context"),
    _m("service-frequency", ("transit_access",), ("transit",), "context"),
    _m("ridership", ("transit_access",), ("transit",), "context"),
    _m("transit-depots", ("infrastructure_risk", "transit_access"), ("transit", "services"), "constraint"),

    # Rivers and coast (10)
    _m("river-centerlines", ("flood_storage", "hazard_exposure"), ("wetlands", "parks"), "primary"),
    _m("canals", ("flood_storage", "hazard_exposure"), ("wetlands",), "primary"),
    _m("streams", ("flood_storage",), ("wetlands",), "fallback", ("river-centerlines",)),
    _m("lakes", ("flood_storage", "receiving_suitability"), ("wetlands", "housing", "parks"), "constraint"),
    _m("shoreline", ("hazard_exposure", "flood_storage"), ("wetlands", "habitat"), "constraint"),
    _m("tidal-extent", ("hazard_exposure", "flood_storage"), ("wetlands", "housing"), "constraint"),
    _m("catchments", ("flood_storage",), ("wetlands",), "primary"),
    _m("wetlands", ("flood_storage", "habitat_carbon", "receiving_suitability"),
       ("wetlands", "habitat", "housing", "parks"), "primary"),
    _m("flood-storage", ("flood_storage",), ("wetlands",), "primary"),
    _m("surface-water-occurrence", ("flood_storage", "receiving_suitability"), ("wetlands", "housing"), "constraint"),

    # Drinking water and drainage (10)
    _m("water-mains", ("infrastructure_risk",), ("services", "buildings"), "primary"),
    _m("water-sources", ("infrastructure_risk", "receiving_suitability"), ("services", "wetlands"), "constraint"),
    _m("reservoirs", ("flood_storage", "infrastructure_risk"), ("wetlands", "services"), "constraint"),
    _m("pumping-stations", ("infrastructure_risk", "flood_storage"), ("services", "wetlands"), "primary"),
    _m("treatment-plants", ("infrastructure_risk",), ("services",), "primary"),
    _m("sewer-network", ("infrastructure_risk", "flood_storage"), ("wetlands", "services"), "context"),
    _m("storm-drains", ("flood_storage", "infrastructure_risk"), ("wetlands",), "primary"),
    _m("outfalls", ("flood_storage", "infrastructure_risk"), ("wetlands",), "context"),
    _m("service-areas", ("service_access", "infrastructure_risk"), ("services",), "context"),
    _m("water-quality", ("habitat_carbon", "flood_storage"), ("wetlands", "habitat"), "context"),

    # Electricity and energy (10)
    _m("power-lines", ("infrastructure_risk", "clean_power"), ("transmission", "clean_power"), "primary"),
    _m("distribution-lines", ("infrastructure_risk",), ("transmission",), "fallback", ("power-lines",)),
    _m("substations", ("infrastructure_risk", "clean_power"), ("transmission", "clean_power"), "primary"),
    _m("power-plants", ("infrastructure_risk", "clean_power"), ("transmission", "clean_power"), "constraint"),
    _m("line-voltage", ("infrastructure_risk",), ("transmission",), "context"),
    _m("grid-capacity", ("clean_power", "infrastructure_risk"), ("transmission", "clean_power"), "constraint"),
    _m("solar-potential", ("clean_power",), ("clean_power",), "primary"),
    _m("wind-potential", ("clean_power",), ("clean_power",), "primary"),
    _m("energy-demand", ("clean_power", "heat_shade"), ("clean_power", "buildings"), "context"),
    _m("storage-sites", ("clean_power",), ("clean_power",), "primary"),

    # Population and housing (11)
    _m("population",
       ("hazard_exposure", "relocation_capacity", "connectivity", "transit_access",
        "service_access", "park_access", "heat_shade"),
       ("housing", "roads", "parks", "active_travel", "transit", "heat", "shelters", "wetlands"), "primary"),
    _m("housing-footprints", ("relocation_capacity", "hazard_exposure"),
       ("buildings", "housing", "clean_power"), "primary"),
    _m("building-heights", ("relocation_capacity", "hazard_exposure"), ("buildings", "housing"), "primary"),
    _m("building-parts", ("relocation_capacity",), ("buildings",), "context"),
    _m("households", ("relocation_capacity", "hazard_exposure"), ("housing",), "fallback", ("population",)),
    _m("residential-density", ("relocation_capacity",), ("housing",), "fallback", ("floor-area", "population")),
    _m("building-use", ("relocation_capacity", "receiving_suitability"), ("buildings", "housing"), "primary"),
    _m("floor-area", ("relocation_capacity",), ("housing", "buildings"), "primary"),
    _m("housing-tenure", ("relocation_capacity",), ("housing",), "context"),
    _m("vacancy", ("relocation_capacity",), ("housing", "buildings"), "primary"),
    _m("age-distribution", ("hazard_exposure", "heat_shade", "service_access"),
       ("heat", "shelters", "services"), "context"),

    # Land use and buildings (11)
    _m("land-cover",
       ("receiving_suitability", "clean_power", "flood_storage", "habitat_carbon", "park_access"),
       ("housing", "parks", "buildings", "clean_power", "wetlands", "habitat"), "primary"),
    _m("land-parcels", ("receiving_suitability", "relocation_capacity"), ("housing", "buildings"), "primary"),
    _m("cadastral-building-footprints", ("relocation_capacity", "hazard_exposure"),
       ("buildings", "housing"), "fallback", ("housing-footprints",)),
    _m("zoning", ("receiving_suitability", "relocation_capacity"), ("housing", "buildings", "clean_power"), "constraint"),
    _m("building-permits", ("relocation_capacity",), ("housing", "buildings"), "context"),
    _m("impervious-surface", ("receiving_suitability", "flood_storage", "heat_shade"),
       ("housing", "wetlands", "heat"), "primary"),
    _m("industrial-areas", ("receiving_suitability", "job_access", "clean_power"),
       ("housing", "clean_power"), "constraint"),
    _m("commercial-areas", ("job_access", "receiving_suitability"), ("housing", "active_travel"), "context"),
    _m("heritage-sites", ("receiving_suitability",), ("housing", "buildings", "clean_power"), "constraint"),
    _m("protected-areas", ("receiving_suitability", "habitat_carbon", "park_access"),
       ("housing", "parks", "buildings", "clean_power", "habitat"), "constraint"),
    _m("brownfields", ("receiving_suitability", "clean_power"), ("housing", "clean_power"), "primary"),

    # Parks and ecology (11)
    _m("park-boundaries", ("park_access", "receiving_suitability"), ("parks", "housing"), "primary"),
    _m("street-trees", ("heat_shade",), ("heat", "active_travel"), "fallback", ("tree-height", "tree-canopy")),
    _m("tree-canopy", ("heat_shade", "habitat_carbon"), ("heat", "habitat"), "fallback", ("tree-height",)),
    _m("tree-height", ("heat_shade", "habitat_carbon"), ("heat", "habitat"), "primary"),
    _m("greenness", ("habitat_carbon", "heat_shade", "receiving_suitability"), ("habitat", "heat"), "primary"),
    _m("biomass", ("habitat_carbon",), ("habitat",), "primary"),
    _m("soil-carbon", ("habitat_carbon",), ("habitat",), "primary"),
    _m("habitat-areas", ("habitat_carbon", "receiving_suitability"), ("habitat", "housing"), "constraint"),
    _m("green-corridors", ("habitat_carbon", "park_access"), ("habitat", "parks"), "primary"),
    _m("playgrounds", ("park_access",), ("parks",), "fallback", ("park-boundaries",)),
    _m("sports-facilities", ("park_access",), ("parks",), "context"),

    # Hazards and climate (10)
    _m("river-flood-depth", ("hazard_exposure", "flood_storage", "infrastructure_risk"),
       ("housing", "roads", "transmission", "parks", "buildings", "wetlands", "shelters", "services"), "primary"),
    _m("coastal-flood-depth", ("hazard_exposure", "flood_storage"), ("housing", "buildings", "wetlands"), "primary"),
    _m("heat-projections", ("heat_shade", "clean_power"), ("heat", "clean_power"), "primary"),
    _m("wildfire-zones", ("hazard_exposure",), ("housing", "buildings", "habitat"), "primary"),
    _m("seismic-shaking", ("hazard_exposure",), ("buildings", "housing"), "primary"),
    _m("liquefaction", ("hazard_exposure",), ("housing", "buildings"), "primary"),
    _m("landslides", ("hazard_exposure",), ("housing", "buildings"), "primary"),
    _m("rainfall", ("flood_storage", "hazard_exposure"), ("wetlands",), "context"),
    _m("wind-climate", ("clean_power", "context"), ("clean_power",), "fallback", ("wind-potential",)),
    _m("air-quality", ("heat_shade", "habitat_carbon", "context"), ("heat", "active_travel"), "context"),

    # Public services (10)
    _m("hospitals", ("service_access", "infrastructure_risk"), ("services", "shelters"), "primary"),
    _m("clinics", ("service_access", "infrastructure_risk"), ("services",), "primary"),
    _m("schools", ("service_access", "infrastructure_risk"), ("services", "shelters"), "primary"),
    _m("emergency-shelters", ("service_access", "hazard_exposure"), ("shelters",), "primary"),
    _m("fire-stations", ("service_access", "infrastructure_risk"), ("services", "shelters"), "primary"),
    _m("police-stations", ("service_access", "infrastructure_risk"), ("services",), "primary"),
    _m("cooling-centers", ("service_access", "heat_shade"), ("services", "heat", "shelters"), "primary"),
    _m("libraries", ("service_access",), ("services",), "context"),
    _m("emergency-routes", ("connectivity", "service_access"), ("roads", "shelters"), "primary"),
    _m("service-catchments", ("service_access",), ("services",), "context"),

    # Economy and utilities (10)
    _m("employment-centers", ("job_access",), ("housing", "transit"), "primary"),
    _m("freight-terminals", ("job_access", "receiving_suitability"), ("housing", "roads"), "constraint"),
    _m("ports", ("job_access", "receiving_suitability", "infrastructure_risk"),
       ("housing", "roads", "services"), "constraint"),
    _m("airports", ("job_access", "receiving_suitability", "infrastructure_risk"),
       ("housing", "clean_power"), "constraint"),
    _m("waste-facilities", ("infrastructure_risk", "receiving_suitability"), ("services", "housing"), "constraint"),
    _m("waste-collection-routes", ("connectivity", "context"), ("roads",), "context"),
    _m("telecommunications", ("infrastructure_risk",), ("services", "transmission"), "context"),
    _m("broadband-coverage", ("context",), (), "context"),
    _m("district-heating", ("clean_power", "infrastructure_risk"), ("clean_power", "heat"), "context"),
    _m("fuel-networks", ("infrastructure_risk",), ("transmission", "services"), "constraint"),

    # Stored-only inputs (3)
    _m("built-surface", ("relocation_capacity", "receiving_suitability"), ("housing", "buildings"), "primary"),
    _m("transit-routes", ("transit_access",), ("transit",), "primary"),
    _m("service-locations", ("service_access", "connectivity"), ("services", "active_travel"), "primary"),
])

assert set(DATASET_MAP) == set(DATASETS), (
    f"DATASET_MAP mismatch: missing={set(DATASETS) - set(DATASET_MAP)}, extra={set(DATASET_MAP) - set(DATASETS)}"
)
assert all(obj in OBJECTIVES for m in DATASET_MAP.values() for obj in m.objectives)
assert all(step in PLANNER_STEPS for m in DATASET_MAP.values() for step in m.steps)
assert all(fb in DATASETS for m in DATASET_MAP.values() for fb in m.fallback_for)

# Keep DISCOVERY_CATEGORIES referenced as the canonical discovery grouping.
DATASET_CATEGORIES: dict[str, tuple[str, ...]] = {
    category: tuple(dataset.id for dataset in datasets)
    for category, datasets in DISCOVERY_CATEGORIES.items()
}


def _pinned_source(source: DataSource, project_id: str, revision: int | None) -> tuple[DataSource, int | None]:
    if revision is not None and isinstance(source, PostGISSource):
        from ..save_city.snapshot import RevisionSource

        if isinstance(source, RevisionSource):
            return source, source.revision
        return RevisionSource(source.engine, project_id, revision), revision
    return source, revision


def _collect_present_datasets(
    inventory: Inventory,
    layers: list[Any],
    assets: list[Any],
) -> dict[str, set[str]]:
    present: dict[str, set[str]] = {}

    def mark(dataset_id: str | None, receipt_ids: list[str] | tuple[str, ...] | set[str]) -> None:
        if dataset_id and dataset_id in DATASET_MAP:
            present.setdefault(dataset_id, set()).update(r for r in receipt_ids if r)

    for layer in layers:
        if layer.available:
            mark(dataset_id_for_storage("layer", layer.key), layer.receipt_ids)

    for asset in assets:
        if asset.kind == "thumbnail":
            continue
        mark(dataset_id_for_storage("asset", asset.key), asset.receipt_ids)
        if isinstance(asset.meta, GridMeta):
            for band in asset.meta.bands:
                mark(dataset_id_for_storage("band", band.layer), asset.receipt_ids)

    for topic in inventory.topics:
        for item in topic.items:
            item_receipts = {cid for src in item.sources for cid in src.call_ids if cid}
            for layer_key in item.layer_keys:
                mark(dataset_id_for_storage("layer", layer_key), item_receipts)
            if len(item.dataset_ids) == 1 and item.status == "available":
                mark(item.dataset_ids[0], item_receipts)

    return present


def _summarize_group(
    group_datasets: list[str],
    present: dict[str, set[str]],
) -> dict[str, Any]:
    present_ids = sorted(d for d in group_datasets if d in present)
    missing_ids = sorted(d for d in group_datasets if d not in present)
    fallbacks_active: dict[str, list[str]] = {}
    for missing_id in missing_ids:
        active = sorted(
            fb_id for fb_id in present
            if missing_id in DATASET_MAP[fb_id].fallback_for
        )
        if active:
            fallbacks_active[missing_id] = active
    total = len(group_datasets)
    raw_coverage = round(len(present_ids) / total, 4) if total else 1.0
    coverage = round((len(present_ids) + len(fallbacks_active)) / total, 4) if total else 1.0
    receipt_ids = sorted({rid for d in present_ids for rid in present[d]})
    return {
        "present": present_ids,
        "missing": missing_ids,
        "fallbacks_active": fallbacks_active,
        "coverage": coverage,
        "raw_coverage": raw_coverage,
        "receipt_ids": receipt_ids,
    }


def dataset_readiness(source: DataSource, project_id: str, revision: int | None = None) -> dict[str, Any]:
    """Inspect a project's inventory/layers/assets and summarize readiness per objective and step."""
    pinned, pinned_rev = _pinned_source(source, project_id, revision)
    layers = pinned.list_layers(project_id)
    assets = pinned.list_assets(project_id) or [] if layers is not None else []
    inventory = build_inventory(pinned, project_id, layers=layers, assets=assets) if layers is not None else None

    if inventory is None:
        present: dict[str, set[str]] = {}
        resolved_revision = pinned_rev
        available = False
    else:
        present = _collect_present_datasets(inventory, layers or [], assets)
        resolved_revision = inventory.revision if inventory.revision is not None else pinned_rev
        available = True

    objectives = {
        obj: _summarize_group([d for d, m in DATASET_MAP.items() if obj in m.objectives], present)
        for obj in OBJECTIVES
    }
    steps = {
        step: _summarize_group([d for d, m in DATASET_MAP.items() if step in m.steps], present)
        for step in PLANNER_STEPS
    }
    all_missing = sorted(d for d in DATASET_MAP if d not in present)
    global_fallbacks = {
        missing_id: active
        for missing_id in all_missing
        if (active := sorted(fb for fb in present if missing_id in DATASET_MAP[fb].fallback_for))
    }
    all_receipts = sorted({rid for rids in present.values() for rid in rids})

    return {
        "project_id": project_id,
        "revision": resolved_revision,
        "available": available,
        "objectives": objectives,
        "steps": steps,
        "present_datasets": sorted(present),
        "missing_datasets": all_missing,
        "fallbacks_active": global_fallbacks,
        "coverage": round(len(present) / len(DATASET_MAP), 4),
        "receipt_ids": all_receipts,
    }
