"""Deterministic proposal checks against the stored data of a city revision."""

from __future__ import annotations

import itertools
import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from ..analyze.common import PolygonIndex, Raster, polygons_of
from ..analyze.inputs import Input
from ..city.build import Frame
from ..grid import COMPARED
from ..network import M_LAT, M_LON, connect, metres, node_near, sample_road
from ..plan.build import GREEN, fill_nearest, rectangles, serve_order
from ..safe_network import dijkstra
from ..sources import DataSource, GridMeta, PostGISSource
from ..workflow.tiling import boundary_mask
from .spatial import ReceivingCells

PARK_ACCESS_M = 300
CAP_PERCENTILE = 90
MIN_SHORT_CROSSING_SHARE = 0.9
MAX_SCENE_MOVES = 16


class MissingInputs(ValueError):
    pass


@dataclass
class Inputs:
    source: DataSource
    project: str
    receipts: set[str] = field(default_factory=set)
    prior_receipts: set[str] = field(default_factory=set)

    def raster(self, key: str, bands: set[str]) -> Raster:
        found = self.source.asset_path(self.project, key)
        if found is None:
            raise MissingInputs(f"The baseline has no readable {key} grid.")
        info, path = found
        cell_m = info.meta.cell_m if isinstance(info.meta, GridMeta) else None
        grid = Raster(key, Input(path, info.receipt_ids, cell_m=cell_m), bands)
        self.receipts.update(info.receipt_ids)
        return grid

    def features(self, key: str) -> list[dict]:
        layer = self.source.get_layer(self.project, key)
        if not layer or not layer.get("features"):
            raise MissingInputs(f"The baseline has no features in {key}.")
        for meta in self.source.list_layers(self.project) or []:
            if meta.key == key:
                self.receipts.update(meta.receipt_ids)
                break
        return layer["features"]

    def boundary(self) -> dict:
        for feature in self.features("boundary"):
            geometry = feature.get("geometry") or {}
            if geometry.get("type") in {"Polygon", "MultiPolygon"}:
                return geometry
        raise MissingInputs("The baseline has no stored city boundary geometry.")


def _band(grid: Raster, name: str) -> np.ndarray:
    if not grid.has(name):
        raise MissingInputs(f"{grid.key} does not contain {name}.")
    return np.asarray(grid.bands[name])


def _frame(grid: Raster) -> Frame:
    return Frame(grid.west + grid.w * grid.px / 2, grid.north - grid.h * grid.px / 2)


def _lines(features):
    for feature in features:
        geometry = feature.get("geometry") or {}
        coordinates = geometry.get("coordinates") or []
        parts = [coordinates] if geometry.get("type") == "LineString" else (
            coordinates if geometry.get("type") == "MultiLineString" else []
        )
        for part in parts:
            if len(part) > 1:
                yield part, feature.get("properties") or {}


def _polygon(grid, i):
    w, s, e, n = grid.bounds(int(i))
    return {"type": "Polygon", "coordinates": [[[w, s], [e, s], [e, n], [w, n], [w, s]]]}


def _feature(geometry, action, label, **metrics):
    return {
        "type": "Feature", "geometry": geometry,
        "properties": {"action": action, "label": label, **metrics},
    }


def _points(coordinates):
    if coordinates and isinstance(coordinates[0], (int, float)):
        yield coordinates[:2]
    else:
        for child in coordinates:
            yield from _points(child)


def _scene(key, title, caption, features, *, on=()):
    positions = [point for f in features for point in _points(f["geometry"]["coordinates"])]
    if not positions:
        return None
    xs, ys = zip(*positions)
    return {
        "id": key, "title": title, "caption": caption,
        "bbox": [min(xs), min(ys), max(xs), max(ys)],
        "features": {"type": "FeatureCollection", "features": features},
        "on": list(on), "mode": "plan",
    }


def _area_changes(grid, moves):
    departures, arrivals = Counter(), Counter()
    for origin, target, count, _ in moves:
        departures[origin] += count
        arrivals[target] += count
    changes = []
    for footprint, action, label in (
        (departures, "move_from", "Modeled departure areas"),
        (arrivals, "receive", "Modeled receiving areas"),
    ):
        polygons = []
        for left, top, right, bottom in rectangles(set(footprint), grid.w):
            west, _, _, north = grid.bounds(top * grid.w + left)
            _, south, east, _ = grid.bounds(bottom * grid.w + right)
            polygons.append([[[west, south], [east, south], [east, north], [west, north], [west, south]]])
        if polygons:
            changes.append(_feature({"type": "MultiPolygon", "coordinates": polygons}, action, label,
                                    residents=round(sum(footprint.values())), cells=len(footprint)))
    return {"type": "FeatureCollection", "features": changes}


def _housing(inputs: Inputs, _prior: dict, *, variant: str = "balanced") -> dict:
    cover_names = {"land_cover:built-up"} | {"land_cover:" + name for name in GREEN}
    cover = inputs.raster("grid.cover", cover_names)
    grid = inputs.raster("grid.hazards", set(COMPARED) | {"population", "built_surface", "quake_pga"})
    if (grid.w, grid.h, grid.px, grid.north, grid.west) != (cover.w, cover.h, cover.px, cover.north, cover.west):
        raise MissingInputs("Housing and land-cover data use different grid layouts.")
    boundary = inputs.boundary()
    resident = _band(grid, "population")
    built = _band(grid, "built_surface")
    built_up = _band(cover, "land_cover:built-up")
    green = sum(np.nan_to_num(_band(cover, name)) for name in cover_names if name != "land_cover:built-up")
    known = np.ones(grid.n, dtype=bool)
    exposed = np.zeros(grid.n, dtype=bool)
    for name in COMPARED:
        values = _band(grid, name)
        if name == "liquefaction:in_zone" and grid.has("quake_pga"):
            quake = _band(grid, "quake_pga")
            values = np.where(~np.isfinite(values) & (quake < 0.1), 0, values)
        exposed |= values > 0
        known &= np.isfinite(values)
    inside = boundary_mask(boundary, grid.west, grid.north, grid.px, grid.px, grid.w, grid.h).ravel()
    interior = inside.copy()
    # Exclude touching boundary cells from receiving proposals.
    for dx, dy in itertools.product((-0.499, 0.499), repeat=2):
        interior &= boundary_mask(
            boundary, grid.west + dx * grid.px, grid.north + dy * grid.px, grid.px, grid.px, grid.w, grid.h,
        ).ravel()
    occupied = np.isfinite(resident) & (resident > 0)
    exposed_people = occupied & exposed
    # Leave uncertain non-exposed cells in place and report their unsupported coverage.
    unknown = float(resident[occupied & ~exposed & ~known].sum())
    origins = np.flatnonzero(exposed_people)
    total = float(resident[occupied].sum())
    empty = {"moves": [], "residents_moved": 0, "mean_move_m": None, "max_move_m": None,
             "population_retained": total, "unknown_residents": unknown}
    if not len(origins):
        return {"status": "limited" if unknown else "completed",
                "reason": "No residents were identified in the stored hazard zones.",
                "outputs": {**empty, "unplaced_residents": 0, "fully_relocated": not unknown}}
    areas = np.repeat([grid.cell_area(r * grid.w) / 10_000 for r in range(grid.h)], grid.w)
    densities = resident[occupied & inside] / areas[occupied & inside]
    if not len(densities):
        raise MissingInputs("No populated grid cells overlap the stored city boundary.")
    cap = float(np.percentile(densities, CAP_PERCENTILE, method="nearest"))
    receive = set(map(int, np.flatnonzero(interior & known & ~exposed & np.isfinite(resident)
                                        & (built > 0) & (built_up >= 0.5) & (green < 0.5)
                                        & (resident < cap * areas))))
    demand = {int(i): float(resident[i]) for i in origins}
    if not receive:
        return {"status": "limited", "reason": "No modeled safe built cells have spare capacity.",
                "outputs": {**empty, "unplaced_residents": sum(demand.values()), "fully_relocated": False}}
    lat = math.radians(grid.north - grid.px * grid.h / 2)
    kx, ky = grid.px * M_LON * math.cos(lat), grid.px * M_LAT

    candidates = ReceivingCells(receive, grid.w, kx, ky)
    order, nearest = serve_order(demand, demand, receive, grid.w, kx, ky,
                                nearest_fn=lambda i: next(candidates.ordered(i)))
    if variant == "near_first":
        order.sort(key=lambda i: (nearest[i][0], -demand[i], i))
    room = {i: float(cap * areas[i] - resident[i]) for i in receive}
    capacity = sum(room.values())
    # Avoid repeatedly searching an exhausted city after the last vacancy.
    running_need, served = 0.0, []
    for i in order:
        if running_need >= capacity:
            break
        served.append(i)
        running_need += demand[i]
    moves, unplaced = fill_nearest(served, demand, receive, room, grid.w, kx, ky,
                                   candidates=lambda i: candidates.ordered(i, room))
    remainder = sum(unplaced.values()) + sum(demand[i] for i in order[len(served):])
    moved = sum(amount for _, _, amount, _ in moves)
    mean_move = sum(amount * distance for _, _, amount, distance in moves) / moved if moved else None
    max_move = max((distance for _, _, _, distance in moves), default=None)
    features = []
    for a, b, amount, distance in sorted(moves, key=lambda m: (-m[2], m[0], m[1]))[:MAX_SCENE_MOVES]:
        metrics = {"residents": round(amount), "distance_m": round(distance)}
        features.extend((
            _feature(_polygon(grid, a), "move_from", "Modeled departure area", **metrics),
            _feature(_polygon(grid, b), "receive", "Receiving area", **metrics),
            _feature({"type": "LineString", "coordinates": [grid.center(a), grid.center(b)]},
                     "relocation", "Modeled resident move", **metrics),
        ))
    result = {
        "status": "limited" if remainder > 0.01 or unknown > 0.01 else "completed",
        "reason": f"Modeled {moved:,.0f} moves. Unplaced: {remainder:,.0f}. Hazard coverage unknown: {unknown:,.0f}.",
        "outputs": {
            "moves": [[a, b, amount] for a, b, amount, _ in moves], "residents_moved": moved,
            "mean_move_m": mean_move, "max_move_m": max_move,
            "unplaced_residents": remainder, "unknown_residents": unknown,
            "population_retained": total, "fully_relocated": remainder <= 0.01 and unknown <= 0.01,
        },
    }
    if features:
        caption = (
            "We propose moving residents from exposed blocks to areas with spare capacity."
            if result["status"] == "completed" else
            "We identify receiving areas for some moves. This draft still has housing or hazard coverage gaps."
        )
        result["changes"] = _area_changes(grid, moves)
        result["scene"] = _scene("housing", "Locate safe housing", caption, features)
    return result


def _flood(inputs, *, regional: bool):
    key = "grid.hazards" if regional else "grid.flood"
    grid = inputs.raster(key, {"flood_river:in_zone", "flood_river", "population"})
    band = "flood_river:in_zone" if grid.has("flood_river:in_zone") else "flood_river"
    return grid, _band(grid, band)


def _road_candidates(inputs, prior, *, variant: str = "balanced"):
    grid, band = _flood(inputs, regional=True)
    population = np.nan_to_num(_band(grid, "population"))
    housing = prior.get("housing", {})
    moves = housing.get("outputs", {}).get("moves", ())
    if moves:
        inputs.prior_receipts.update(housing.get("receipt_ids", ()))
    for a, b, count in moves:
        population[a] -= count
        population[b] += count
    roads = inputs.features("osm.roads")
    safe, candidates = [], []
    for line, props in _lines(roads):
        kind = props.get("highway") or props.get("class")
        if kind in {"footway", "steps", "path", "bridleway", "cycleway", "construction"}:
            continue
        segment = sample_road(line, grid.cell_of, band)
        if not segment["cells"] or any(not math.isfinite(band[i]) for i in segment["cells"]):
            continue
        start, end = [grid.cell_of(*point[:2]) for point in (line[0], line[-1])]
        if segment["len_any"] <= 0:
            safe.append(segment)
        elif start is not None and end is not None and band[start] == band[end] == 0:
            candidates.append((line, props, segment))
    del roads
    uf, cell_node = connect(safe)
    component_people = Counter()
    for i in np.flatnonzero(population > 0):
        node = node_near(cell_node, int(i), grid.w, grid.h)
        if node is not None:
            component_people[uf.find(node)] += population[i]
    if not component_people:
        raise MissingInputs("No populated road components were found on the modeled flood grid.")
    feasible = []
    current = max(component_people.values())
    for line, props, segment in candidates:
        keys = segment["keys"]
        if keys[0] not in uf.parent or keys[-1] not in uf.parent:
            continue
        a, b = uf.find(keys[0]), uf.find(keys[-1])
        if a == b or min(component_people[a], component_people[b]) <= 0:
            continue
        served = component_people[a] + component_people[b]
        score = max(0.0, served - current), min(component_people[a], component_people[b]), -segment["len_any"]
        feasible.append((score, line, props, served, segment["len_any"]))
    if not feasible:
        raise MissingInputs("No single modeled crossing joins two populated road components.")
    best = max(feasible, key=lambda fit: fit[0])
    if variant == "short_crossing":
        threshold = MIN_SHORT_CROSSING_SHARE * max(fit[3] for fit in feasible)
        best = min((fit for fit in feasible if fit[3] >= threshold),
                   key=lambda fit: (fit[4], -fit[3], -fit[0][1], _walking_nodes(fit[1])))
    _, line, props, served, exposed = best
    label = str(props.get("name") or "Crossing candidate")
    features = [_feature({"type": "LineString", "coordinates": line}, "bridge_candidate", label,
                         residents_connected=round(served), exposed_m=round(exposed),
                         largest_component_before=round(current), grid_resolution_m=grid.cell_m)]
    return {"status": "limited",
            "reason": "Compared modeled road closures and reconnection. Structural feasibility remains unevaluated.",
            "scene": _scene("roads", "Reconnect roads across the flood",
                            "We test keeping this crossing open to reconnect people on both sides of the flood.",
                            features, on=("river",)),
            "outputs": {"largest_component_before": round(current),
                        "largest_component_with_crossing": round(max(current, served)),
                        "crossing_exposed_m": round(exposed)}}


def _transmission(inputs, _prior):
    grid, band = _flood(inputs, regional=False)
    best = None
    for line, props in _lines(inputs.features("osm.power_lines")):
        segment = sample_road(line, grid.cell_of, band)
        if segment["cells"] and all(math.isfinite(band[i]) for i in segment["cells"]) and segment["len_any"] > 0:
            if best is None or segment["len_any"] > best[0]:
                best = segment["len_any"], line, props
    if best is None:
        raise MissingInputs("No transmission line with modeled flood exposure was found.")
    exposed, line, props = best
    features = [_feature({"type": "LineString", "coordinates": line}, "harden_line",
                         str(props.get("name") or "Exposed transmission line"),
                         exposed_m=round(exposed), grid_resolution_m=grid.cell_m)]
    return {"status": "limited",
            "reason": "Found a hardening candidate. Corridor, load and capacity checks are unavailable.",
            "scene": _scene("transmission", "Protect an exposed transmission line",
                            "We flag this flood-exposed line for hardening.", features, on=("river",)),
            "outputs": {"exposed_length_m": round(exposed)}}


def _walking_nodes(line):
    return tuple(tuple(round(value, 7) for value in point[:2]) for point in line)


def _walking_lines(roads):
    for line, props in _lines(roads):
        kind = props.get("highway") or props.get("class")
        if not kind or kind in {"motorway", "motorway_link", "trunk", "trunk_link", "construction", "proposed"}:
            continue
        if props.get("foot") in {"no", "private"} or props.get("access") in {"no", "private"}:
            continue
        yield _walking_nodes(line)


def _covered_river_segment(grid, river, line):
    if any(grid.cell_of(*point) is None for point in line):
        return None
    segment = sample_road(line, grid.cell_of, river)
    if segment["cells"] and all(math.isfinite(river[i]) for i in segment["cells"]):
        return segment
    return None


def _walking_graph(grid, roads, river, crossing):
    adjacency = defaultdict(list)
    flood_open = defaultdict(list)
    flood_closed = defaultdict(list)
    cells = defaultdict(set)
    weight = []
    crossing_used = False
    for nodes in _walking_lines(roads):
        intact = reopened = False
        if river is not None and crossing:
            segment = _covered_river_segment(grid, river, nodes)
            if segment is not None:
                intact = segment["zmax"] == 0
                reopened = segment["len_any"] > 0 and (nodes == crossing or nodes[::-1] == crossing)
                crossing_used |= reopened
        for point in nodes:
            if (i := grid.cell_of(*point)) is not None:
                cells[i].add(point)
        for a, b in zip(nodes, nodes[1:]):
            if a == b:
                continue
            edge = len(weight)
            adjacency[a].append((b, edge))
            adjacency[b].append((a, edge))
            if intact or reopened:
                flood_open[a].append((b, edge))
                flood_open[b].append((a, edge))
            if intact:
                flood_closed[a].append((b, edge))
                flood_closed[b].append((a, edge))
            weight.append(metres(*a, *b))
    return adjacency, cells, weight, (flood_open, flood_closed) if crossing_used else None


def _parks(inputs, prior):
    housing = prior.get("housing", {})
    moves = housing.get("outputs", {}).get("moves", [])
    if not moves:
        raise MissingInputs("No released housing cells are available to test as park sites.")
    inputs.prior_receipts.update(housing.get("receipt_ids", ()))
    grid = inputs.raster("grid.hazards", {"population", "flood_river:in_zone", "flood_river"})
    cover = inputs.raster("grid.cover", {"land_cover:water", "land_cover:wetland"})
    frame = _frame(grid)
    population = np.nan_to_num(_band(grid, "population"))
    existing = [f["geometry"] for f in inputs.features("osm.parks") if polygons_of(f.get("geometry") or {})]
    if not existing:
        raise MissingInputs("No existing park polygons could be compared.")
    park_index = PolygonIndex(existing, frame, PARK_ACCESS_M)
    try:
        protected = PolygonIndex([f["geometry"] for f in inputs.features("osm.protected_areas")
                                  if polygons_of(f.get("geometry") or {})], frame, PARK_ACCESS_M)
    except MissingInputs:
        protected = None
    roads = prior.get("roads", {})
    road_scene = roads.get("scene") or {}
    crossing = next(
        (_walking_nodes(line) for line, props in _lines(road_scene.get("features", {}).get("features", ()))
         if props.get("action") == "bridge_candidate"), None,
    )
    river = grid.bands.get("flood_river:in_zone", grid.bands.get("flood_river"))
    adjacency, cells, weight, flood_graphs = _walking_graph(grid, inputs.features("osm.roads"), river, crossing)
    if not adjacency:
        raise MissingInputs("No usable walking network was found in the road data.")
    if flood_graphs is not None:
        inputs.prior_receipts.update(roads.get("receipt_ids", ()))

    def anchor(i):
        y, x = divmod(i, grid.w)
        point = grid.center(i)
        return min(
            ((metres(*point, *node), node)
             for r in range(max(0, y - 1), min(grid.h, y + 2))
             for c in range(max(0, x - 1), min(grid.w, x + 2))
             for node in cells.get(r * grid.w + c, ()) if node in adjacency),
            default=(math.inf, None),
        )

    freed = set()
    for origin, target, amount in moves:
        population[origin] -= amount
        population[target] += amount
        freed.add(origin)
    boundary = inputs.boundary()
    valid = boundary_mask(boundary, grid.west, grid.north, grid.px, grid.px, grid.w, grid.h)
    for dx, dy in itertools.product((-0.499, 0.499), repeat=2):
        valid &= boundary_mask(boundary, grid.west + dx * grid.px, grid.north + dy * grid.px,
                               grid.px, grid.px, grid.w, grid.h)
    radius = max(1, math.ceil(PARK_ACCESS_M / (grid.cell_m * 0.75)))

    def count_within_walk(network, entry, entry_dist, nearby):
        if entry not in network or not nearby:
            return 0
        distances, _ = dijkstra(network, weight, [entry], limit=PARK_ACCESS_M - entry_dist,
                                targets={node for node, _, _, _ in nearby})
        return sum(amount for node, extra, amount, _ in nearby
                   if distances.get(node, math.inf) + entry_dist + extra <= PARK_ACCESS_M)

    def dry_access(cell, node):
        segment = _covered_river_segment(grid, river, [grid.center(cell), node])
        return segment is not None and segment["zmax"] == 0

    best_score = (0.0, 0.0)
    best = None
    gap_anchors = {}
    for i in sorted(freed):
        y, x = divmod(i, grid.w)
        if not valid[y, x] or population[i] > 0.01:
            continue
        lon, lat = grid.center(i)
        local = frame.xy(lon, lat)
        if protected and math.isfinite(protected.distance(*local, grid.cell_m)):
            continue
        water = cover.at("land_cover:water", lon, lat)
        wetland = cover.at("land_cover:wetland", lon, lat)
        if not math.isfinite(water + wetland) or water + wetland > 0.25:
            continue
        entry_dist, entry = anchor(i)
        if entry is None or entry_dist >= PARK_ACCESS_M:
            continue
        nearby = []
        for r in range(max(0, y - radius), min(grid.h, y + radius + 1)):
            for c in range(max(0, x - radius), min(grid.w, x + radius + 1)):
                j = r * grid.w + c
                if population[j] <= 0:
                    continue
                pt = grid.center(j)
                if metres(lon, lat, *pt) > PARK_ACCESS_M:
                    continue
                if j not in gap_anchors:
                    gap_anchors[j] = (
                        anchor(j) if not math.isfinite(park_index.distance(*frame.xy(*pt), PARK_ACCESS_M))
                        else (math.inf, None)
                    )
                extra, node = gap_anchors[j]
                if node is not None and extra + entry_dist <= PARK_ACCESS_M:
                    nearby.append((node, extra, population[j], j))
        if not nearby or sum(amount for _, _, amount, _ in nearby) < best_score[0]:
            continue
        served = count_within_walk(adjacency, entry, entry_dist, nearby)
        if served <= 0 or served < best_score[0]:
            continue
        flood_nearby = []
        if flood_graphs and dry_access(i, entry):
            flood_nearby = [stop for stop in nearby if dry_access(stop[3], stop[0])]
        # Keep ordinary walking coverage comparable and prefer flood continuity when daily coverage ties.
        flood_walk_open = count_within_walk(flood_graphs[0], entry, entry_dist, flood_nearby) if flood_nearby else 0
        score = served, flood_walk_open
        if score > best_score:
            best_score = score
            best = i, count_within_walk(flood_graphs[1], entry, entry_dist, flood_nearby) if flood_nearby else 0
    if best is None:
        raise MissingInputs("No freed land candidate improved modeled walking access to parks.")
    i, flood_walk_closed = best
    served, flood_walk_open = best_score
    outputs = {"residents_with_modeled_walk": round(served), "walk_limit_m": PARK_ACCESS_M,
               "walking_scope": "ordinary_network_only"}
    limitations = "Access includes straight-line links from cell centers to mapped roads. Hydraulic effects are untested."
    if flood_graphs and math.isfinite(river[i]):
        outputs.update(walking_scope="conditional_river_flood",
                       residents_with_modeled_flood_walk=round(flood_walk_open),
                       residents_with_modeled_flood_walk_without_crossing=round(flood_walk_closed))
        limitations += (" Flood walking uses covered cells and assumes the selected crossing stays open."
                        " Structural feasibility is untested.")
    else:
        limitations += " Flood-time walking requires flood coverage for the park site and a mapped, walkable crossing."
    if protected is None:
        limitations += " Protected-area coverage is unavailable."
    features = [_feature(_polygon(grid, i), "park_candidate", "Candidate park on freed land", **outputs)]
    return {"status": "limited",
            "reason": limitations,
            "scene": _scene("parks", "Find room for a neighborhood park",
                            "We propose a park on freed land where nearby residents can reach it on the walking network.", features),
            "outputs": outputs}


def _stress(inputs, prior):
    grid = inputs.raster("grid.hazards", set(COMPARED) | {"flood_river", "population", "hot_days"})
    river_name = "flood_river:in_zone" if grid.has("flood_river:in_zone") else "flood_river"
    band = _band(grid, river_name)
    baseline = _band(grid, "population")
    population = baseline.copy()
    housing = prior.get("housing", {})
    moves = housing.get("outputs", {}).get("moves", ())
    if moves:
        inputs.prior_receipts.update(housing.get("receipt_ids", ()))
    for a, b, count in moves:
        population[a] -= count
        population[b] += count
    compared = {}
    visible = []
    for name, control in ((river_name, "river"), ("flood_coast", "coast"),
                          ("wildfire:in_zone", "fire"), ("landslide:in_zone", None),
                          ("liquefaction:in_zone", None)):
        if grid.has(name) and np.isfinite(values := _band(grid, name)).any():
            exposed = values > 0
            compared[name] = {
                "before": round(float(np.nansum(baseline[exposed]))),
                "after": round(float(np.nansum(population[exposed]))),
                "residents_without_coverage": round(float(np.nansum(baseline[~np.isfinite(values)]))),
            }
            if control:
                visible.append(control)
    if grid.has("hot_days") and np.isfinite(_band(grid, "hot_days")).any():
        visible.append("heat")
    if not compared:
        raise MissingInputs("The stored grids contain no modeled worst-case coverage.")
    outputs: dict[str, Any] = {"exposure": compared, "scope": "stored_hazards"}
    for key, metric_keys in (
        ("roads", ("largest_component_before", "largest_component_with_crossing", "crossing_exposed_m")),
        ("parks", ("residents_with_modeled_walk", "residents_with_modeled_flood_walk",
                   "residents_with_modeled_flood_walk_without_crossing", "walk_limit_m", "walking_scope")),
    ):
        step = prior.get(key, {})
        metrics = {name: value for name, value in step.get("outputs", {}).items() if name in metric_keys}
        if metrics:
            outputs[key] = metrics
            inputs.prior_receipts.update(step.get("receipt_ids", ()))
    scope = " Structural feasibility and power reliability remain unassessed."
    if "roads" in outputs or "parks" in outputs:
        outputs["scope"] = "stored_hazards_and_supported_access"
        scope = " The replay reports available road continuity and park access estimates." + scope
    modelled = np.flatnonzero(np.isfinite(band))
    if not len(modelled):
        return {"status": "limited", "reason": "The river flood grid has no modeled coverage." + scope,
                "outputs": outputs}
    exposed = np.flatnonzero(np.isfinite(band) & (band > 0))
    if len(exposed):
        modelled = exposed
    else:
        return {"status": "completed", "reason": "The modeled river flood grid records zero exposure." + scope,
                "outputs": outputs}
    # Frame the modeled test on populated affected areas when possible.
    preview = sorted(modelled, key=lambda i: (-float(np.nan_to_num(population[i])), i))[:12]
    features = [_feature(_polygon(grid, i), "hazard_check", "Modeled river flood cell",
                         residents=round(float(np.nan_to_num(population[i]))), grid_resolution_m=grid.cell_m)
                for i in preview]
    return {"status": "limited",
            "reason": "Compared exposure within the stored hazard coverage and reported coverage gaps." + scope,
            "scene": _scene("stress_test", "Replay the modeled river flood",
                            "We replay the stored worst cases and compare modeled exposure with the baseline.",
                            features, on=visible),
            "outputs": outputs}


EVALUATORS = {
    "housing": _housing, "roads": _road_candidates, "transmission": _transmission,
    "parks": _parks, "stress_test": _stress,
}


def evaluate_step(source: DataSource, project_id: str, revision: int, key: str, *, prior: dict,
                  variant: str = "balanced") -> dict[str, Any]:
    """Evaluate one supported step on the worker's pinned source."""
    if isinstance(source, PostGISSource) and (
        getattr(source, "project_id", None) != project_id or getattr(source, "revision", None) != revision
    ):
        raise ValueError("Save the city evaluators require a pinned project revision")
    inputs = Inputs(source, project_id)
    if key not in EVALUATORS:
        return {"status": "skipped", "reason": "No evaluator is available for this step.", "receipt_ids": []}
    try:
        evaluate = EVALUATORS[key]
        result = evaluate(inputs, prior, variant=variant) if key in {"housing", "roads"} else evaluate(inputs, prior)
    except MissingInputs as exc:
        result = {"status": "skipped", "reason": str(exc)}
    receipts = sorted(inputs.receipts | inputs.prior_receipts)
    scene = result.get("scene")
    if scene and not inputs.receipts:
        del result["scene"]
        result.pop("changes", None)
        result["status"] = "limited"
        result["reason"] += " The inputs lack source receipts for a published scene."
    elif scene:
        scene["receipt_ids"] = receipts
        for collection in (scene["features"], result.get("changes", {"features": []})):
            for feature in collection["features"]:
                feature["properties"]["receipt_ids"] = receipts
    return {**result, "receipt_ids": receipts}
