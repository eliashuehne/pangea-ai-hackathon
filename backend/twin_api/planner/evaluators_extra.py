"""Deterministic Save the city / planner evaluators for the 6 extra steps."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

import numpy as np

from ..analyze.common import PointIndex, PolygonIndex, Raster, polygons_of
from ..analyze.inputs import Input
from ..network import metres
from ..plan.build import GREEN
from ..safe_network import dijkstra
from ..sources import GridMeta
from ..systems.common import polygon_area_m2
from ..systems.transit import LineIndex
from ..workflow.tiling import boundary_mask

if TYPE_CHECKING:
    from ..save_city.evaluate import Inputs


def _ev():
    from ..save_city import evaluate
    return evaluate

MAX_CANDIDATES = 20
STOREY_HEIGHT_M = 3.0
STEEP_SLOPE_DEG = 8.0
WALK_ACCESS_M = 400.0
TRANSIT_REACH_M = 500.0
PV_KWP_PER_M2_LAND = 0.0865
DAYS_PER_YEAR = 365.25
MIN_OPEN_SHARE = 0.3
MAX_GREEN_SHARE = 0.5
DEFAULT_RETENTION_DEPTH_M = 0.5
WATERWAY_SEARCH_M = 2000.0
HABITAT_PROTECTED_SEARCH_M = 500.0
DEFAULT_BIOMASS_GAIN_T_HA = 25.0


def _find_grid(inputs: Inputs, band: str, prefer: tuple[str, ...] = ()) -> Raster:
    """Locate the finest grid with ``band``, falling back to named assets on minimal fixtures."""
    ev = _ev()
    if hasattr(inputs.source, "list_assets"):
        try:
            return ev._grid_with(inputs, band, prefer=prefer)
        except ev.MissingInputs:
            pass
    for key in (*prefer, "grid.hazards", "grid.cover", "grid.climate", "grid.flood", "grid.terrain"):
        found = inputs.source.asset_path(inputs.project, key)
        if found is None:
            continue
        info, path = found
        cell_m = info.meta.cell_m if isinstance(info.meta, GridMeta) else None
        probe = Raster(key, Input(path, info.receipt_ids, cell_m=cell_m), {band})
        if probe.has(band):
            inputs.receipts.update(info.receipt_ids)
            return probe
    raise ev.MissingInputs(f"The baseline has no grid with {band}.")


def _optional_grid(inputs: Inputs, band: str, prefer: tuple[str, ...] = ()) -> Raster | None:
    ev = _ev()
    try:
        return _find_grid(inputs, band, prefer=prefer)
    except ev.MissingInputs:
        return None


def _optional_features(inputs: Inputs, key: str) -> list[dict]:
    ev = _ev()
    try:
        return inputs.features(key)
    except ev.MissingInputs:
        return []


def _optional_boundary_mask(inputs: Inputs, grid: Raster) -> np.ndarray | None:
    ev = _ev()
    try:
        boundary = inputs.boundary()
    except ev.MissingInputs:
        return None
    return boundary_mask(boundary, grid.west, grid.north, grid.px, grid.px, grid.w, grid.h).ravel()


def _load_cover_grid(inputs: Inputs) -> Raster | None:
    """Load all available ``land_cover:*`` bands from the finest land-cover grid."""
    if hasattr(inputs.source, "list_assets"):
        candidates = []
        for info in inputs.source.list_assets(inputs.project) or []:
            meta = info.meta
            if info.kind == "grid" and isinstance(meta, GridMeta):
                bands = {b.layer for b in meta.bands if b.layer.startswith("land_cover:")}
                if bands:
                    candidates.append((info.key != "grid.cover", meta.cell_m or math.inf, info.key, bands))
        for *_, key, bands in sorted(candidates):
            grid = inputs.raster(key, bands)
            if any(grid.has(b) for b in bands):
                return grid
    want = {"land_cover:built-up", "land_cover:bare", "land_cover:water", "land_cover:wetland"} | {
        f"land_cover:{name}" for name in GREEN
    }
    for key in ("grid.cover", "grid.hazards"):
        found = inputs.source.asset_path(inputs.project, key)
        if found is None:
            continue
        info, path = found
        cell_m = info.meta.cell_m if isinstance(info.meta, GridMeta) else None
        probe = Raster(key, Input(path, info.receipt_ids, cell_m=cell_m), want)
        if any(probe.has(b) for b in want):
            inputs.receipts.update(info.receipt_ids)
            return probe
    return None


def _cover_value(cover: Raster | None, band: str, lon: float, lat: float) -> float | None:
    if cover is None or not cover.has(band):
        return None
    val = cover.at(band, lon, lat)
    return float(val) if math.isfinite(val) else None


def _green_share(cover: Raster | None, lon: float, lat: float) -> float | None:
    if cover is None:
        return None
    present = [f"land_cover:{name}" for name in GREEN if cover.has(f"land_cover:{name}")]
    if not present:
        return None
    vals = [cover.at(b, lon, lat) for b in present]
    finite = [float(v) for v in vals if math.isfinite(v)]
    return sum(finite) if finite else None


def _protected_index(inputs: Inputs, grid: Raster, radius_m: float = 100.0) -> PolygonIndex | None:
    ev = _ev()
    features = _optional_features(inputs, "osm.protected_areas")
    polys = [f["geometry"] for f in features if polygons_of(f.get("geometry") or {})]
    if not polys:
        return None
    return PolygonIndex(polys, ev._frame(grid), max(50.0, radius_m))


def _map_housing_moves(
    inputs: Inputs,
    prior: dict,
    grid: Raster,
) -> tuple[list[tuple[int | None, int | None, float]], set[int], set[int]]:
    housing = prior.get("housing", {})
    moves = housing.get("outputs", {}).get("moves", ())
    if not moves:
        return [], set(), set()
    inputs.prior_receipts.update(housing.get("receipt_ids", ()))
    hazards_grid = None if grid.key == "grid.hazards" else _optional_grid(inputs, "population", prefer=("grid.hazards",))
    same_layout = (
        grid.key == "grid.hazards"
        or (
            hazards_grid is not None
            and (hazards_grid.w, hazards_grid.h, hazards_grid.px, hazards_grid.north, hazards_grid.west)
            == (grid.w, grid.h, grid.px, grid.north, grid.west)
        )
    )
    mapped: list[tuple[int | None, int | None, float]] = []
    freed: set[int] = set()
    receiving: set[int] = set()
    for a, b, count in moves:
        if same_layout:
            ia = int(a) if 0 <= int(a) < grid.n else None
            ib = int(b) if 0 <= int(b) < grid.n else None
        elif hazards_grid is not None and 0 <= int(a) < hazards_grid.n and 0 <= int(b) < hazards_grid.n:
            ia = grid.cell_of(*hazards_grid.center(int(a)))
            ib = grid.cell_of(*hazards_grid.center(int(b)))
        else:
            ia = int(a) if 0 <= int(a) < grid.n else None
            ib = int(b) if 0 <= int(b) < grid.n else None
        mapped.append((ia, ib, float(count)))
        if ia is not None:
            freed.add(ia)
        if ib is not None:
            receiving.add(ib)
    return mapped, freed, receiving


def _adjusted_population(inputs: Inputs, prior: dict, grid: Raster) -> tuple[np.ndarray, np.ndarray, set[int], set[int]]:
    ev = _ev()
    baseline = np.nan_to_num(ev._band(grid, "population")).astype(float, copy=True)
    after = baseline.copy()
    mapped, freed, receiving = _map_housing_moves(inputs, prior, grid)
    for ia, ib, count in mapped:
        if ia is not None:
            after[ia] = max(0.0, after[ia] - count)
        if ib is not None:
            after[ib] += count
    return baseline, after, freed, receiving


def _anchor_node(grid: Raster, cells: dict[int, set], adjacency: dict, lon: float, lat: float) -> tuple[float, Any]:
    cell = grid.cell_of(lon, lat)
    if cell is None:
        return math.inf, None
    y, x = divmod(cell, grid.w)
    return min(
        (
            (metres(lon, lat, *node), node)
            for r in range(max(0, y - 1), min(grid.h, y + 2))
            for c in range(max(0, x - 1), min(grid.w, x + 2))
            for node in cells.get(r * grid.w + c, ())
            if node in adjacency
        ),
        default=(math.inf, None),
    )


def _positive_float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) and num > 0 else None


def evaluate_buildings(inputs: Inputs, prior: dict) -> dict[str, Any]:
    """Screen mapped building footprints against the modeled flood zone for elevation/retrofit."""
    ev = _ev()
    grid, zone = ev._any_flood(inputs)
    buildings = inputs.features("osm.buildings")
    height_grid = _optional_grid(inputs, "building_height_100m", prefer=("grid.cover",))
    cover = _load_cover_grid(inputs)
    protected = _protected_index(inputs, grid, max(100.0, grid.cell_m))
    frame = ev._frame(grid)
    _, freed, _ = _map_housing_moves(inputs, prior, grid)

    total = 0
    exposed_count = 0
    floor_area_exposed = 0.0
    exposed_rows: list[tuple[tuple[Any, ...], dict[str, Any], tuple[float, float]]] = []

    for feature in buildings:
        anchor = ev._anchor(feature)
        if anchor is None:
            continue
        i = grid.cell_of(*anchor)
        if i is None or not math.isfinite(zone[i]):
            continue
        total += 1
        flood_val = float(zone[i])
        if flood_val <= 0:
            continue

        props = feature.get("properties") or {}
        geom = feature.get("geometry") or {}
        footprint = polygon_area_m2(geom) if polygons_of(geom) else 0.0
        if footprint <= 0:
            footprint = float(props.get("area_m2") or 100.0)

        levels = _positive_float(props.get("num_floors")) or _positive_float(props.get("building:levels"))
        if levels is not None:
            storeys = levels
        else:
            raw_h = _positive_float(props.get("height")) or _positive_float(props.get("height_m"))
            if raw_h is not None:
                storeys = max(1.0, raw_h / STOREY_HEIGHT_M)
            elif height_grid is not None and math.isfinite(h := height_grid.at("building_height_100m", *anchor)) and h > 0:
                storeys = max(1.0, float(h) / STOREY_HEIGHT_M)
            else:
                storeys = 1.0

        floor_area = footprint * storeys
        exposed_count += 1
        floor_area_exposed += floor_area

        in_protected = protected is not None and protected.distance(*frame.xy(*anchor), 1.0) == 0.0
        built_up = _cover_value(cover, "land_cover:built-up", *anchor)
        on_freed = i in freed
        name = str(props.get("name") or f"Building {exposed_count}")
        score = (not on_freed, not in_protected, floor_area * flood_val, floor_area, -i)
        candidate = {
            "name": name,
            "cell": int(i),
            "lon": round(anchor[0], 6),
            "lat": round(anchor[1], 6),
            "footprint_m2": round(footprint, 1),
            "floor_area_m2": round(floor_area, 1),
            "flood_value": round(flood_val, 3),
            "in_protected_area": in_protected,
            "on_freed_land": on_freed,
            "built_up_share": round(built_up, 3) if built_up is not None else None,
        }
        exposed_rows.append((score, candidate, anchor))

    if total == 0:
        raise ev.MissingInputs("No mapped buildings lie inside the modeled flood coverage.")

    exposed_rows.sort(key=lambda row: row[0], reverse=True)
    picked = exposed_rows[:MAX_CANDIDATES]
    candidates = [{"rank": rank, **row[1]} for rank, row in enumerate(picked, 1)]
    outputs = {
        "buildings_total": total,
        "buildings_exposed": exposed_count,
        "floor_area_exposed_m2": round(floor_area_exposed),
        "candidates": candidates,
    }
    notes = []
    if height_grid is None:
        notes.append("Building height grid is unavailable; unlabelled buildings default to 1 storey.")
    if protected is None:
        notes.append("Protected-area boundaries are unavailable.")
    if not exposed_rows:
        return {
            "status": "completed",
            "reason": f"None of the {total} mapped buildings lies in the modeled flood zone.",
            "outputs": outputs,
        }

    features = [
        ev._feature(
            ev._point(*anchor),
            "adapt_building",
            cand["name"],
            floor_area_m2=cand["floor_area_m2"],
            footprint_m2=cand["footprint_m2"],
            flood_value=cand["flood_value"],
            in_protected_area=cand["in_protected_area"],
            grid_resolution_m=grid.cell_m,
        )
        for _, cand, anchor in picked
    ]
    reason = (
        "Flood-exposed buildings are ranked by floor area and flood exposure for elevation or wet floodproofing. "
        "Structural condition and foundation depth are not checked."
    )
    if notes:
        reason += " " + " ".join(notes)
    return {
        "status": "limited",
        "reason": reason,
        "outputs": outputs,
        "scene": ev._scene(
            "buildings",
            "Adapt buildings in the flood zone",
            f"{exposed_count} mapped buildings ({round(floor_area_exposed):,} m2 floor area) face modeled flood exposure.",
            features,
            on=("river",),
        ),
        "changes": {"type": "FeatureCollection", "features": features},
    }


def evaluate_active_travel(inputs: Inputs, prior: dict) -> dict[str, Any]:
    """Measure walkable access to amenities/streets, flag steep segments, and rank flat gap links."""
    ev = _ev()
    grid = _find_grid(inputs, "population", prefer=("grid.hazards",))
    _, population, _, _ = _adjusted_population(inputs, prior, grid)
    roads = inputs.features("osm.roads")
    slope_grid = _optional_grid(inputs, "slope", prefer=("grid.cover", "grid.terrain"))
    amenities = _optional_features(inputs, "osm.amenities")

    adjacency, cells, weight, _ = ev._walking_graph(grid, roads, None, None)
    if not adjacency:
        raise ev.MissingInputs("No usable walking or cycling segments were found in osm.roads.")

    steep_segments = 0
    if slope_grid is not None:
        for nodes in ev._walking_lines(roads):
            slopes = [slope_grid.at("slope", *pt) for pt in nodes]
            finite = [float(s) for s in slopes if math.isfinite(s)]
            if finite and max(finite) >= STEEP_SLOPE_DEG:
                steep_segments += 1

    frame = ev._frame(grid)
    all_nodes = list(adjacency)
    node_index = PointIndex([frame.xy(*pt) for pt in all_nodes], WALK_ACCESS_M)
    node_by_xy = {frame.xy(*pt): pt for pt in all_nodes}

    amenity_pts = [pt for f in amenities if (pt := ev._anchor(f)) is not None]
    amenity_nodes = []
    for pt in amenity_pts:
        d, node = _anchor_node(grid, cells, adjacency, *pt)
        if node is not None and d <= max(150.0, grid.cell_m * 1.5):
            amenity_nodes.append(node)

    reached_dist: dict[Any, float] = {}
    if amenity_nodes:
        reached_dist, _ = dijkstra(adjacency, weight, amenity_nodes, limit=WALK_ACCESS_M)

    walkable_access = 0.0
    gaps: list[tuple[tuple[Any, ...], dict[str, Any], list[list[float]]]] = []
    local_reach = max(150.0, grid.cell_m * 1.5)

    for i in np.flatnonzero(population > 0):
        idx = int(i)
        pop_val = float(population[idx])
        lon, lat = grid.center(idx)
        entry_dist, entry = _anchor_node(grid, cells, adjacency, lon, lat)

        if amenity_nodes:
            covered = entry is not None and reached_dist.get(entry, math.inf) + entry_dist <= WALK_ACCESS_M
        else:
            covered = entry is not None and entry_dist <= local_reach

        if covered:
            walkable_access += pop_val
            continue

        slope_val = None
        if slope_grid is not None:
            raw_s = slope_grid.at("slope", lon, lat)
            if math.isfinite(raw_s):
                slope_val = float(raw_s)
        is_flat = slope_val is None or slope_val < STEEP_SLOPE_DEG

        target_pt = None
        link_m = None
        if entry is not None:
            target_pt = entry
            link_m = entry_dist
        else:
            x, y = frame.xy(lon, lat)
            d_near = node_index.nearest(x, y, 2500.0)
            if math.isfinite(d_near):
                bx, by = int(x // WALK_ACCESS_M), int(y // WALK_ACCESS_M)
                r_buckets = int(math.ceil(2500.0 / WALK_ACCESS_M))
                nearby_xy = [
                    xy
                    for ix in range(bx - r_buckets, bx + r_buckets + 1)
                    for iy in range(by - r_buckets, by + r_buckets + 1)
                    for xy in node_index.cells.get((ix, iy), ())
                ]
                best_xy = min(nearby_xy, key=lambda xy: (xy[0] - x) ** 2 + (xy[1] - y) ** 2)
                target_pt = node_by_xy[best_xy]
                link_m = math.hypot(best_xy[0] - x, best_xy[1] - y)
            elif amenity_pts:
                best_pt = min(amenity_pts, key=lambda p: metres(lon, lat, *p))
                target_pt = best_pt
                link_m = metres(lon, lat, *best_pt)

        if target_pt is None:
            continue
        link_coords = [[lon, lat], [target_pt[0], target_pt[1]]] if metres(lon, lat, *target_pt) >= 1.0 else None
        score = (is_flat, pop_val, -(link_m or 0.0), -idx)
        cand = {
            "cell": idx,
            "lon": round(lon, 6),
            "lat": round(lat, 6),
            "residents": round(pop_val),
            "slope_deg": round(slope_val, 1) if slope_val is not None else None,
            "link_length_m": round(link_m or 0.0),
        }
        gaps.append((score, cand, link_coords or []))

    gaps.sort(key=lambda row: row[0], reverse=True)
    picked = gaps[:MAX_CANDIDATES]
    candidates = [{"rank": rank, **row[1]} for rank, row in enumerate(picked, 1)]

    outputs = {
        "residents_modeled": round(float(population.sum())),
        "residents_walkable_access": round(walkable_access),
        "steep_segments": steep_segments,
        "slope_modeled": slope_grid is not None,
        "amenities_mapped": len(amenity_pts),
        "candidates": candidates,
    }
    notes = []
    if slope_grid is None:
        notes.append("Slope data is unavailable; steep segments are unassessed.")
    if not amenity_pts:
        notes.append("Service locations are unavailable; access measures proximity to walkable streets only.")

    if not picked:
        return {
            "status": "limited" if notes else "completed",
            "reason": "All populated cells have modeled walking access." + (" " + " ".join(notes) if notes else ""),
            "outputs": outputs,
        }

    features = []
    for _, cand, coords in picked:
        geom = {"type": "LineString", "coordinates": coords} if coords else ev._polygon(grid, cand["cell"])
        features.append(
            ev._feature(
                geom,
                "active_travel_link",
                "Walkable gap link",
                residents=cand["residents"],
                link_length_m=cand["link_length_m"],
                slope_deg=cand["slope_deg"],
                grid_resolution_m=grid.cell_m,
            )
        )
    reason = (
        f"Walkable access is measured within {int(WALK_ACCESS_M)} m on mapped footpaths; "
        "pavement width, crossings and lighting are not checked."
    )
    if notes:
        reason += " " + " ".join(notes)
    return {
        "status": "limited",
        "reason": reason,
        "outputs": outputs,
        "scene": ev._scene(
            "active_travel",
            "Close walking and cycling gaps",
            f"{round(walkable_access):,} residents have walkable access; {len(picked)} priority gap links are flagged.",
            features,
        ),
    }


def evaluate_transit(inputs: Inputs, prior: dict) -> dict[str, Any]:
    """Measure 500 m transit access before/after housing moves and propose feeder stop sites."""
    ev = _ev()
    grid = _find_grid(inputs, "population", prefer=("grid.hazards",))
    baseline_pop, after_pop, _, receiving = _adjusted_population(inputs, prior, grid)
    stops = _optional_features(inputs, "osm.transit_stops")
    railways = _optional_features(inputs, "osm.railways")
    routes = _optional_features(inputs, "osm.transit_routes")

    if not stops and not railways:
        raise ev.MissingInputs("No mapped transit stops or railway lines were found.")

    frame = ev._frame(grid)
    stop_pts = [pt for f in stops if (pt := ev._anchor(f)) is not None]
    stop_index = PointIndex([frame.xy(*pt) for pt in stop_pts], TRANSIT_REACH_M) if stop_pts else None

    rail_lines = [coords for coords, _ in ev._lines(railways)]
    lat0 = grid.north - grid.h * grid.px / 2
    rail_index = LineIndex(rail_lines, lat0, TRANSIT_REACH_M) if rail_lines else None

    def near_transit(lon: float, lat: float) -> bool:
        if stop_index is not None and math.isfinite(stop_index.nearest(*frame.xy(lon, lat), TRANSIT_REACH_M)):
            return True
        if stop_index is None and rail_index is not None:
            return rail_index.near(lon, lat)
        return False

    today_near = 0.0
    after_near = 0.0
    underserved_cells: list[int] = []
    for i in range(grid.n):
        b_val = float(baseline_pop[i])
        a_val = float(after_pop[i])
        if b_val <= 0 and a_val <= 0:
            continue
        lon, lat = grid.center(i)
        if near_transit(lon, lat):
            today_near += b_val
            after_near += a_val
        elif a_val > 0:
            underserved_cells.append(i)

    candidates: list[dict[str, Any]] = []
    if underserved_cells:
        pts = np.array([grid.center(i) for i in underserved_cells])
        ux, uy = ev._xy(pts[:, 0], pts[:, 1], lat0)
        weights = np.array([float(after_pop[i]) for i in underserved_cells])
        is_rec = np.array([i in receiving for i in underserved_cells], dtype=bool)
        covered = np.zeros(len(underserved_cells), dtype=bool)
        reach2 = TRANSIT_REACH_M ** 2

        for rank in range(1, MAX_CANDIDATES + 1):
            open_mask = ~covered
            if not open_mask.any():
                break
            ox, oy, ow = ux[open_mask], uy[open_mask], weights[open_mask]
            # Evaluate every uncovered underserved cell as a potential feeder stop.
            best_idx = None
            best_score = (-1, -1.0, -1.0, -1)
            for idx_pos in np.flatnonzero(open_mask):
                dx = ox - ux[idx_pos]
                dy = oy - uy[idx_pos]
                gain = float(ow[dx * dx + dy * dy <= reach2].sum())
                score = (int(is_rec[idx_pos]), gain, float(weights[idx_pos]), -underserved_cells[idx_pos])
                if score > best_score:
                    best_score = score
                    best_idx = idx_pos
            if best_idx is None or best_score[1] <= 0:
                break
            covered |= (ux - ux[best_idx]) ** 2 + (uy - uy[best_idx]) ** 2 <= reach2
            cell_i = underserved_cells[best_idx]
            lon, lat = grid.center(cell_i)
            candidates.append({
                "rank": rank,
                "cell": int(cell_i),
                "lon": round(lon, 6),
                "lat": round(lat, 6),
                "residents_cell": round(float(weights[best_idx])),
                "residents_within_500m": round(best_score[1]),
                "is_receiving_cell": bool(is_rec[best_idx]),
            })

    outputs = {
        "residents_total_today": round(float(baseline_pop.sum())),
        "residents_total_after": round(float(after_pop.sum())),
        "residents_near_transit_today": round(today_near),
        "residents_near_transit_after": round(after_near),
        "transit_reach_m": int(TRANSIT_REACH_M),
        "stops_mapped": len(stop_pts),
        "railways_mapped": len(rail_lines),
        "routes_mapped": len(routes),
        "candidates": candidates,
    }
    if not candidates:
        return {
            "status": "completed",
            "reason": f"All modeled residents live within {int(TRANSIT_REACH_M)} m of mapped transit access.",
            "outputs": outputs,
        }

    features = [
        ev._feature(
            ev._point(cand["lon"], cand["lat"]),
            "transit_stop_candidate",
            "Feeder transit stop candidate",
            residents_within_500m=cand["residents_within_500m"],
            is_receiving_cell=cand["is_receiving_cell"],
            reach_m=int(TRANSIT_REACH_M),
            grid_resolution_m=grid.cell_m,
        )
        for cand in candidates
    ]
    note = "" if stop_pts else " Transit stops are absent; access uses railway lines as a proxy."
    return {
        "status": "limited",
        "reason": (
            f"Access is straight-line distance within {int(TRANSIT_REACH_M)} m; "
            "service frequency, vehicle capacity and walking barriers are not checked." + note
        ),
        "outputs": outputs,
        "scene": ev._scene(
            "transit",
            "Serve receiving neighborhoods with transit",
            f"{round(after_near):,} residents live within {int(TRANSIT_REACH_M)} m of transit after relocation; "
            f"{len(candidates)} feeder stops are proposed.",
            features,
        ),
    }


def evaluate_clean_power(inputs: Inputs, prior: dict) -> dict[str, Any]:
    """Site ground PV on non-protected open or freed cells with top solar yield."""
    ev = _ev()
    solar_grid = _find_grid(inputs, "solar_pvout", prefer=("grid.cover", "grid.climate"))
    pvout = ev._band(solar_grid, "solar_pvout")
    wind_grid = _optional_grid(inputs, "wind_power_100m", prefer=("grid.cover",))
    cdd_grid = _optional_grid(inputs, "cooling_degree_days", prefer=("grid.climate", "grid.cover"))
    cover = _load_cover_grid(inputs)
    pop_grid = _optional_grid(inputs, "population", prefer=("grid.hazards",))
    protected = _protected_index(inputs, solar_grid, max(100.0, solar_grid.cell_m))
    boundary_inside = _optional_boundary_mask(inputs, solar_grid)
    _, freed, receiving = _map_housing_moves(inputs, prior, solar_grid)

    pop_after = None
    if pop_grid is not None:
        _, pop_after, _, _ = _adjusted_population(inputs, prior, pop_grid)

    frame = ev._frame(solar_grid)
    ranked: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
    wind_vals: list[float] = []
    cdd_vals: list[float] = []

    for i in range(solar_grid.n):
        pv = float(pvout[i])
        if not math.isfinite(pv) or pv <= 0:
            continue
        if boundary_inside is not None and not boundary_inside[i]:
            continue
        if i in receiving:
            continue

        lon, lat = solar_grid.center(i)
        if protected is not None and protected.distance(*frame.xy(lon, lat), 1.0) == 0.0:
            continue

        if pop_after is not None:
            pi = i if pop_grid is solar_grid else pop_grid.cell_of(lon, lat)
            if pi is not None and pop_after[pi] > 1.0 and i not in freed:
                continue

        water = _cover_value(cover, "land_cover:water", lon, lat) or 0.0
        wetland = _cover_value(cover, "land_cover:wetland", lon, lat) or 0.0
        if water + wetland > 0.25:
            continue

        green = _green_share(cover, lon, lat)
        bare = _cover_value(cover, "land_cover:bare", lon, lat)
        built_up = _cover_value(cover, "land_cover:built-up", lon, lat)

        if i in freed:
            open_share = max(0.5, 1.0 - water - wetland)
        elif bare is not None or built_up is not None:
            open_share = (bare or 0.0) + max(0.0, (built_up or 0.0) * 0.5)
            if green is not None and green > MAX_GREEN_SHARE:
                continue
            if open_share < MIN_OPEN_SHARE:
                continue
        elif green is not None:
            if green > MAX_GREEN_SHARE:
                continue
            open_share = max(0.0, 1.0 - green - water - wetland)
            if open_share < MIN_OPEN_SHARE:
                continue
        else:
            open_share = 0.5

        area_m2 = solar_grid.cell_area(i) * min(1.0, open_share)
        kwp = area_m2 * PV_KWP_PER_M2_LAND
        mwh_year = kwp * pv * DAYS_PER_YEAR / 1000.0
        w_val = wind_grid.at("wind_power_100m", lon, lat) if wind_grid is not None else math.nan
        c_val = cdd_grid.at("cooling_degree_days", lon, lat) if cdd_grid is not None else math.nan
        if math.isfinite(w_val):
            wind_vals.append(float(w_val))
        if math.isfinite(c_val):
            cdd_vals.append(float(c_val))

        score = (round(mwh_year, 6), round(pv, 6), i in freed, -i)
        ranked.append((
            score,
            {
                "cell": int(i),
                "lon": round(lon, 6),
                "lat": round(lat, 6),
                "pvout_kwh_kwp_day": round(pv, 3),
                "capacity_mwp": round(kwp / 1000.0, 3),
                "generation_gwh": round(mwh_year / 1000.0, 3),
                "is_freed": i in freed,
                "wind_power_w_m2": round(float(w_val), 1) if math.isfinite(w_val) else None,
            },
        ))

    if not ranked:
        raise ev.MissingInputs("No non-protected open or freed cells with positive solar yield were found.")

    ranked.sort(key=lambda row: row[0], reverse=True)
    picked = ranked[:MAX_CANDIDATES]
    candidates = [{"rank": rank, **row[1]} for rank, row in enumerate(picked, 1)]
    potential_mwp = round(sum(c["capacity_mwp"] for c in candidates), 2)
    potential_gwh = round(sum(c["generation_gwh"] for c in candidates), 2)

    outputs: dict[str, Any] = {
        "eligible_cells": len(ranked),
        "potential_mwp": potential_mwp,
        "potential_gwh": potential_gwh,
        "candidates": candidates,
    }
    if wind_vals:
        outputs["wind_mean_w_m2"] = round(sum(wind_vals) / len(wind_vals), 1)
    if cdd_vals:
        outputs["cooling_degree_days_mean"] = round(sum(cdd_vals) / len(cdd_vals), 1)

    notes = []
    if cover is None:
        notes.append("Land-cover shares are unavailable; open land share defaults to 50%.")
    if protected is None:
        notes.append("Protected-area boundaries are unavailable.")

    features = [
        ev._feature(
            ev._polygon(solar_grid, c["cell"]),
            "clean_power_site",
            "Ground solar PV candidate",
            capacity_mwp=c["capacity_mwp"],
            generation_gwh=c["generation_gwh"],
            pvout_kwh_kwp_day=c["pvout_kwh_kwp_day"],
            is_freed=c["is_freed"],
            grid_resolution_m=solar_grid.cell_m,
        )
        for c in candidates
    ]
    reason = (
        "Ground solar PV sites are ranked by annual yield on non-protected open or freed cells; "
        "grid connection capacity, shading and land ownership are not checked."
    )
    if notes:
        reason += " " + " ".join(notes)
    return {
        "status": "limited",
        "reason": reason,
        "outputs": outputs,
        "scene": ev._scene(
            "clean_power",
            "Generate clean power on open and freed land",
            f"Top {len(candidates)} solar sites offer {potential_mwp:.1f} MWp ({potential_gwh:.1f} GWh/yr).",
            features,
        ),
    }


def evaluate_wetlands(inputs: Inputs, prior: dict) -> dict[str, Any]:
    """Rank low-lying freed or open cells near waterways for flood-storage wetlands."""
    ev = _ev()
    flood_grid, zone = ev._any_flood(inputs)
    elev_grid = _find_grid(inputs, "elevation", prefer=("grid.cover", "grid.terrain"))
    waterways = _optional_features(inputs, "osm.waterways")
    cover = _load_cover_grid(inputs)
    pop_grid = _optional_grid(inputs, "population", prefer=("grid.hazards",))
    boundary_inside = _optional_boundary_mask(inputs, flood_grid)
    _, freed, receiving = _map_housing_moves(inputs, prior, flood_grid)

    pop_after = None
    if pop_grid is not None:
        _, pop_after, _, _ = _adjusted_population(inputs, prior, pop_grid)

    lat0 = flood_grid.north - flood_grid.h * flood_grid.px / 2
    waterway_lines = [coords for coords, _ in ev._lines(waterways)]
    waterway_index = LineIndex(waterway_lines, lat0, WATERWAY_SEARCH_M) if waterway_lines else None

    valid_elevs = []
    cell_elevs: dict[int, float] = {}
    for i in range(flood_grid.n):
        if not math.isfinite(zone[i]):
            continue
        if boundary_inside is not None and not boundary_inside[i]:
            continue
        e_val = elev_grid.at("elevation", *flood_grid.center(i))
        if math.isfinite(e_val):
            e_f = float(e_val)
            cell_elevs[i] = e_f
            valid_elevs.append(e_f)

    if not cell_elevs:
        raise ev.MissingInputs("No cells have both modeled flood coverage and elevation data.")

    elev_threshold = float(np.median(valid_elevs))
    ranked: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    for i, elev in cell_elevs.items():
        if i in receiving:
            continue
        lon, lat = flood_grid.center(i)
        if pop_after is not None:
            pi = i if pop_grid is flood_grid else pop_grid.cell_of(lon, lat)
            if pi is not None and pop_after[pi] > 1.0 and i not in freed:
                continue

        water = _cover_value(cover, "land_cover:water", lon, lat) or 0.0
        if water >= 0.5:
            continue
        built_up = _cover_value(cover, "land_cover:built-up", lon, lat) or 0.0
        is_freed = i in freed
        in_flood = float(zone[i]) > 0
        dist_m = waterway_index.distance(lon, lat, WATERWAY_SEARCH_M) if waterway_index is not None else None
        near_waterway = dist_m is not None

        if not is_freed and not in_flood and not (near_waterway and elev <= elev_threshold):
            continue
        if not is_freed and elev > elev_threshold and not near_waterway:
            continue

        usable_share = max(0.2, 1.0 - water) if is_freed else max(0.2, 1.0 - built_up - water)
        area_m2 = flood_grid.cell_area(i) * min(1.0, usable_share)
        flood_depth = float(zone[i])
        depth_m = max(DEFAULT_RETENTION_DEPTH_M, min(1.5, flood_depth)) if in_flood else DEFAULT_RETENTION_DEPTH_M
        storage_m3 = area_m2 * depth_m

        proximity_weight = 1.0 / (1.0 + (dist_m or 0.0) / 250.0)
        rank_score = (
            1 if is_freed else 0,
            1 if near_waterway else 0,
            1 if in_flood else 0,
            -elev,
            storage_m3 * proximity_weight,
            -i,
        )
        ranked.append((
            rank_score,
            {
                "cell": int(i),
                "lon": round(lon, 6),
                "lat": round(lat, 6),
                "elevation_m": round(elev, 1),
                "area_m2": round(area_m2),
                "storage_m3": round(storage_m3),
                "distance_waterway_m": round(dist_m) if dist_m is not None else None,
                "is_freed": is_freed,
            },
        ))

    if not ranked:
        raise ev.MissingInputs("No low-lying open or freed cells were found for flood storage.")

    ranked.sort(key=lambda row: row[0], reverse=True)
    picked = ranked[:MAX_CANDIDATES]
    candidates = [{"rank": rank, **row[1]} for rank, row in enumerate(picked, 1)]
    area_ha = round(sum(c["area_m2"] for c in candidates) / 10_000.0, 2)
    est_storage = round(sum(c["storage_m3"] for c in candidates))

    outputs = {
        "candidate_cells": len(ranked),
        "selected_cells": len(candidates),
        "storage_area_ha": area_ha,
        "estimated_storage_m3": est_storage,
        "candidates": candidates,
    }
    notes = []
    if waterway_index is None:
        notes.append("Waterway geometry is unavailable; flood-zone and low-elevation cells are used.")
    if cover is None:
        notes.append("Land-cover shares are unavailable.")

    features = [
        ev._feature(
            ev._polygon(flood_grid, c["cell"]),
            "wetland_site",
            "Flood storage wetland candidate",
            storage_m3=c["storage_m3"],
            elevation_m=c["elevation_m"],
            is_freed=c["is_freed"],
            grid_resolution_m=flood_grid.cell_m,
        )
        for c in candidates
    ]
    reason = (
        "Flood storage volume uses a retention-depth estimate on low-lying open or freed cells; "
        "soil infiltration, hydrographs and upstream catchment routing are not modeled."
    )
    if notes:
        reason += " " + " ".join(notes)
    return {
        "status": "limited",
        "reason": reason,
        "outputs": outputs,
        "scene": ev._scene(
            "wetlands",
            "Create flood-storage wetlands",
            f"Top {len(candidates)} wetland sites provide an estimated {est_storage:,} m3 of flood storage ({area_ha:.1f} ha).",
            features,
            on=("river",),
        ),
    }


def evaluate_habitat(inputs: Inputs, prior: dict) -> dict[str, Any]:
    """Rank freed or open cells adjacent to protected areas or green corridors for restoration."""
    ev = _ev()
    green_grid = _optional_grid(inputs, "greenness", prefer=("grid.cover",))
    bio_grid = _optional_grid(inputs, "biomass", prefer=("grid.cover",))
    cover = _load_cover_grid(inputs)
    base_grid = green_grid or bio_grid or cover or _optional_grid(inputs, "population", prefer=("grid.hazards",))
    if base_grid is None:
        raise ev.MissingInputs("No greenness, biomass, or land-cover grid is available for habitat assessment.")

    protected_feats = _optional_features(inputs, "osm.protected_areas")
    if not protected_feats and green_grid is None and bio_grid is None:
        raise ev.MissingInputs("No protected areas, greenness, or biomass data is available for habitat restoration.")

    protected_polys = [f["geometry"] for f in protected_feats if polygons_of(f.get("geometry") or {})]
    protected_ha = sum(polygon_area_m2(geom) for geom in protected_polys) / 10_000.0
    frame = ev._frame(base_grid)
    protected_index = PolygonIndex(protected_polys, frame, HABITAT_PROTECTED_SEARCH_M) if protected_polys else None

    pop_grid = _optional_grid(inputs, "population", prefer=("grid.hazards",))
    pop_after = None
    if pop_grid is not None:
        _, pop_after, _, _ = _adjusted_population(inputs, prior, pop_grid)

    boundary_inside = _optional_boundary_mask(inputs, base_grid)
    _, freed, receiving = _map_housing_moves(inputs, prior, base_grid)

    corridor_cells: set[int] = set()
    bio_reference: list[float] = []
    for i in range(base_grid.n):
        lon, lat = base_grid.center(i)
        g_share = _green_share(cover, lon, lat)
        g_val = green_grid.at("greenness", lon, lat) if green_grid is not None else math.nan
        is_corridor = (g_share is not None and g_share >= 0.5) or (math.isfinite(g_val) and g_val >= 0.5)
        if is_corridor:
            corridor_cells.add(i)
        if bio_grid is not None and math.isfinite(b_val := bio_grid.at("biomass", lon, lat)) and is_corridor:
            bio_reference.append(float(b_val))

    target_bio = float(np.percentile(bio_reference, 75)) if bio_reference else 50.0
    ranked: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    for i in range(base_grid.n):
        if boundary_inside is not None and not boundary_inside[i]:
            continue
        if i in receiving:
            continue
        lon, lat = base_grid.center(i)
        prot_dist = (
            protected_index.distance(*frame.xy(lon, lat), HABITAT_PROTECTED_SEARCH_M)
            if protected_index is not None else math.inf
        )
        if prot_dist == 0.0:
            continue

        if pop_after is not None:
            pi = i if pop_grid is base_grid else pop_grid.cell_of(lon, lat)
            if pi is not None and pop_after[pi] > 1.0 and i not in freed:
                continue

        water = _cover_value(cover, "land_cover:water", lon, lat) or 0.0
        if water >= 0.5:
            continue

        g_share = _green_share(cover, lon, lat)
        if i not in freed and g_share is not None and g_share >= 0.8:
            continue

        y, x = divmod(i, base_grid.w)
        adj_corridor = any(
            (r * base_grid.w + c) in corridor_cells
            for r in range(max(0, y - 1), min(base_grid.h, y + 2))
            for c in range(max(0, x - 1), min(base_grid.w, x + 2))
            if (r, c) != (y, x)
        )
        adj_protected = math.isfinite(prot_dist) and prot_dist <= base_grid.cell_m * 1.5

        area_ha = base_grid.cell_area(i) / 10_000.0
        if bio_grid is not None and math.isfinite(cur_bio := bio_grid.at("biomass", lon, lat)):
            gain_t = max(5.0, target_bio - max(0.0, float(cur_bio))) * area_ha
        else:
            gain_t = DEFAULT_BIOMASS_GAIN_T_HA * area_ha

        score = (
            1 if i in freed else 0,
            1 if (adj_protected or adj_corridor) else 0,
            -(prot_dist if math.isfinite(prot_dist) else HABITAT_PROTECTED_SEARCH_M),
            gain_t,
            -i,
        )
        ranked.append((
            score,
            {
                "cell": int(i),
                "lon": round(lon, 6),
                "lat": round(lat, 6),
                "area_ha": round(area_ha, 3),
                "biomass_gain_t": round(gain_t, 1),
                "adjacent_corridor": adj_protected or adj_corridor,
                "distance_protected_m": round(prot_dist) if math.isfinite(prot_dist) else None,
                "is_freed": i in freed,
            },
        ))

    if not ranked:
        raise ev.MissingInputs("No eligible open or freed cells were found for habitat restoration.")

    ranked.sort(key=lambda row: row[0], reverse=True)
    picked = ranked[:MAX_CANDIDATES]
    candidates = [{"rank": rank, **row[1]} for rank, row in enumerate(picked, 1)]
    restoration_ha = round(sum(c["area_ha"] for c in candidates), 2)
    biomass_gain_t = round(sum(c["biomass_gain_t"] for c in candidates), 1)

    outputs = {
        "protected_ha": round(protected_ha, 2),
        "restoration_ha": restoration_ha,
        "biomass_gain_t": biomass_gain_t,
        "candidate_cells": len(ranked),
        "candidates": candidates,
    }
    notes = []
    if protected_index is None:
        notes.append("Protected-area polygons are unavailable.")
    if bio_grid is None:
        notes.append("Biomass grid is unavailable; carbon gain uses a default per-hectare rate.")

    features = [
        ev._feature(
            ev._polygon(base_grid, c["cell"]),
            "restore_habitat",
            "Habitat restoration site",
            area_ha=c["area_ha"],
            biomass_gain_t=c["biomass_gain_t"],
            adjacent_corridor=c["adjacent_corridor"],
            is_freed=c["is_freed"],
            grid_resolution_m=base_grid.cell_m,
        )
        for c in candidates
    ]
    reason = (
        "Restoration sites prioritize freed and open cells adjacent to protected areas or green corridors; "
        "species suitability, soil carbon and land tenure are not checked."
    )
    if notes:
        reason += " " + " ".join(notes)
    return {
        "status": "limited",
        "reason": reason,
        "outputs": outputs,
        "scene": ev._scene(
            "habitat",
            "Restore habitat and carbon corridors",
            f"Top {len(candidates)} restoration sites cover {restoration_ha:.1f} ha (+{biomass_gain_t:,.0f} t biomass).",
            features,
        ),
    }
