"""Pydantic models for the unified city planner: strategy specs, scorecards, proposals, runs."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

PlannerMode = Literal["quick", "smart"]
ProposalKind = Literal["quick", "smart", "v0e", "save_city", "auto", "manual"]
RunStatus = Literal["queued", "running", "completed", "failed"]


class ObjectiveWeights(BaseModel):
    """Weights controlling relocation, land-use, and intervention trade-offs."""

    hazard_exposure: float = Field(default=1000.0, ge=0.0)
    move_distance: float = Field(default=1.0, ge=0.0)
    transit_access: float = Field(default=350.0, ge=0.0)
    service_access: float = Field(default=250.0, ge=0.0)
    park_access: float = Field(default=200.0, ge=0.0)
    heat_shade: float = Field(default=250.0, ge=0.0)
    flood_storage: float = Field(default=300.0, ge=0.0)
    habitat_carbon: float = Field(default=220.0, ge=0.0)
    clean_power: float = Field(default=180.0, ge=0.0)
    connectivity: float = Field(default=300.0, ge=0.0)


class StrategySpec(BaseModel):
    """Structured planning strategy; never executable code or invented numbers."""

    id: str = Field(min_length=1, max_length=60, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    name: str = Field(min_length=1, max_length=120)
    focus: str = Field(default="balanced", max_length=300)
    weights: ObjectiveWeights = Field(default_factory=ObjectiveWeights)
    allow_brownfield_growth: bool = True
    prefer_transit_corridors: bool = False
    protect_in_place_bias: float = Field(default=0.0, ge=0.0, le=1.0)
    max_move_m: float | None = Field(default=None, gt=0.0)
    density_cap_multiplier: float = Field(default=1.0, ge=0.5, le=2.0)
    favoured_freed_use: Literal["balanced", "flood_storage", "habitat", "park", "clean_power"] = "balanced"
    max_crossings: int = Field(default=3, ge=0, le=10)
    max_shelters: int = Field(default=5, ge=0, le=25)
    max_plantings: int = Field(default=20, ge=0, le=50)
    max_hardened_lines: int = Field(default=3, ge=0, le=10)


class ScorecardMetrics(BaseModel):
    residents_exposed_before: int = 0
    residents_exposed_after: int = 0
    residents_moved: int = 0
    unplaced_residents: int = 0
    mean_move_m: float | None = None
    max_move_m: float | None = None
    road_connected_pct: float | None = None
    park_access_pct: float | None = None
    shelter_access_pct: float | None = None
    transit_access_pct: float | None = None
    heat_unshaded_residents: int | None = None
    green_delta_ha: float = 0.0
    clean_power_mwp: float = 0.0
    flood_storage_m3: float = 0.0


class Scorecard(BaseModel):
    proposal_ref: str
    commit_hash: str
    baseline_commit: str
    overall_score: float
    compliant: bool
    weights: dict[str, float]
    metrics: ScorecardMetrics
    receipt_ids: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    evaluated_at: str


class ProposalAuthor(BaseModel):
    kind: str
    name: str


class ProposalSummary(BaseModel):
    ref: str
    commit: str
    title: str | None = None
    message: str
    kind: ProposalKind
    author: ProposalAuthor
    created_at: datetime
    selected: bool
    strategy_name: str | None = None
    explanation: str | None = None
    scorecard: Scorecard | None = None


class ProposalListResponse(BaseModel):
    selected_proposal: str | None = None
    proposals: list[ProposalSummary]


class EvaluateProposalRequest(BaseModel):
    ref: str = Field(min_length=1, max_length=200)
    force: bool = False


class PlannerRunRequest(BaseModel):
    mode: PlannerMode = "quick"


class PlannerRun(BaseModel):
    id: str
    project_id: str
    mode: PlannerMode
    status: RunStatus
    step_index: int = 0
    steps_total: int = 1
    step_label: str | None = None
    proposals: list[str] = Field(default_factory=list)
    summary: str | None = None
    error: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    raw: dict[str, Any] | None = None


class ChatMessageIn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=2000)


class ChatRequest(BaseModel):
    messages: list[ChatMessageIn] = Field(min_length=1, max_length=20)


HazardOverlay = Literal["river", "coast", "fire", "landslide", "liquefaction"]


class ShowHazardAction(BaseModel):
    type: Literal["show_hazard"] = "show_hazard"
    layer: HazardOverlay


class ChatResponse(BaseModel):
    reply: str
    tools_used: list[str] = Field(default_factory=list)
    receipt_ids: list[str] = Field(default_factory=list)
    mode: Literal["llm", "deterministic"] = "deterministic"
    map_actions: list[ShowHazardAction] = Field(default_factory=list)
