"""The comparison payload: one shape for every kind of data."""

from __future__ import annotations

from pydantic import BaseModel


class ComparedSource(BaseModel):
    label: str              # "PangeAI export_grid elevation (50 m)"
    kind: str               # pangeai, lidar, open_data, osm
    role: str               # used (what the twin shows) or compared
    resolution: str | None = None  # "50 m cells"
    call_ids: list[str]


class Spot(BaseModel):
    lon: float
    lat: float
    values: list[float]     # in the order of sources
    gap: float              # source 2 minus source 1


class Comparison(BaseModel):
    key: str
    item: str
    quantity: str
    unit: str
    method: str
    sources: list[ComparedSource]
    tolerance: float
    tolerance_note: str
    verdict: str            # agree, partial, disagree, not_comparable
    metrics: dict[str, float | int]  # cells_compared, coverage, share_within, median_abs_gap, p95_abs_gap, bias
    worst: list[Spot]
    note: str | None = None
    receipt_ids: list[str]  # union of all sources' call ids
