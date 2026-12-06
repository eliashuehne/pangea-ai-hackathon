"""Read-only inspection of the stored inputs to Save the city."""

from __future__ import annotations

import json
import math
import struct
from collections import Counter
from dataclasses import dataclass
from typing import Any, Literal
from zlib import error as ZlibError

from pydantic import BaseModel, Field
from sqlalchemy import case, func, select
from sqlalchemy.dialects.postgresql import aggregate_order_by
from sqlalchemy.exc import SQLAlchemyError

from ..city.build import DRIVABLE, WALKABLE
from ..city_datasets import dataset_id_for_storage
from ..db import features, projects, revision_layers, revisions
from ..grid import COMPARED, read_array
from ..inventory import Inventory, build as build_inventory
from ..plan.build import GREEN
from ..sources import AssetInfo, DataSource, GridMeta, LayerInfo, PostGISSource, SourceUnavailable

Status = Literal["ready", "limited", "missing", "unimplemented"]


class BandStats(BaseModel):
    status: Literal["measured", "unknown", "unavailable"]
    valid_cells: int | None = None
    no_data_cells: int | None = None
    zero_cells: int | None = None


class AssetInspection(AssetInfo):
    band_stats: dict[str, BandStats] = Field(default_factory=dict)


class LayerInspection(LayerInfo):
    feature_count: int | None = None
    usable_features: int | None = None
    geometry_types: list[str] = Field(default_factory=list)
    extent: list[float] | None = None
    field_counts: dict[str, int] = Field(default_factory=dict)
    walking_features: int | None = None
    driving_features: int | None = None


class StepReadiness(BaseModel):
    key: str
    label: str
    status: Status
    reason: str
    receipt_ids: list[str]
    missing_inputs: list[str]
    dependencies: list[str]
    outputs: list[str]
    dataset_ids: list[str] = Field(default_factory=list)


class CityReadiness(BaseModel):
    project_id: str
    revision: int | None
    boundary_ref: str | None
    frame: dict[str, Any] | None = None
    inventory: Inventory
    steps: list[StepReadiness]
    layers: dict[str, LayerInspection]
    assets: dict[str, AssetInspection]


LINE = ("LineString", "MultiLineString")
AREA = ("Polygon", "MultiPolygon")
POINT = ("Point", "MultiPoint")
VECTOR_CHECKS = {
    "osm.roads": (LINE, ("class", "highway", "bridge", "foot", "access", "layer", "oneway")),
    "osm.power_lines": (LINE, ("name", "operator", "voltage", "voltage_kv_max", "max_voltage_kv",
                             "capacity", "load", "from_substation", "to_substation")),
    "osm.substations": (POINT + AREA, ("name", "voltage", "operator", "capacity", "load")),
    "osm.parks": (AREA, ("name", "access", "leisure")),
    "osm.buildings": (AREA, ("height", "height_m", "building:levels")),
    "osm.waterways": (LINE + AREA, ("name", "waterway")),
    "osm.railways": (LINE, ("name", "railway")),
    "osm.transit_stops": (POINT + AREA, ("name", "public_transport")),
    "osm.transit_routes": (LINE, ("name", "route")),
    "osm.protected_areas": (AREA, ("name", "protect_class")),
    "osm.amenities": (POINT + AREA, ("name", "amenity", "capacity")),
    "osm.shelters": (POINT + AREA, ("name", "capacity", "capacity:persons")),
}

# Bound the memory of local raster inspection. Metadata for larger datasets is still
# shown, with unknown coverage. In particular, avoid reading full wildfire tiles.
MAX_RASTER_SAMPLES = 8_000_000
HOUSING_COVER = ("land_cover:built-up", *(f"land_cover:{kind}" for kind in GREEN))
PARK_COVER = ("land_cover:water", "land_cover:wetland")
MEASURED_BANDS = {"population", "built_surface", "flood_river", *COMPARED, *HOUSING_COVER, *PARK_COVER}
EXPECTED_UNITS = {
    "population": "people per cell",
    "built_surface": "m2 per cell",
    "flood_river": "m",
    **dict.fromkeys((*COMPARED, *HOUSING_COVER, *PARK_COVER), "share"),
}


def _project_snapshot(source: DataSource, project_id: str, revision: int | None):
    """Resolve the project and pin before reading any revision contents."""
    if isinstance(source, PostGISSource):
        from .snapshot import RevisionSource

        if isinstance(source, RevisionSource):
            if source.project_id != project_id or revision not in (None, source.revision):
                return None
            revision = source.revision
        try:
            with source.engine.connect() as connection:
                row = connection.execute(select(
                    projects.c.boundary_ref, projects.c.current_revision,
                    (~func.ST_IsEmpty(projects.c.boundary)).label("has_boundary"),
                ).where(projects.c.id == project_id)).first()
                if row is None:
                    return None
                selected = row.current_revision if revision is None else revision
                if selected is None:
                    return source, None, row.boundary_ref, bool(row.has_boundary)
                if not connection.scalar(select(revisions.c.revision).where(
                    revisions.c.project_id == project_id, revisions.c.revision == selected,
                )):
                    return None
        except SQLAlchemyError:
            raise SourceUnavailable("database unavailable") from None
        if not isinstance(source, RevisionSource):
            source = RevisionSource(source.engine, project_id, selected)
        boundary = source.get_layer(project_id, "boundary") or {}
        for feature in boundary.get("features", []):
            geometry = feature.get("geometry") or {}
            if geometry.get("type") in {"Polygon", "MultiPolygon"}:
                ref = (feature.get("properties") or {}).get("boundary_ref")
                return source, selected, ref or row.boundary_ref, True
        return source, selected, row.boundary_ref, False

    project = next((project for project in source.list_projects() if project.id == project_id), None)
    if project is None or (revision is not None and revision != project.revision):
        return None
    return source, project.revision, project.boundary_ref, False


def _present(value: Any) -> bool:
    return value is not None and (not isinstance(value, str) or bool(value.strip()))


def _fixture_vectors(source: DataSource, project_id: str, layers: dict[str, LayerInspection]) -> None:
    for key in layers.keys() & VECTOR_CHECKS.keys():
        summary = layers[key]
        if not summary.available:
            continue
        document = source.get_layer(project_id, key)
        if not document or document.get("type") != "FeatureCollection":
            continue
        allowed, fields = VECTOR_CHECKS[key]
        rows = document.get("features") or []
        summary.feature_count = len(rows)
        geometry_types: set[str] = set()
        usable = walkable = drivable = 0
        field_counts: Counter[str] = Counter()
        extent = [math.inf, math.inf, -math.inf, -math.inf]
        for feature in rows:
            geometry = feature.get("geometry") or {}
            kind = geometry.get("type")
            if kind:
                geometry_types.add(kind)
            if kind not in allowed:
                continue
            coords = _fixture_positions(geometry.get("coordinates"), kind)
            if not coords:
                continue
            usable += 1
            for x, y in coords:
                extent = [min(extent[0], x), min(extent[1], y), max(extent[2], x), max(extent[3], y)]
            props = feature.get("properties") or {}
            road_class = props.get("class") or props.get("highway")
            if isinstance(road_class, str):
                walkable += road_class in WALKABLE
                drivable += road_class in DRIVABLE
            field_counts.update(field for field in fields if _present(props.get(field)))
        summary.geometry_types = sorted(geometry_types)
        summary.usable_features = usable
        summary.extent = extent if usable else None
        summary.field_counts = {field: field_counts[field] for field in fields}
        if key == "osm.roads":
            summary.walking_features, summary.driving_features = walkable, drivable


def _fixture_positions(coordinates: Any, kind: str) -> list[tuple[float, float]]:
    if not isinstance(coordinates, list):
        return []
    if kind == "Point":
        if len(coordinates) < 2:
            return []
        x, y = coordinates[:2]
        if all(isinstance(v, (int, float)) and math.isfinite(v) for v in (x, y)):
            return [(x, y)]
        return []
    if kind == "LineString":
        if len(coordinates) < 2:
            return []
        points = [_fixture_positions(p, "Point") for p in coordinates]
        return [p[0] for p in points] if all(points) else []
    child = {"MultiPoint": "Point", "MultiLineString": "LineString",
             "Polygon": "LineString", "MultiPolygon": "Polygon"}[kind]
    return [p for segment in coordinates for p in _fixture_positions(segment, child)]


def _postgis_vectors(source: PostGISSource, project_id: str, revision: int,
                     layers: dict[str, LayerInspection]) -> None:
    """Aggregate in SQL, keeping large feature collections out of the API process."""
    rows = features.c
    geom_type = func.replace(func.ST_GeometryType(rows.geom), "ST_", "")
    checks = {key: VECTOR_CHECKS[key] for key in layers.keys() & VECTOR_CHECKS.keys()}
    usable = ~func.ST_IsEmpty(rows.geom) & case(
        {key: geom_type.in_(kinds) for key, (kinds, _) in checks.items()}, value=rows.layer, else_=False,
    )
    fields = sorted({field for _, names in checks.values() for field in names})
    def prop(key):
        return func.nullif(func.btrim(rows.properties[key].astext), "")

    road_class = func.coalesce(prop("class"), prop("highway"))
    extent = func.ST_Extent(rows.geom).filter(usable)
    query = select(
        rows.layer,
        func.count().filter(usable).label("usable"),
        func.array_agg(aggregate_order_by(geom_type.distinct(), geom_type)).label("kinds"),
        func.ST_XMin(extent).label("west"), func.ST_YMin(extent).label("south"),
        func.ST_XMax(extent).label("east"), func.ST_YMax(extent).label("north"),
        func.count().filter(usable & road_class.in_(WALKABLE)).label("walking"),
        func.count().filter(usable & road_class.in_(DRIVABLE)).label("driving"),
        *(func.count().filter(usable & prop(field).is_not(None)).label(f"field_{field}") for field in fields),
    ).where(rows.project_id == project_id, rows.revision == revision, rows.layer.in_(checks)).group_by(rows.layer)
    try:
        with source.engine.connect() as connection:
            counts = connection.execute(select(revision_layers.c.key, revision_layers.c.feature_count).where(
                revision_layers.c.project_id == project_id, revision_layers.c.revision == revision,
            ))
            for key, count in counts:
                if key in layers:
                    layers[key].feature_count = count
            stats = {row["layer"]: row for row in connection.execute(query).mappings()} if checks else {}
    except SQLAlchemyError:
        raise SourceUnavailable("database unavailable") from None
    for key, (_, names) in checks.items():
        summary = layers[key]
        row = stats.get(key, {})
        summary.usable_features = row.get("usable", 0)
        summary.geometry_types = row.get("kinds", [])
        summary.extent = [row[k] for k in ("west", "south", "east", "north")] if summary.usable_features else None
        summary.field_counts = {field: row.get(f"field_{field}", 0) for field in names}
        if key == "osm.roads":
            summary.walking_features = row.get("walking", 0)
            summary.driving_features = row.get("driving", 0)


def _grid_stats(source: DataSource, project_id: str, asset: AssetInspection) -> dict[str, BandStats]:
    meta = asset.meta
    if not isinstance(meta, GridMeta):
        return {}
    targets = {band.layer for band in meta.bands} & MEASURED_BANDS
    if not targets:
        return {}
    if meta.width * meta.height * len(meta.bands) > MAX_RASTER_SAMPLES:
        return dict.fromkeys(targets, BandStats(status="unknown"))
    stored = source.asset_path(project_id, asset.key)
    if stored is None:
        return dict.fromkeys(targets, BandStats(status="unavailable"))

    import numpy as np

    try:
        names, array, _ = read_array(stored[1])
    except (OSError, AssertionError, KeyError, ValueError, IndexError, struct.error, ZlibError):
        return dict.fromkeys(targets, BandStats(status="unavailable"))
    if array.shape != (meta.height, meta.width, len(meta.bands)):
        return dict.fromkeys(targets, BandStats(status="unavailable"))
    if all(name is None for name in names):
        names = [band.layer for band in meta.bands]  # approved import metadata for unnamed TIFFs
    try:
        nodata = float(meta.nodata)
    except (TypeError, ValueError):
        nodata = math.nan

    result = {}
    for name in sorted(targets):
        if name not in names:
            result[name] = BandStats(status="unavailable")
            continue
        values = array[:, :, names.index(name)]
        valid = np.isfinite(values) & (values != nodata)
        valid_count = int(np.count_nonzero(valid))
        result[name] = BandStats(status="measured", valid_cells=valid_count, no_data_cells=values.size - valid_count,
                                 zero_cells=int(np.count_nonzero(valid & (values == 0))))
    return result


@dataclass(frozen=True)
class Requirement:
    key: str
    label: str
    kind: Literal["band", "vector", "walking", "driving", "boundary", "aligned"]
    asset_key: str | None = None
    fallback: str | None = None

    @property
    def dataset_id(self) -> str | None:
        if self.kind == "band":
            return dataset_id_for_storage("band", self.key)
        if self.kind in ("vector", "walking", "driving"):
            return dataset_id_for_storage("layer", self.key)
        return None


@dataclass(frozen=True)
class Step:
    key: str
    label: str
    inputs: tuple[Requirement, ...]
    outputs: tuple[str, ...] = ()
    limit: str | None = None
    dependencies: tuple[str, ...] = ()


def _band(key: str, label: str, asset: str | None = None, fallback: str | None = None) -> Requirement:
    return Requirement(key, label, "band", asset, fallback)


def _vector(key: str, label: str) -> Requirement:
    return Requirement(f"osm.{key}", label, "vector")


POPULATION = _band("population", "Population per cell")
BUILT_SURFACE = _band("built_surface", "Built area per cell")
LAND_COVER = _band("land_cover:built-up", "Built-up land cover share")
FLOOD = _band("flood_river", "River flood depth")
WALKING = Requirement("osm.roads", "Road and path geometry with walking classifications", "walking")
ROADS = _vector("roads", "Road line geometry")
PARKS = _vector("parks", "Park polygon geometry")
WATERWAYS = _vector("waterways", "Waterway geometry")
SERVICES = _vector("amenities", "Service locations")
PROTECTED = _vector("protected_areas", "Protected areas")
BOUNDARY = Requirement("boundary", "Stored city boundary geometry", "boundary")
POPULATION_H = _band("population", POPULATION.label, "grid.hazards")
FLOOD_H = _band("flood_river:in_zone", "River flood model", "grid.hazards", "flood_river")
FLOOD_F = _band("flood_river:in_zone", "Detailed river flood model", "grid.flood", "flood_river")
DRIVING = Requirement("osm.roads", "Roads with drivable geometry", "driving")
HAZARDS = {
    "flood_river:in_zone": "River flood zone share",
    "flood_coast": "Coastal flood zone share",
    "liquefaction:in_zone": "Liquefaction zone share",
    "landslide:in_zone": "Landslide zone share",
    "wildfire:in_zone": "Wildfire zone share",
}
LAND_SHARE = {
    name: f"{name.split(':', 1)[1].capitalize()} land cover share" for name in (*HOUSING_COVER, *PARK_COVER)
}

STEPS = (
    Step("housing", "Optimize housing",
         (BOUNDARY, POPULATION_H, _band("built_surface", BUILT_SURFACE.label, "grid.hazards"),
          *(_band(name, HAZARDS[name], "grid.hazards") for name in COMPARED),
          *(_band(name, LAND_SHARE[name], "grid.cover") for name in HOUSING_COVER),
          Requirement("grid.hazards", "Matching housing data and land cover grids", "aligned", "grid.cover")),
         ("receiving_areas", "housing_moves", "freed_land")),
    Step("roads", "Optimize roads and bridges", (DRIVING, POPULATION_H, FLOOD_H), ("crossing_comparison",),
         "Connection results use modeled closures. Bridge engineering and structural safety require a design study.",
         ("housing",)),
    Step("transmission", "Optimize transmission lines", (_vector("power_lines", "Power line geometry"), FLOOD_F),
         ("line_exposure",), "Flood exposure can be measured for mapped lines. A reroute requires confirmed endpoints "
         "and viable corridors. Reliability needs electrical capacity and load records."),
    Step("parks", "Optimize parks",
         (BOUNDARY, PARKS, WALKING, POPULATION_H, *(_band(name, LAND_SHARE[name], "grid.cover") for name in PARK_COVER)),
         ("park_candidates",),
         "Candidates on freed land are compared on mapped walking routes. Cell-to-road access links are modeled.",
         ("housing", "roads")),
    Step("buildings", "Adapt buildings and land use",
         (_vector("buildings", "Building footprints"), _band("building_height_100m", "Building heights"), FLOOD,
          LAND_COVER, PROTECTED)),
    Step("active_travel", "Improve walking and cycling", (WALKING, _band("slope", "Slope"), POPULATION, SERVICES)),
    Step("transit", "Optimize public transport",
         (ROADS, _vector("railways", "Railways"), _vector("transit_stops", "Transit stops"),
          _vector("transit_routes", "Transit routes"), POPULATION), dependencies=("housing",)),
    Step("clean_power", "Site clean power and storage",
         (_band("solar_pvout", "Solar yield"), _band("wind_power_100m", "Wind power"),
          LAND_COVER, _band("cooling_degree_days", "Cooling degree days"))),
    Step("heat", "Reduce extreme heat",
         (_band("hot_days", "Heat grid"), _band("tree_height", "Tree height"), POPULATION), ("heat_sites",),
         "Planting sites are ranked by residents, hot days and missing canopy. Street space, soil and water are "
         "not checked."),
    Step("wetlands", "Optimize flood storage and wetlands",
         (FLOOD, _band("elevation", "Terrain elevation"), WATERWAYS, LAND_COVER), dependencies=("housing",)),
    Step("shelters", "Improve shelters and evacuation",
         (_vector("shelters", "Shelter locations"), POPULATION_H, FLOOD_H), ("shelter_sites",),
         "Reach is a straight-line distance. Walking routes and shelter capacity are not checked."),
    Step("services", "Protect critical services", (SERVICES, FLOOD), ("service_exposure",),
         "Services are checked against the river flood zone. Access roads and floor levels are not checked."),
    Step("habitat", "Restore habitat and carbon",
         (PROTECTED, LAND_COVER, _band("greenness", "Greenness"), _band("biomass", "Biomass")), dependencies=("housing",)),
    Step("stress_test", "Stress-test the whole plan", (FLOOD_H, POPULATION_H), ("flood_replay",),
         "Replay shows supported worst cases and distinguishes measured exposure from unknown coverage.",
         ("housing", "roads", "transmission", "parks")),
)


def _step_report(step: Step, *, boundary_ref: str | None, has_boundary: bool, layers: dict[str, LayerInspection],
                 assets: dict[str, AssetInspection]) -> StepReadiness:
    missing: list[str] = []
    notes: list[str] = []
    coverage_unknown = False
    has_nodata = False
    receipts: set[str] = set()
    for need in step.inputs:
        if need.kind == "boundary":
            if boundary_ref:
                receipts.add(boundary_ref)
            if not has_boundary:
                missing.append(need.label)
            continue
        if need.kind == "aligned":
            left, right = assets.get(need.key), assets.get(need.asset_key)
            if left and right and isinstance(left.meta, GridMeta) and isinstance(right.meta, GridMeta):
                a, b = left.meta, right.meta
                if (a.width, a.height, a.extent, a.crs) != (b.width, b.height, b.extent, b.crs):
                    missing.append(need.label)
            continue
        if need.kind in ("vector", "walking", "driving"):
            layer = layers.get(need.key)
            count = None
            if layer and layer.available:
                receipts.update(layer.receipt_ids)
                count = {
                    "walking": layer.walking_features, "driving": layer.driving_features,
                    "vector": layer.usable_features,
                }[need.kind]
            if not count:
                missing.append(need.label)
            continue

        candidates = []
        for asset in assets.values():
            meta = asset.meta
            if (need.asset_key and asset.key != need.asset_key) or not isinstance(meta, GridMeta):
                continue
            bands = {band.layer: band for band in meta.bands}
            band = bands.get(need.key) or bands.get(need.fallback)
            if band is None:
                continue
            receipts.update(asset.receipt_ids)
            expected = EXPECTED_UNITS.get(band.layer)
            if expected is not None and band.unit != expected:
                continue
            stats = asset.band_stats.get(band.layer)
            if stats is None or stats.status == "unknown" or (stats.valid_cells or 0) > 0:
                candidates.append((meta.cell_m, stats))
        if not candidates:
            missing.append(need.label)
            continue
        cell_m, stats = min(candidates, key=lambda item: (item[1] is None or item[1].status != "measured",
                                                          item[0] or math.inf))
        if not step.outputs:
            continue
        coverage_unknown |= cell_m is None or stats is None or stats.status == "unknown"
        has_nodata |= bool(stats and stats.no_data_cells)
        if need.key.startswith("flood_river") and cell_m is not None:
            if stats and stats.valid_cells and stats.valid_cells == stats.zero_cells:
                notes.append(f"The {cell_m:g} m river flood grid records zero in every modeled cell.")
            else:
                notes.append(f"River flood results use the {cell_m:g} m grid.")
    if has_nodata:
        notes.append("The stored grids include cells with no modeled data.")
    if coverage_unknown:
        notes.append("Some grid coverage or resolution is unverified.")

    if not step.outputs:
        status, reason = "unimplemented", "The planning evaluator for this step is pending."
        if missing:
            reason += f" Missing input evidence: {', '.join(missing)}."
    elif missing:
        status, reason = "missing", f"Missing usable input evidence: {', '.join(missing)}."
    else:
        status = "limited" if step.limit or coverage_unknown or has_nodata else "ready"
        reason = " ".join(filter(None, (step.limit, *notes))) or "Required baseline inputs are available."
    return StepReadiness(key=step.key, label=step.label, status=status, reason=reason, receipt_ids=sorted(receipts),
                         missing_inputs=missing, dependencies=list(step.dependencies),
                         dataset_ids=list(dict.fromkeys(need.dataset_id for need in step.inputs if need.dataset_id)),
                         outputs=list(step.outputs) if status in ("ready", "limited") else [])


def inspect_city(source: DataSource, project_id: str, *, revision: int | None = None) -> dict[str, Any] | None:
    """Return the inventory and readiness of a project on one stored revision."""
    snapshot = _project_snapshot(source, project_id, revision)
    if snapshot is None:
        return None
    pinned, revision, boundary_ref, has_boundary = snapshot
    layer_infos = pinned.list_layers(project_id)
    if layer_infos is None:
        return None
    asset_infos = pinned.list_assets(project_id) or []
    inventory = build_inventory(pinned, project_id, layers=layer_infos, assets=asset_infos)
    if inventory is None:
        return None
    inventory.revision = revision

    layers = {layer.key: LayerInspection(**layer.model_dump()) for layer in layer_infos}
    if isinstance(pinned, PostGISSource) and revision is not None:
        _postgis_vectors(pinned, project_id, revision, layers)
    else:
        _fixture_vectors(pinned, project_id, layers)
    assets = {asset.key: AssetInspection(**asset.model_dump()) for asset in asset_infos if asset.kind != "thumbnail"}
    for asset in assets.values():
        asset.band_stats = _grid_stats(pinned, project_id, asset)

    meta = pinned.get_city(project_id, "meta")
    city = json.loads(meta) if meta else {}
    boundary_ref = city.get("boundary_ref") or boundary_ref
    report = CityReadiness(project_id=project_id, revision=revision, boundary_ref=boundary_ref, frame=city.get("frame"),
                           inventory=inventory, layers=layers, assets=assets, steps=[
                               _step_report(step, boundary_ref=boundary_ref, has_boundary=has_boundary,
                                            layers=layers, assets=assets)
                               for step in STEPS
                           ])
    return report.model_dump(mode="json")
