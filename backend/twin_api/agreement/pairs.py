"""The defined source pairs. Adding a pair is one new ``Pair`` line."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SourceRef:
    """Where the stage finds one source's data, and how the page names it."""

    label: str
    kind: str               # pangeai, lidar, open_data, osm
    role: str               # used (what the twin shows) or compared
    resolution: str | None = None
    export: str | None = None    # export step key such as "grid.flood"
    band: str | None = None      # band of the export GeoTIFF
    city_grid: str | None = None # entry key of the city "grids" part


@dataclass(frozen=True)
class Pair:
    key: str             # unique per project revision
    item: str            # inventory item key in inventory.CATALOGUE
    quantity: str
    unit: str
    method: str          # "grid_gap", later "count_ratio", "feature_match"
    sources: tuple[SourceRef, SourceRef]
    tolerance: float     # agreement threshold in the quantity's unit
    tolerance_note: str  # why this tolerance
    agree_share: float = 0.9    # share within tolerance for "agree"
    partial_share: float = 0.7  # share within tolerance for "partial"


PAIRS: list[Pair] = [
    Pair(
        key="elevation.pangeai_lidar",
        item="elevation",
        quantity="Ground elevation in metres above sea level",
        unit="m",
        method="grid_gap",
        sources=(
            SourceRef(label="PangeAI export_grid elevation (50 m)", kind="pangeai", role="compared",
                      resolution="50 m cells", export="grid.flood", band="elevation"),
            SourceRef(label="PNOA LiDAR terrain (CNIG)", kind="lidar", role="used",
                      city_grid="elevation"),
        ),
        tolerance=2.0,
        tolerance_note=("PNOA LiDAR heights are accurate to about 0.15 m; a 50 m global elevation "
                        "model is expected within a few metres on flat ground, so a gap over 2 m "
                        "in a 50 m cell is more than model noise."),
    ),
]
