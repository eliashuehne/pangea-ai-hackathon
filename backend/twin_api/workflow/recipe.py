"""Which PangeAI calls a city import makes.

The calls are the ones the team made for Valencia (see data/calllog.jsonl), with the
boundary reference swapped in, so the 3D twin's city build (twin_api.city) finds the
same inputs for every city. Standard library only.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

HAZARD_GRID = ["population", "built_surface", "flood_river", "flood_coast", "liquefaction",
               "landslide", "wildfire", "quake_pga", "hot_days"]
COVER_GRID = ["land_cover", "elevation", "slope", "solar_pvout", "wind_power_100m",
              "cooling_degree_days", "greenness", "tree_height", "biomass", "water_occurrence"]
FLOOD_GRID = ["flood_coast", "flood_river", "elevation"]
FEATURE_KINDS = ["buildings", "roads", "waterways", "railways", "power_lines", "substations",
                 "protected_areas"]
FEATURE_TITLES = {
    "buildings": "Buildings",
    "roads": "Roads and paths",
    "waterways": "Rivers and canals",
    "railways": "Railways",
    "power_lines": "Power lines",
    "substations": "Substations",
    "protected_areas": "Protected areas",
}
# The toolkit served 20 m wildfire grids of about 222 km2 per call for Valencia.
WILDFIRE_TILE_KM2 = 220.0
WILDFIRE_CELL_M = 20
# Bboxes much wider than the boundary (Karachi) would need tens of 20 m tiles; coarser
# cells keep the tile count and the cells per tile within the toolkit's limits.
MAX_WILDFIRE_TILES = 8


def wildfire_cell_m(bbox: list[float]) -> int:
    """The smallest multiple of 10 m, at least WILDFIRE_CELL_M, whose tiles fit MAX_WILDFIRE_TILES."""
    c = WILDFIRE_CELL_M
    while math.ceil(bbox_km2(bbox) / (WILDFIRE_TILE_KM2 * (c / WILDFIRE_CELL_M) ** 2)) > MAX_WILDFIRE_TILES:
        c += 10
    return c

# export_grid refuses oversized grids; the message reports the limits so a retry can pick a cell size.
_TOO_BIG = re.compile(
    r"([\d,]+)\s*x\s*([\d,]+)\s*cells with\s*([\d,]+)\s*bands?"
    r".*?over\s*([\d,]+)\s*cells?\s*or\s*([\d,]+)\s*across bands")
# Coarser cells above this size make the grid useless, so the refusal stands.
_CELL_M_MAX = 50_000


def coarser_cell_m(cell_m: int, message: str | None) -> int | None:
    """The smallest multiple of 50 above cell_m that fits the refusal's limits, or None."""
    if not message:
        return None
    match = _TOO_BIG.search(message)
    if not match:
        return None
    w, h, bands, max_cells, max_total = (int(g.replace(",", "")) for g in match.groups())
    new = cell_m - cell_m % 50 + 50
    while new <= _CELL_M_MAX:
        cells = math.ceil(w * cell_m / new) * math.ceil(h * cell_m / new)
        if cells <= max_cells and cells * bands <= max_total:
            return new
        new += 50
    return None


@dataclass(frozen=True)
class Step:
    key: str
    title: str
    tool: str
    args: dict[str, Any]
    # A failed required step fails the import; others are reported and skipped.
    required: bool = False


def bbox_km2(bbox: list[float]) -> float:
    west, south, east, north = bbox
    lat = math.radians((south + north) / 2)
    return abs(east - west) * 111.32 * math.cos(lat) * abs(north - south) * 110.574


def wildfire_tiles(bbox: list[float], tile_km2: float = WILDFIRE_TILE_KM2) -> list[list[float]]:
    """Split the bbox into horizontal bands of at most tile_km2 each, south to north."""
    west, south, east, north = bbox
    count = max(1, math.ceil(bbox_km2(bbox) / tile_km2))
    step = (north - south) / count
    return [[round(west, 5), round(south + i * step, 5), round(east, 5), round(south + (i + 1) * step, 5)]
            for i in range(count)]


# find_scenes looks for the clearest Sentinel-2 scene of the last six months.
SCENE_WINDOW_DAYS = 183


def scene_args(bbox: list[float], today: date) -> dict[str, Any]:
    """find_scenes arguments: the bbox centre and the last six months up to today."""
    west, south, east, north = bbox
    return {
        "point": [round((west + east) / 2, 4), round((south + north) / 2, 4)],
        "start": (today - timedelta(days=SCENE_WINDOW_DAYS)).isoformat(),
        "end": today.isoformat(),
    }


def import_steps(boundary_ref: str, bbox: list[float], today: date | None = None) -> list[Step]:
    """The PangeAI calls of an import. list_layers comes first: the open-data stage
    (workflow.pipeline) only fetches what it reports unavailable."""
    area = {"shapes_ref": boundary_ref}
    steps = [
        Step("list_layers", "PangeAI layer catalogue", "list_layers", {}),
        Step("grid.hazards", "Hazard, population and built-surface grid (100 m)", "export_grid",
             {"area": area, "layers": HAZARD_GRID, "cell_m": 100}, required=True),
        Step("grid.cover", "Land cover, terrain and climate grid (100 m)", "export_grid",
             {"area": area, "layers": COVER_GRID, "cell_m": 100}),
        Step("grid.flood", "Flood depth and elevation grid (50 m)", "export_grid",
             {"area": area, "layers": FLOOD_GRID, "cell_m": 50}),
        Step("grid.building_height", "Building height grid (100 m)", "export_grid",
             {"area": area, "layers": ["building_height_100m"], "cell_m": 100}),
    ]
    cell = wildfire_cell_m(bbox)
    tiles = wildfire_tiles(bbox, WILDFIRE_TILE_KM2 * (cell / WILDFIRE_CELL_M) ** 2)
    for i, tile in enumerate(tiles):
        steps.append(Step(f"grid.wildfire.{i + 1}",
                          f"Wildfire and land cover grid ({cell} m), part {i + 1} of {len(tiles)}",
                          "export_grid", {"area": {"bbox": tile}, "layers": ["land_cover", "wildfire"],
                                          "cell_m": cell}))
    for kind in FEATURE_KINDS:
        steps.append(Step(f"features.{kind}", FEATURE_TITLES[kind], "export_features",
                          {"area": area, "kind": kind}, required=kind == "buildings"))
    steps.append(Step("find_scenes", "Sentinel-2 scene for the aerial image", "find_scenes",
                      scene_args(bbox, today or date.today())))
    return steps
