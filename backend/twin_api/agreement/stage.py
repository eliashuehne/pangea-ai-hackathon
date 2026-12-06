"""The import stage: one Comparison per pair whose sources are both present.

A pair missing a source (no LiDAR inbox, a failed LiDAR import) is skipped
silently; a method that raises adds one ``Agreement <key>: <error>`` line to
Extras.skipped and never fails the import.
"""

from __future__ import annotations

from pathlib import Path

from .methods import geotiff_band, grid_gap, lidar_grid
from .models import ComparedSource, Comparison, Spot
from .pairs import PAIRS, Pair


def _source(pair: Pair, index: int, pangeai_grids: dict[str, tuple[Path, list[str]]],
            city_grids: list[dict]):
    """The (Grid, ComparedSource) of one side of a pair, or None when absent."""
    ref = pair.sources[index]
    if ref.export:
        found = pangeai_grids.get(ref.export)
        if not found:
            return None
        path, call_ids = found
        grid = geotiff_band(path, ref.band)
        return grid, ComparedSource(label=ref.label, kind=ref.kind, role=ref.role,
                                    resolution=ref.resolution, call_ids=list(call_ids))
    if ref.city_grid:
        entry = next((g for g in city_grids if g.get("key") == ref.city_grid
                      and g.get("receipt_ids") and all(r.startswith("src_") for r in g["receipt_ids"])),
                     None)
        if entry is None:
            return None
        grid = lidar_grid(entry)
        resolution = ref.resolution or f"{grid.step_x:g} m cells"
        return grid, ComparedSource(label=ref.label, kind=ref.kind, role=ref.role,
                                    resolution=resolution, call_ids=list(entry["receipt_ids"]))
    raise ValueError(f"source {index} of {pair.key} names neither an export nor a city grid")


def compare_revision(*, pangeai_grids: dict[str, tuple[Path, list[str]]], city_grids: list[dict],
                     frame_origin: dict | None, pairs: list[Pair] = PAIRS
                     ) -> tuple[list[Comparison], list[str]]:
    """Every pair whose two sources are present, and a skip line per failed pair."""
    comparisons: list[Comparison] = []
    skipped: list[str] = []
    for pair in pairs:
        try:
            first = _source(pair, 0, pangeai_grids, city_grids)
            second = _source(pair, 1, pangeai_grids, city_grids)
            if first is None or second is None:
                continue
            grid_a, source_a = first
            grid_b, source_b = second
            verdict, metrics, worst, note = grid_gap(
                grid_a, grid_b, frame_origin=frame_origin, tolerance=pair.tolerance,
                agree_share=pair.agree_share, partial_share=pair.partial_share)
        except Exception as exc:  # noqa: BLE001 - a failed comparison never fails the import
            skipped.append(f"Agreement {pair.key}: {type(exc).__name__}: {exc}")
            continue
        comparisons.append(Comparison(
            key=pair.key, item=pair.item, quantity=pair.quantity, unit=pair.unit,
            method=pair.method, sources=[source_a, source_b], tolerance=pair.tolerance,
            tolerance_note=pair.tolerance_note, verdict=verdict, metrics=metrics,
            worst=[Spot(lon=lon, lat=lat, values=[va, vb], gap=g) for lon, lat, va, vb, g in worst],
            note=note,
            receipt_ids=sorted(set(source_a.call_ids) | set(source_b.call_ids)),
        ))
    return comparisons, skipped
