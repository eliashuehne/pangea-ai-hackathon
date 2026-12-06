"""Which PangeAI calls a city import makes.

The calls are the ones the team made for Valencia (see data/calllog.jsonl), with the
boundary reference swapped in, so the 3D twin's city build (twin_api.city) finds the
same inputs for every city. Standard library only.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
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


def import_steps(boundary_ref: str, bbox: list[float]) -> list[Step]:
    area = {"shapes_ref": boundary_ref}
    steps = [
        Step("grid.hazards", "Hazard, population and built-surface grid (100 m)", "export_grid",
             {"area": area, "layers": HAZARD_GRID, "cell_m": 100}, required=True),
        Step("grid.cover", "Land cover, terrain and climate grid (100 m)", "export_grid",
             {"area": area, "layers": COVER_GRID, "cell_m": 100}),
        Step("grid.flood", "Flood depth and elevation grid (50 m)", "export_grid",
             {"area": area, "layers": FLOOD_GRID, "cell_m": 50}),
        Step("grid.building_height", "Building height grid (100 m)", "export_grid",
             {"area": area, "layers": ["building_height_100m"], "cell_m": 100}),
    ]
    tiles = wildfire_tiles(bbox)
    for i, tile in enumerate(tiles):
        steps.append(Step(f"grid.wildfire.{i + 1}", f"Wildfire and land cover grid (20 m), part {i + 1} of {len(tiles)}",
                          "export_grid", {"area": {"bbox": tile}, "layers": ["land_cover", "wildfire"], "cell_m": 20}))
    for kind in FEATURE_KINDS:
        steps.append(Step(f"features.{kind}", FEATURE_TITLES[kind], "export_features",
                          {"area": area, "kind": kind}, required=kind == "buildings"))
    return steps
