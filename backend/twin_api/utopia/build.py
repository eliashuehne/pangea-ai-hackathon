"""Utopia: the most livable version of a city from its stored revision, scored today and with the draft.

The draft changes three things on the grids of the revision:

1. Residents leave every counted hazard zone. The Save the city housing allocator
   (save_city.evaluate._housing) moves them to safe built cells with spare capacity.
2. The cells they leave entirely become parks (freed land).
3. Pocket parks of one grid cell go on built cells with at most POCKET_MAX_RESIDENTS residents in the
   population grid (offices, depots, yards and car parks hold few), no school, hospital, clinic, fire
   station or shelter, and no mapped park. They are placed one at a time where they give the most
   residents without a park a park within 300 m, until no cell adds MIN_GAIN residents or one park per
   RESIDENTS_PER_PARK residents is placed. Their few residents move to the nearest safe built cell.

A hazard band without a single value in the city (the coastal flood of an inland city) counts as not
modelled there: it is no zone, and the allocator does not treat the whole city as of unknown hazard.

Two scores, today and with the draft, each the mean of its parts in percent:

- livability: residents within 300 m in a straight line of a park of at least 0.5 ha (the WHO
  Regional Office for Europe 2017 proxy of analyze.green), green land cover as a share of the city
  area, residents within 1,200 m of a school and of a hospital (analyze.services), residents within
  500 m of a transit stop;
- resilience: for every counted hazard with a grid, the share of residents outside its zone, and the
  share of built surface outside every counted zone.

A part whose input is missing is left out and named in the limitations. Distances are straight lines
from the centre of a populated grid cell, so access is overstated against walking routes. The draft is
a model: it checks no ownership, soil, cost, jobs or construction.
"""

from __future__ import annotations

import heapq
import itertools
import math
from collections import Counter
from typing import Any

import numpy as np

from ..analyze.common import INF, PointIndex, PolygonIndex, feature_point, polygons_of
from ..grid import COMPARED
from ..network import M_LAT, M_LON
from ..plan.build import GREEN, rectangles
from ..save_city.evaluate import Inputs, MissingInputs, _band, _feature, _frame, _housing, _polygon, _scene
from ..systems.common import polygon_area_m2
from ..workflow.tiling import boundary_mask

PARK_M = 300.0
PARK_MIN_M2 = 5_000.0
SERVICE_M = 1_200.0
TRANSIT_M = 500.0
MIN_GAIN = 150.0
RESIDENTS_PER_PARK = 1_500
POCKET_MAX_RESIDENTS = 10.0
KEEP = {"hospital", "clinic", "school", "kindergarten", "fire_station", "shelter", "doctors"}
ZONE_TITLES = {
    "flood_river:in_zone": "river flood", "flood_coast": "coastal flood", "liquefaction:in_zone": "liquefaction",
    "landslide:in_zone": "landslide", "wildfire:in_zone": "wildfire",
}
PAD_M = 450.0


class _Inputs(Inputs):
    """Inputs that fill a counted hazard band without any value with zeros, and remember it."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.unmodelled: set[str] = set()

    def raster(self, key, bands):
        grid = super().raster(key, bands)
        if key == "grid.hazards":
            for name in COMPARED:
                band = grid.bands.get(name)
                if band is not None and not np.isfinite(np.asarray(band, dtype=float)).any():
                    grid.bands[name] = np.zeros(len(band))
                    self.unmodelled.add(name)
        return grid


def _receipts_of(source, project: str, key: str) -> list[str]:
    for meta in source.list_layers(project) or []:
        if meta.key == key:
            return list(meta.receipt_ids)
    return []


def _share(weights: np.ndarray, mask: np.ndarray) -> float:
    total = float(weights.sum())
    return float(weights[mask].sum()) / total if total > 0 else 0.0


def _pct(value: float) -> float:
    return round(100.0 * value, 1)


def _bbox(points: list[tuple[float, float]], pad_m: float) -> list[float]:
    lons = [p[0] for p in points]
    lats = [p[1] for p in points]
    lat0 = math.radians(sum(lats) / len(lats))
    dlon = pad_m / (M_LON * max(0.2, math.cos(lat0)))
    dlat = pad_m / M_LAT
    return [min(lons) - dlon, min(lats) - dlat, max(lons) + dlon, max(lats) + dlat]


def _boundary_bbox(boundary: dict) -> list[float]:
    points = [tuple(p[:2]) for polygon in polygons_of(boundary) for ring in polygon for p in ring]
    return _bbox(points, 0.0)


def _cells_geometry(grid, cells: set[int]) -> dict:
    polygons = []
    for left, top, right, bottom in rectangles(set(cells), grid.w):
        west, _, _, north = grid.bounds(top * grid.w + left)
        _, south, east, _ = grid.bounds(bottom * grid.w + right)
        polygons.append([[[west, south], [east, south], [east, north], [west, north], [west, south]]])
    return {"type": "MultiPolygon", "coordinates": polygons}


def build_utopia(source, project_id: str) -> dict[str, Any]:
    """The utopia draft of a project's current revision, with both scores today and after."""
    inputs = _Inputs(source, project_id)
    limitations: list[str] = []
    grid = inputs.raster("grid.hazards", set(COMPARED) | {"population", "built_surface", "quake_pga"})
    if not grid.has("population"):
        raise MissingInputs("The baseline has no population band.")
    frame = _frame(grid)
    boundary = inputs.boundary()
    inside = boundary_mask(boundary, grid.west, grid.north, grid.px, grid.px, grid.w, grid.h).ravel()
    interior = inside.copy()
    for dx, dy in itertools.product((-0.499, 0.499), repeat=2):
        interior &= boundary_mask(boundary, grid.west + dx * grid.px, grid.north + dy * grid.px,
                                  grid.px, grid.px, grid.w, grid.h).ravel()
    pop = np.nan_to_num(_band(grid, "population"))
    pop[pop < 0] = 0
    built = np.nan_to_num(_band(grid, "built_surface")) if grid.has("built_surface") else np.zeros(grid.n)
    base_receipts = set(grid.input.receipt_ids) | set(_receipts_of(source, project_id, "boundary"))

    # Counted zones, with the liquefaction rule of the housing allocator.
    zones: dict[str, np.ndarray] = {}
    for name in COMPARED:
        if not grid.has(name) or name in inputs.unmodelled:
            continue
        values = _band(grid, name)
        if name == "liquefaction:in_zone" and grid.has("quake_pga"):
            quake = _band(grid, "quake_pga")
            values = np.where(~np.isfinite(values) & (quake < 0.1), 0, values)
        if np.isfinite(values).any():
            zones[name] = np.nan_to_num(values) > 0
    exposed = np.zeros(grid.n, dtype=bool)
    for mask in zones.values():
        exposed |= mask

    # 1. Residents out of every counted zone.
    moves: list[list[float]] = []
    housing_receipts: set[str] = set()
    try:
        housing = _housing(inputs, {})
        moves = [m for m in housing["outputs"].get("moves", []) if inside[int(m[0])]]
        housing_receipts = set(inputs.receipts)
        if housing["outputs"].get("unplaced_residents", 0) > 0.5:
            limitations.append(f"{housing['outputs']['unplaced_residents']:,.0f} residents in zones found no safe "
                               "cell with spare capacity and stay where they are.")
    except MissingInputs as exc:
        limitations.append(f"Residents stay in place: {exc}")
    after = pop.copy()
    departures: Counter[int] = Counter()
    arrivals: set[int] = set()
    for origin, target, amount in moves:
        origin, target = int(origin), int(target)
        after[origin] -= amount
        after[target] += amount
        departures[origin] += amount
        arrivals.add(target)
    after = np.maximum(after, 0)
    freed = {i for i in departures if after[i] <= 0.5}

    # Parks today: osm.parks polygons of at least 0.5 ha.
    park_index = None
    try:
        parks_today = [f["geometry"] for f in inputs.features("osm.parks") if polygons_of(f.get("geometry") or {})]
        big = [g for g in parks_today if polygon_area_m2(g) >= PARK_MIN_M2]
        park_index = PolygonIndex(big, frame, PARK_M) if big else None
        park_receipts = set(_receipts_of(source, project_id, "osm.parks"))
    except MissingInputs as exc:
        limitations.append(str(exc))
        park_receipts = None
    xy = {}

    def local(i: int) -> tuple[float, float]:
        if i not in xy:
            xy[i] = frame.xy(*grid.center(i))
        return xy[i]

    near: dict[int, float] = {}

    def park_distance(i: int) -> float:
        if i not in near:
            near[i] = park_index.distance(*local(i), PARK_M) if park_index is not None else INF
        return near[i]

    lat = math.radians(grid.north - grid.px * grid.h / 2)
    kx, ky = grid.px * M_LON * math.cos(lat), grid.px * M_LAT
    rx, ry = math.ceil((PARK_M + kx / 2) / kx), math.ceil((PARK_M + ky / 2) / ky)

    def reach(i: int):
        """Cells whose centre lies within PARK_M of the square of cell i."""
        y0, x0 = divmod(i, grid.w)
        for r in range(max(0, y0 - ry), min(grid.h, y0 + ry + 1)):
            dy = max(abs(r - y0) * ky - ky / 2, 0.0)
            for c in range(max(0, x0 - rx), min(grid.w, x0 + rx + 1)):
                dx = max(abs(c - x0) * kx - kx / 2, 0.0)
                if dx * dx + dy * dy <= PARK_M * PARK_M:
                    yield r * grid.w + c

    # Cells that must not become a park: services, receiving cells, mapped parks, water.
    keep: set[int] = set()
    amenity_points: dict[str, list[tuple[float, float]]] = {"school": [], "hospital": []}
    try:
        for f in inputs.features("osm.amenities"):
            category = (f.get("properties") or {}).get("category")
            point = feature_point(f)
            if not point:
                continue
            if category in KEEP:
                cell = grid.cell_of(*point)
                if cell is not None:
                    keep.add(cell)
            if category in amenity_points:
                amenity_points[category].append(frame.xy(*point))
        amenity_receipts = set(_receipts_of(source, project_id, "osm.amenities"))
    except MissingInputs as exc:
        limitations.append(str(exc))
        amenity_receipts = None
    cover = None
    try:
        cover = inputs.raster("grid.cover", {"land_cover:built-up", "land_cover:water", "land_cover:wetland"}
                              | {"land_cover:" + name for name in GREEN})
    except MissingInputs as exc:
        limitations.append(str(exc))

    def cover_cell(i: int) -> int | None:
        if cover is None:
            return None
        if (cover.w, cover.h, cover.px, cover.north, cover.west) == (grid.w, grid.h, grid.px, grid.north, grid.west):
            return i
        return cover.cell_of(*grid.center(i))

    def cover_value(name: str, i: int) -> float:
        j = cover_cell(i)
        if j is None or not cover.has(name):
            return math.nan
        return float(cover.bands[name][j])

    # Without mapped parks, a cell with at least half green land cover counts as a park (as plan.green_access).
    green_cells: set[int] | None = None
    near_green: set[int] = set()
    park_label = "Residents within 300 m of a park of at least 0.5 ha"
    park_word = "a park"
    if park_receipts is None and cover is not None:
        green_cells = set()
        for i in map(int, np.flatnonzero(inside)):
            share = np.nansum([cover_value("land_cover:" + name, i) for name in GREEN])
            if share >= 0.5:
                green_cells.add(i)
        for i in green_cells:
            near_green.update(reach(i))
        park_receipts = set(cover.input.receipt_ids)
        park_label = "Residents within 300 m of green land cover of at least 0.5 ha"
        park_word = "green space"
        limitations.append("Without mapped parks, a grid cell with at least half green land cover counts as a park.")

    def has_park(j: int) -> bool:
        return j in near_green if green_cells is not None else park_distance(j) < INF

    def is_park(i: int) -> bool:
        return i in green_cells if green_cells is not None else (park_index is not None and park_distance(i) == 0.0)

    candidates = []
    for i in map(int, np.flatnonzero(interior & (pop <= POCKET_MAX_RESIDENTS) & (built > 0) & ~exposed)):
        if park_receipts is None:
            break
        if i in keep or i in arrivals or i in freed or after[i] > POCKET_MAX_RESIDENTS:
            continue
        if is_park(i):
            continue
        if cover is not None:
            built_up = cover_value("land_cover:built-up", i)
            wet = np.nansum([cover_value("land_cover:water", i), cover_value("land_cover:wetland", i)])
            if not (built_up >= 0.3) or wet > 0.25:
                continue
        candidates.append(i)

    # 2 and 3. Parks on freed land, then pocket parks where they serve the most residents without one.
    covered: set[int] = set()
    for i in freed:
        covered.update(reach(i))
    populated_after = [int(j) for j in np.flatnonzero(inside & (after > 0))]
    deficit = {j: float(after[j]) for j in populated_after if not has_park(j) and j not in covered}

    def gain(i: int) -> float:
        return sum(deficit.get(j, 0.0) for j in reach(i))

    heap = [(-g, i) for i in candidates if (g := gain(i)) >= MIN_GAIN]
    heapq.heapify(heap)
    pocket: list[tuple[int, float]] = []
    max_parks = max(1, round(float(np.where(inside, pop, 0.0).sum()) / RESIDENTS_PER_PARK))
    while heap and len(pocket) < max_parks:
        negative, i = heapq.heappop(heap)
        g = gain(i)
        if g < -negative - 1e-6:
            if g >= MIN_GAIN:
                heapq.heappush(heap, (-g, i))
            continue
        pocket.append((i, g))
        for j in reach(i):
            deficit.pop(j, None)
            covered.add(j)
    new_parks = {i for i, _ in pocket}
    park_cells = new_parks | freed

    # The few residents of a pocket park move to the nearest safe built cell that keeps its homes.
    park_moves = []
    for i in sorted(new_parks):
        residents = float(after[i])
        if residents <= 0:
            continue
        y0, x0 = divmod(i, grid.w)
        best = None
        for radius in range(1, 6):
            ring = [r * grid.w + c for r in range(max(0, y0 - radius), min(grid.h, y0 + radius + 1))
                    for c in range(max(0, x0 - radius), min(grid.w, x0 + radius + 1))
                    if max(abs(r - y0), abs(c - x0)) == radius]
            homes = [j for j in ring if inside[j] and not exposed[j] and j not in park_cells and after[j] > 0
                     and built[j] > 0]
            if homes:
                best = min(homes, key=lambda j: (after[j], j))
                break
        if best is None:
            continue
        after[i] -= residents
        after[best] += residents
        park_moves.append((i, best, residents))

    # Scores.
    pop_in = np.where(inside, pop, 0.0)
    after_in = np.where(inside, after, 0.0)
    cells = range(grid.n)
    livability: list[dict[str, Any]] = []
    resilience: list[dict[str, Any]] = []
    shared = base_receipts | housing_receipts

    def part(into, key, label, today, utopia, receipts):
        into.append({"key": key, "label": label, "today": _pct(today), "utopia": _pct(utopia),
                     "receipt_ids": sorted(receipts)})

    if park_receipts is not None:
        has_today = np.array([pop_in[i] > 0 and has_park(i) for i in cells])
        has_after = np.array([after_in[i] > 0 and (has_park(i) or i in covered) for i in cells])
        part(livability, "park_300m", park_label,
             _share(pop_in, has_today), _share(after_in, has_after), shared | park_receipts)
    if cover is not None:
        cover_inside = boundary_mask(boundary, cover.west, cover.north, cover.px, cover.px, cover.w, cover.h).ravel()
        areas = np.repeat([cover.cell_area(r * cover.w) for r in range(cover.h)], cover.w)
        green = np.zeros(cover.n)
        for name in GREEN:
            band = "land_cover:" + name
            if cover.has(band):
                green += np.nan_to_num(cover.bands[band])
        green = np.clip(green, 0, 1)
        green_after = green.copy()
        for i in park_cells:
            j = cover_cell(i)
            if j is not None:
                green_after[j] = 1.0
        weights = np.where(cover_inside, areas, 0.0)
        total_area = float(weights.sum())
        if total_area > 0:
            part(livability, "green_cover", "Green land cover as a share of the city area",
                 float((green * weights).sum()) / total_area, float((green_after * weights).sum()) / total_area,
                 shared | set(cover.input.receipt_ids))
    if amenity_receipts is not None:
        for category, label in (("school", "Residents within 1,200 m of a school"),
                                ("hospital", "Residents within 1,200 m of a hospital")):
            points = amenity_points[category]
            if not points:
                limitations.append(f"osm.amenities has no {category}; that part is left out.")
                continue
            index = PointIndex(points, SERVICE_M)
            reached = np.array([index.nearest(*local(i), SERVICE_M) < INF if (pop_in[i] > 0 or after_in[i] > 0)
                                else False for i in cells])
            part(livability, f"{category}_1200m", label, _share(pop_in, reached), _share(after_in, reached),
                 shared | amenity_receipts)
    try:
        stops = [frame.xy(*p) for f in inputs.features("osm.transit_stops") if (p := feature_point(f))]
        if stops:
            index = PointIndex(stops, TRANSIT_M)
            reached = np.array([index.nearest(*local(i), TRANSIT_M) < INF if (pop_in[i] > 0 or after_in[i] > 0)
                                else False for i in cells])
            part(livability, "transit_500m", "Residents within 500 m of a transit stop",
                 _share(pop_in, reached), _share(after_in, reached),
                 shared | set(_receipts_of(source, project_id, "osm.transit_stops")))
    except MissingInputs as exc:
        limitations.append(str(exc))

    for name, mask in zones.items():
        title = ZONE_TITLES.get(name, name)
        part(resilience, f"outside_{name.split(':')[0]}", f"Residents outside the {title} zone",
             _share(pop_in, ~mask), _share(after_in, ~mask), shared)
    built_in = np.where(inside, built, 0.0)
    built_after = built_in.copy()
    for i in park_cells:
        built_after[i] = 0.0
    if built_in.sum() > 0 and zones:
        part(resilience, "built_outside_zones", "Built surface outside every counted zone",
             _share(built_in, ~exposed), _share(built_after, ~exposed), shared)

    def score(parts):
        if not parts:
            return {"today": None, "utopia": None, "parts": []}
        return {"today": round(sum(p["today"] for p in parts) / len(parts), 1),
                "utopia": round(sum(p["utopia"] for p in parts) / len(parts), 1), "parts": parts}

    scores = {"livability": score(livability), "resilience": score(resilience)}
    receipts = sorted(inputs.receipts | base_receipts)
    # The view of the whole city frames where people live: a boundary can hold far islands (San Francisco).
    homes = [grid.center(int(i)) for i in np.flatnonzero(inside & (pop > 0))]
    if homes:
        lons, lats = np.array([h[0] for h in homes]), np.array([h[1] for h in homes])
        lo_lon, hi_lon = np.percentile(lons, [0.5, 99.5])
        lo_lat, hi_lat = np.percentile(lats, [0.5, 99.5])
        city_box = _bbox([(float(lo_lon), float(lo_lat)), (float(hi_lon), float(hi_lat))], 300.0)
    else:
        city_box = _boundary_bbox(boundary)
    area_ha = lambda cells_: round(sum(grid.cell_area(i) for i in cells_) / 10_000, 1)  # noqa: E731
    outputs = {
        "residents_today": round(float(pop_in.sum())), "residents_utopia": round(float(after_in.sum())),
        "residents_moved": round(sum(departures.values())), "pocket_parks": len(new_parks),
        "pocket_park_residents_moved": round(sum(m[2] for m in park_moves)),
        "pocket_park_area_ha": area_ha(new_parks), "freed_parks": len(freed), "freed_park_area_ha": area_ha(freed),
        "residents_gaining_park": round(sum(g for _, g in pocket)), "grid_resolution_m": grid.cell_m,
    }

    # The flight: one park, one move, all parks from above, then today and the draft at the same view.
    scenes: list[dict[str, Any]] = []
    shown: set[int] = set()
    if pocket:
        best, served = pocket[0]
        shown.add(best)
        lon, lat_ = grid.center(best)
        scenes.append(_scene(
            "utopia-park", "A park where none was in reach",
            f"A park on built land without residents gives {served:,.0f} residents {park_word} within 300 m.",
            [_feature(_polygon(grid, best), "park_candidate", "Pocket park", residents_with_modeled_walk=round(served),
                      walk_limit_m=round(PARK_M), grid_resolution_m=grid.cell_m)]))
        scenes[-1]["bbox"] = _bbox([(lon, lat_)], PAD_M)
    if moves:
        # The block with the most departures, and where its residents go.
        origin = max(departures, key=lambda i: (departures[i], -i))
        amount = departures[origin]
        targets = sorted(((t, a) for o, t, a in moves if int(o) == origin), key=lambda m: -m[1])[:6]
        in_zones = [ZONE_TITLES.get(name, name) for name, mask in zones.items() if mask[origin]]
        zone_text = " and ".join(in_zones) if in_zones else "hazard"
        a = grid.center(origin)
        features = [_feature(_polygon(grid, origin), "move_from", "Departure block", residents=round(amount))]
        ends = [a]
        nearest = math.inf
        for target, moved in targets:
            b = grid.center(int(target))
            distance = math.hypot((a[0] - b[0]) * kx / grid.px, (a[1] - b[1]) * ky / grid.px)
            nearest = min(nearest, distance)
            ends.append(b)
            features += [
                _feature(_polygon(grid, int(target)), "receive", "Receiving block", residents=round(moved)),
                _feature({"type": "LineString", "coordinates": [list(a), list(b)]}, "relocation", "Move",
                         residents=round(moved), distance_m=round(distance)),
            ]
        if origin in freed:
            shown.add(origin)
            features.append(_feature(_polygon(grid, origin), "park_freed", "Park on freed land"))
        where = (f"for a block {nearest / 1000:.1f} km away" if len(targets) == 1 else
                 f"for {len(targets)} safe blocks, the nearest {nearest / 1000:.1f} km away")
        scenes.append(_scene(
            "utopia-move", "Out of the zone, into a safe district",
            f"{amount:,.0f} residents leave the {zone_text} zone {where}. The block they leave becomes a park.",
            features))
        scenes[-1]["bbox"] = _bbox(ends, PAD_M)
    rest_new, rest_freed = new_parks - shown, freed - shown
    if rest_new or rest_freed:
        features = []
        if rest_new:
            features.append(_feature(_cells_geometry(grid, rest_new), "park_candidate", "Pocket parks",
                                     parks=len(rest_new)))
        if rest_freed:
            features.append(_feature(_cells_geometry(grid, rest_freed), "park_freed", "Parks on freed land",
                                     parks=len(rest_freed)))
        park_part = next((p for p in livability if p["key"] == "park_300m"), None)
        tail = (f" {park_part['utopia']:.0f} % of residents have {park_word} within 300 m, against "
                f"{park_part['today']:.0f} % today." if park_part else "")
        scenes.append(_scene(
            "utopia-parks", "Every new park from above",
            f"{len(new_parks)} pocket parks and {len(freed)} parks on freed land.{tail}", features))
        scenes[-1]["bbox"] = city_box
    if scenes and scores["livability"]["today"] is not None and scores["resilience"]["today"] is not None:
        live, safe = scores["livability"], scores["resilience"]
        empty = {"type": "FeatureCollection", "features": []}
        scenes.append({"id": "utopia-today", "title": "Today", "bbox": city_box, "features": empty, "on": [],
                       "mode": "today",
                       "caption": f"Today: livability {live['today']:.0f} and resilience {safe['today']:.0f} of 100."})
        every_park = []
        if new_parks:
            every_park.append(_feature(_cells_geometry(grid, new_parks), "park_candidate", "Pocket parks",
                                       parks=len(new_parks)))
        if freed:
            every_park.append(_feature(_cells_geometry(grid, freed), "park_freed", "Parks on freed land",
                                       parks=len(freed)))
        scenes.append({"id": "utopia-after", "title": "With the utopia draft", "bbox": city_box,
                       "features": {"type": "FeatureCollection", "features": every_park}, "on": [], "mode": "plan",
                       "caption": f"With the utopia draft: livability {live['utopia']:.0f} and resilience "
                                  f"{safe['utopia']:.0f} of 100."})
    for scene in scenes:
        scene["receipt_ids"] = receipts
        for feature in scene["features"]["features"]:
            feature["properties"]["receipt_ids"] = receipts
    flight = {"utopia-parks": {"duration_s": 10.0}, "utopia-today": {"duration_s": 5.0, "in": "dissolve", "in_s": 1.2},
              "utopia-after": {"duration_s": 12.0, "in": "wipe", "in_s": 4.0, "reveal_s": 0.0}}
    for name in sorted(inputs.unmodelled):
        limitations.append(f"The {ZONE_TITLES.get(name, name)} grid has no value in this city; it counts as no zone.")
    limitations.append("Distances are straight lines from cell centres; walking routes are longer.")
    limitations.append("The draft checks no ownership, soil, cost, jobs or construction of the parks and moves.")
    return {"project_id": project_id, "livability": scores["livability"], "resilience": scores["resilience"],
            "outputs": outputs, "scenes": scenes, "flight": flight, "receipt_ids": receipts,
            "limitations": limitations}
