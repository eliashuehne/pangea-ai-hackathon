"""Pydantic models for multi-city revision health evaluation and simulation."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

PillarKey = Literal[
    "life_safety",
    "lifelines",
    "energy_grid",
    "climate_heat",
    "livability_carbon",
]


class HealthMetric(BaseModel):
    key: str
    label: str
    unit: str
    available: bool = True
    unavailable_reason: str | None = None
    baseline: float | None = None
    current: float | None = None
    delta: float | None = None
    delta_pct: float | None = None
    score: float | None = None
    better: Literal["higher", "lower", "equal", "context"] = "higher"
    receipt_ids: list[str] = Field(default_factory=list)
    assumption_keys: list[str] = Field(default_factory=list)
    note: str | None = None


class HealthPillar(BaseModel):
    key: PillarKey
    label: str
    weight: float
    score: float | None = None
    baseline_score: float | None = None
    delta: float | None = None
    data_coverage: float
    summary: str
    metrics: list[HealthMetric] = Field(default_factory=list)


class HealthLock(BaseModel):
    key: str
    label: str
    ok: bool
    value: float | int | None = None
    limit: float | int | None = None
    detail: str


class HeadlineImpact(BaseModel):
    people_saved: int
    people_saved_pct: float
    exposed_baseline: int
    exposed_current: int
    buildings_protected: int
    buildings_exposed_baseline: int
    buildings_exposed_current: int
    roads_connected_pct: float | None = None
    clean_energy_ratio: float | None = None
    green_delta_ha: float | None = None
    mean_move_m: float = 0.0
    unplaced_residents: int = 0


class CityHealthEvaluation(BaseModel):
    project_id: str
    ref: str
    commit_hash: str | None = None
    compare_to_ref: str = "baseline"
    compare_to_commit: str | None = None
    overall_score: float
    baseline_overall_score: float | None = None
    compliant_score: float
    weighted_mean_score: float
    bottleneck_pillar: str | None = None
    bottleneck_score: float | None = None
    locks_passed: bool
    locks: list[HealthLock] = Field(default_factory=list)
    headline_impact: HeadlineImpact
    pillars: list[HealthPillar] = Field(default_factory=list)
    data_coverage: float
    receipt_ids: list[str] = Field(default_factory=list)
    assumption_keys: list[str] = Field(default_factory=list)
    recipe: str
    cached: bool = False
    evaluated_at: str


class EvaluateRequest(BaseModel):
    ref: str = "baseline"
    compare_to: str = "baseline"
    force: bool = False


class AuthorIn(BaseModel):
    kind: Literal["human", "agent"] = "human"
    name: str = Field(default="planner", min_length=1, max_length=200)


class AutoUtopiaRequest(BaseModel):
    source_ref: str = "baseline"
    target_branch: str = "proposals/auto-utopia"
    author: AuthorIn | None = None


class AutoUtopiaResponse(BaseModel):
    project_id: str
    branch: str
    commit_hash: str
    stats: dict[str, Any]
    evaluation: CityHealthEvaluation
