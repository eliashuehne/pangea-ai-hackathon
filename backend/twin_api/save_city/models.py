"""Public run and flight contracts."""

from __future__ import annotations

from math import isfinite
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

RunStatus = Literal["queued", "running", "completed", "failed"]
StepStatus = Literal["queued", "running", "completed", "limited", "skipped", "failed"]
Bounds = tuple[float, float, float, float]


def _validate_positions(coordinates: Any, depth: int) -> None:
    if not isinstance(coordinates, list) or not coordinates:
        raise ValueError("empty or invalid scene coordinates")
    if depth:
        for item in coordinates:
            _validate_positions(item, depth - 1)
        return
    if len(coordinates) not in (2, 3) or not all(
        type(value) in (float, int) and isfinite(value) for value in coordinates
    ):
        raise ValueError("scene positions must be finite longitude/latitude coordinates")
    lon, lat = coordinates[:2]
    if not (-180 <= lon <= 180 and -90 <= lat <= 90):
        raise ValueError("scene position is outside longitude/latitude bounds")


class SceneGeometry(BaseModel):
    type: Literal["Point", "MultiPoint", "LineString", "MultiLineString", "Polygon", "MultiPolygon"]
    coordinates: list[Any]

    @field_validator("coordinates", mode="before")
    @classmethod
    def list_coordinates(cls, coordinates: Any) -> Any:
        # Domain evaluators also return Python tuples from their line and raster readers.
        if isinstance(coordinates, (list, tuple)):
            return [cls.list_coordinates(item) for item in coordinates]
        return coordinates

    @model_validator(mode="after")
    def check_positions(self) -> SceneGeometry:
        depth = {
            "Point": 0, "MultiPoint": 1, "LineString": 1,
            "MultiLineString": 2, "Polygon": 2, "MultiPolygon": 3,
        }
        _validate_positions(self.coordinates, depth[self.type])
        return self


class SceneFeature(BaseModel):
    type: Literal["Feature"]
    geometry: SceneGeometry
    properties: dict[str, Any] = Field(default_factory=dict)
    id: str | int | None = None


class SceneFeatures(BaseModel):
    type: Literal["FeatureCollection"]
    features: list[SceneFeature] = Field(max_length=1000)


class Scene(BaseModel):
    id: str = Field(min_length=1, max_length=80, pattern=r"^[a-z0-9][a-z0-9._-]*$")
    title: str = Field(min_length=1, max_length=120)
    caption: str = Field(min_length=1, max_length=600)
    bbox: Bounds
    features: SceneFeatures
    receipt_ids: list[str]
    on: list[str] = Field(default_factory=list)
    mode: Literal["today", "plan"] = "plan"

    @field_validator("bbox")
    @classmethod
    def check_bounds(cls, bounds: Bounds) -> Bounds:
        west, south, east, north = bounds
        if not (-180 <= west <= east <= 180 and -90 <= south <= north <= 90):
            raise ValueError("scene bounds must be ordered finite longitude/latitude coordinates")
        # A single point or an axis-aligned segment still needs a nonzero frame.
        if west == east:
            west, east = max(-180.0, west - 0.0005), min(180.0, east + 0.0005)
        if south == north:
            south, north = max(-90.0, south - 0.0005), min(90.0, north + 0.0005)
        return west, south, east, north


class RunStep(BaseModel):
    key: str
    label: str
    status: StepStatus
    reason: str | None = None
    receipt_ids: list[str] = Field(default_factory=list)


class DraftCandidate(BaseModel):
    id: str
    label: str
    status: Literal["modeled", "partial", "rejected"]
    reason: str | None = None
    metrics: dict[str, float | None]
    exposure_regressions: list[str]
    receipt_ids: list[str]


class DraftComparison(BaseModel):
    selected: str | None
    decision: str
    priorities: list[str]
    candidates: list[DraftCandidate]


class Manifest(BaseModel):
    baseline_commit: str = Field(pattern=r"^[a-f0-9]{64}$")
    proposal_commit: str = Field(pattern=r"^[a-f0-9]{64}$")
    scenes: list[Scene] = Field(min_length=1, max_length=30)
    warnings: list[str] = Field(default_factory=list)


class Run(BaseModel):
    id: str
    project_id: str
    baseline_revision: int
    status: RunStatus
    steps: list[RunStep]
    manifest: Manifest | None
    error: str | None
    comparison: DraftComparison | None = None
    can_recompare: bool = False
