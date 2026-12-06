"""Pydantic models of the impact API. Examples: contracts/examples/impact-*.json."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Geometry = dict[str, Any]
ObjectType = Literal["park", "housing", "shelter", "solar_field", "wetland"]


class Baseline(BaseModel):
    key: str
    label: str
    reference: str


class GridInfo(BaseModel):
    cell_m: float
    cells: int
    receipt_ids: list[str]
    # lon/lat frame of the cells: column x spans west + x * px_deg, row y spans north - y * px_deg
    west: float | None = None
    north: float | None = None
    px_deg: float | None = None
    width: int | None = None
    height: int | None = None
    cell_ha: float | None = None


class ObjectTypeInfo(BaseModel):
    key: ObjectType
    label: str
    size_unit: str
    default_size: float
    min_size: float
    allowed_in_zone: bool
    ha_per_unit: float | None = None  # footprint in ha per unit of size
    note: str | None = None  # where the object may stand, when a rule limits it


class GroupInfo(BaseModel):
    key: str
    label: str
    weighted: bool
    default_weight: float | None


class Calibration(BaseModel):
    module: str
    module_value: float | None
    model_value: float | None
    note: str


class KpiInfo(BaseModel):
    key: str
    group: str
    label: str
    unit: str
    better: Literal["higher", "lower", "equal", "none"]
    phase: int
    lock: dict[str, Any] | None
    receipt_ids: list[str]
    assumption_keys: list[str]
    available: bool
    unavailable_reason: str | None = None
    calibration: Calibration | None = None
    scale: float | None = None
    scored: bool = True  # False: shown, but not part of the score
    definition: str | None = None  # how today, plan and scenario are counted, where the rules differ


class LockInfo(BaseModel):
    key: str
    label: str
    rule: str


class Assumption(BaseModel):
    key: str
    value: float | None
    unit: str
    sentence: str
    source: str
    url: str | None
    accessed: str | None


class ImpactModel(BaseModel):
    illustrative: bool = False
    project_id: str
    baseline: Baseline
    grid: GridInfo
    object_types: list[ObjectTypeInfo]
    action_kinds: list[str]
    uses: list[str]
    groups: list[GroupInfo]
    kpis: list[KpiInfo]
    locks: list[LockInfo]
    assumptions: list[Assumption]


class ImpactObject(BaseModel):
    id: str
    type: ObjectType
    label: str
    size: float
    size_unit: str
    movable: bool
    source: str
    geometry: Geometry


class ImpactObjects(BaseModel):
    illustrative: bool = False
    project_id: str
    objects: list[ImpactObject]


class Action(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    id: str | None = None
    kind: Literal["place", "move", "convert", "remove"]
    object_type: ObjectType | None = None
    object_id: str | None = None
    from_: Geometry | None = Field(default=None, alias="from")
    to: Geometry | None = None
    fill_origin: str | None = None
    size: float | None = None
    use: str | None = None


class EvaluateRequest(BaseModel):
    illustrative: bool = False
    baseline: str = "plan_v0e"
    actions: list[Action] = []
    weights: dict[str, float] | None = None
    include_cells: bool = True


class KpiValue(BaseModel):
    key: str
    today: float | None
    plan: float | None
    scenario: float | None
    delta: float | None
    delta_pct: float | None
    effect: Literal["better", "worse", "same", "changed", "unavailable"]
    lock_ok: bool
    unavailable_reason: str | None = None


class LockResult(BaseModel):
    key: str
    ok: bool
    value: float
    limit: float
    detail: str


class Score(BaseModel):
    total: float
    by_group: dict[str, float | None]
    weights: dict[str, float]


class Flow(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    from_: list[float] = Field(alias="from")
    to: list[float]
    residents: int


class Relocations(BaseModel):
    residents: int
    mean_distance_m: int
    max_distance_m: int
    flows: list[Flow]


class Evaluation(BaseModel):
    illustrative: bool = False
    project_id: str
    baseline: str
    kpis: list[KpiValue]
    locks: list[LockResult]
    score: Score
    relocations: Relocations
    changed_cells: dict[str, Any] | None
    explanations: list[str]
    receipt_ids: list[str]
    assumption_keys: list[str]
    elapsed_ms: int


class OptimizeRequest(BaseModel):
    illustrative: bool = False
    baseline: str = "plan_v0e"
    object_type: ObjectType
    size: float
    move_object_id: str | None = None
    weights: dict[str, float] | None = None
    top_k: int = Field(default=5, ge=1, le=20)
    min_separation_m: float = Field(default=500, ge=0)
    exclude: Geometry | None = None


class Suitability(BaseModel):
    key: str
    width: int
    height: int
    extent: list[float]
    unit: str
    encoding: dict[str, float]
    receipt_ids: list[str]
    note: str
    data: str


class KpiDelta(BaseModel):
    key: str
    delta: float


class Candidate(BaseModel):
    rank: int
    score: float
    locks_ok: bool
    geometry: Geometry
    verified: bool
    receipt: str | None
    kpi_deltas: list[KpiDelta]


class Method(BaseModel):
    name: str
    anchors_evaluated: int
    elapsed_ms: int


class Optimization(BaseModel):
    illustrative: bool = False
    project_id: str
    object_type: ObjectType
    size: float
    weights: dict[str, float]
    suitability: Suitability
    candidates: list[Candidate]
    method: Method
    receipt_ids: list[str]
    notes: list[str] = []
