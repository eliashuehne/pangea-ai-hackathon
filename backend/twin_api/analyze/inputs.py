"""The inputs and the result of the analyze stage."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class Input:
    """One file of a revision and its receipts (PangeAI call ids or open-data src_ ids)."""

    path: Path
    receipt_ids: list[str]
    # data_version of the PangeAI answer that produced the file, when known
    data_version: str | None = None
    # cell size in m of an export_grid file, from the toolkit payload when known
    cell_m: float | None = None


@dataclass
class AnalyzeInput:
    project_id: str
    name: str
    bbox: list[float]  # west, south, east, north
    grids: dict[str, Input]  # step key -> GeoTIFF: grid.hazards, grid.cover, grid.flood, grid.wildfire.N
    # layer key -> GeoJSON: PangeAI exports as published (osm.buildings, osm.roads, ...)
    # and open-data layers (osm.amenities, osm.parks, osm.transit_stops, osm.trees)
    features: dict[str, Input]
    check_numbers: list[dict[str, Any]] = field(default_factory=list)  # NumberEntry dicts from check_city


@dataclass
class AnalyzeResult:
    numbers: list[dict[str, Any]] = field(default_factory=list)  # NumberEntry dicts
    # (key, title, receipt_ids, GeoJSON path), as store.publish_revision takes feature_layers
    layers: list[tuple[str, str, list[str], Path]] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
