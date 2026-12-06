"""Verified stops for a storyboard comparing a city revision with a proposal."""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Iterator
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.engine import Engine

from ..db import projects
from ..history import query
from ..history.commits import BASELINE
from ..save_city.evaluate import Inputs, MissingInputs
from ..save_city.models import SceneGeometry
from ..save_city.snapshot import RevisionSource
from .evaluate import _blob_json, cached_scorecard
from .models import ObjectiveWeights
from .proposals import resolve_selected_proposal
from .smart import _ask_nim

Point = tuple[float, float]
Bounds = tuple[float, float, float, float]
Hazard = Literal["river", "coast", "fire"]
HAZARDS: dict[str, Hazard] = {"flood_river": "river", "flood_coast": "coast", "wildfire": "fire"}
StopKind = Literal["relocation", "freed_land", "crossing", "park", "shelter", "shade", "power"]


class FlightStop(BaseModel):
    id: str
    kind: StopKind
    origin: Point
    destination: Point | None = None
    hazard: Hazard | None = None
    bbox: Bounds | None = None
    geometry: SceneGeometry | None = None
    radius_m: float | None = None
    marks: int | None = None


class FlightOutcome(BaseModel):
    today: int
    plan: int
    receipt_ids: list[str]
    limitation: str | None = None


class ProposalFlight(BaseModel):
    revision: int
    baseline_commit: str
    proposal_commit: str
    stops: list[FlightStop]
    outcome: FlightOutcome | None = None
    moves: list[FlightStop] = Field(default_factory=list)
    story_status: Literal["default", "queued", "running", "ready", "failed"] = "default"
    story: Literal["default", "smart"] = "default"
    emphasis: Literal["place", "change", "outcome"] = "change"


def _positions(coords: Any) -> Iterator[Point]:
    if not isinstance(coords, (list, tuple)) or not coords:
        return
    if len(coords) >= 2 and isinstance(coords[0], (int, float)) and isinstance(coords[1], (int, float)):
        x, y = coords[:2]
        if -180 <= x <= 180 and -90 <= y <= 90:
            yield float(x), float(y)
        return
    for part in coords:
        yield from _positions(part)


def _bounds(feature: dict) -> Bounds | None:
    geometry = feature.get("geometry") or {}
    points = list(_positions(geometry.get("coordinates")))
    if not points:
        return None
    lon, lat = zip(*points)
    return min(lon), min(lat), max(lon), max(lat)


def _center(box: Bounds) -> Point:
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


def _hazard(feature: dict) -> Hazard | None:
    props = feature.get("properties") or {}
    return next((HAZARDS[key] for key in props.get("hazards") or [] if key in HAZARDS), None)


def _feature_id(feature: dict) -> str:
    props = feature.get("properties") or {}
    return str(props.get("id") or feature.get("id") or "")


def relocation_stops(
    rows: list, freed: list[dict], districts: list[dict],
    cell_center: Callable[[int], Point | None],
    cell_hazard: Callable[[int], Hazard | None] = lambda _: None,
) -> list[FlightStop]:
    """Resolve solver cells or legacy block pairs to the same animation input."""
    origins: dict[str, tuple[Point, Hazard | None, float]] = {}
    for feature in freed:
        parts = _feature_id(feature).split("-")
        if parts[:1] != ["F"] or len(parts) < 3 or not (box := _bounds(feature)):
            continue
        key = "-".join(parts[1:3])
        props = feature.get("properties") or {}
        rank = props.get("residents_before") or props.get("built_m2_before") or 0
        if key not in origins or origins[key][2] < rank:
            origins[key] = (_center(box), _hazard(feature), rank)
    targets = {_feature_id(f).removeprefix("D-"): _center(box) for f in districts if (box := _bounds(f))}
    ranked: list[tuple[float, FlightStop]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        residents = row.get("residents")
        if not isinstance(residents, (int, float)) or not math.isfinite(residents) or residents <= 0:
            continue
        a, b = row.get("from_cell"), row.get("to_cell")
        if isinstance(a, int) and isinstance(b, int):
            origin, destination, hazard = cell_center(a), cell_center(b), cell_hazard(a)
        else:
            source = origins.get(row.get("from_block"))
            origin, hazard = source[:2] if source else (None, None)
            destination = targets.get(row.get("to_block"))
        if origin is None or destination is None or origin == destination:
            continue
        ranked.append((residents, FlightStop(
            id=f"move-{len(ranked)}", kind="relocation", origin=origin, destination=destination, hazard=hazard,
            radius_m=max(25, min(150, 2.1 * math.sqrt(residents))), marks=max(2, min(12, round(residents / 400))),
        )))
    ranked.sort(key=lambda item: -item[0])
    return [stop for _, stop in ranked[:12]]


def select_story(stops: list[FlightStop], ids: Any) -> list[FlightStop]:
    """The model directs the story by selecting real stops from the catalog."""
    if not stops:
        return []
    by_id = {stop.id: stop for stop in stops}
    length = min(2, len(stops))
    if (isinstance(ids, list) and len(ids) == length
            and all(isinstance(item, str) and item in by_id for item in ids)
            and len(set(ids)) == length):
        return [by_id[item] for item in ids]
    lead = stops[0]
    second = next((stop for stop in stops[1:] if stop.kind != lead.kind), None)
    return [lead, second or stops[1]] if length == 2 else [lead]


def _llm_story(engine: Engine, stops: list[FlightStop]) -> tuple[list[FlightStop], str | None]:
    payload = [{"id": s.id, "change": s.kind, "hazard": s.hazard, "location": s.origin} for s in stops]
    raw = _ask_nim(
        'Direct a city planning flythrough. Return {"stops":["first-id","second-id"],"emphasis":"place|change|outcome"} using only supplied IDs. '
        'Choose a clear lead with a visible before/after change and a second distinct change near it. '
        'Prefer a relocation for the lead if present. With one candidate return just that ID.',
        payload, engine=engine, max_tokens=180,
    )
    try:
        parsed = json.loads(raw.strip().strip("`").removeprefix("json").strip()) if raw else {}
    except ValueError:
        parsed = {}
    ids = parsed.get("stops") if isinstance(parsed, dict) else None
    emphasis = parsed.get("emphasis") if isinstance(parsed, dict) else None
    chosen = select_story(stops, ids)
    valid = ids == [stop.id for stop in chosen] and emphasis in ("place", "change", "outcome")
    return chosen, emphasis if valid else None


def build_flight(engine: Engine, project_id: str, proposal_ref: str | None, revision: int, *, direct: bool) -> ProposalFlight:
    with engine.connect() as conn:
        current = conn.scalar(select(projects.c.current_revision).where(projects.c.id == project_id))
        if current != revision:
            raise ValueError("Flight needs the baseline revision currently shown by the twin")
        resolved = resolve_selected_proposal(conn, project_id, proposal_ref)
        baseline = query.get_ref(conn, project_id, BASELINE)
        if not resolved or not baseline:
            raise LookupError("No published proposal or baseline")
        _, commit = resolved
        base = bytes(baseline["commit_hash"])
        root = query.root_of(conn, project_id, commit)
        base_root = query.root_of(conn, project_id, base)
        if commit == base:
            raise LookupError("No plan changes to fly over")
        spec = _blob_json(conn, project_id, root, "blobs/planner.spec")
        try:
            weights = ObjectiveWeights.model_validate(spec.get("weights", {})) if isinstance(spec, dict) else None
        except ValidationError:
            weights = None
        score = cached_scorecard(conn, project_id, root.hash, base_root.hash, weights=weights)
        outcome = None
        if score and score.baseline_commit == base.hex() and score.receipt_ids:
            outcome = FlightOutcome(
                today=score.metrics.residents_exposed_before, plan=score.metrics.residents_exposed_after,
                receipt_ids=score.receipt_ids, limitation=next(iter(score.limitations), None),
            )

        def features(layer: str, *, changed_only: bool = True) -> list[dict]:
            collection = query.layer_geojson(conn, project_id, commit, layer)
            found = (collection or {}).get("features") or []
            if not changed_only or not found:
                return found
            changed = {c.feature_id for c in query.diff_trees(conn, project_id, base_root.hash, root.hash, layer=layer)
                       if c.feature_id and c.op != "delete"}
            if not changed:
                return []
            return [f for f in found if str(f.get("id")) in changed]

        freed = features("plan.freed_land", changed_only=False)
        districts = features("plan.districts", changed_only=False)
        grid_key = f"{query.GRID_PREFIX}grid.hazards"
        same_grid = root.entries.get(grid_key) == base_root.entries.get(grid_key)
        rows = _blob_json(conn, project_id, root, "blobs/plan.moves")
        interventions: list[FlightStop] = []
        for layer, kind in (
            ("freed_land", "freed_land"), ("crossings", "crossing"), ("parks", "park"),
            ("shelters", "shelter"), ("plantings", "shade"), ("hardened_lines", "power"),
        ):
            for feature in features(f"plan.{layer}")[:6]:
                if box := _bounds(feature):
                    try:
                        geometry = SceneGeometry.model_validate(feature["geometry"])
                    except ValidationError:
                        continue
                    interventions.append(FlightStop(
                        id=f"{layer}-{len(interventions)}", kind=kind, origin=_center(box),
                        bbox=box, hazard=_hazard(feature), geometry=geometry,
                    ))
    grid = None
    if same_grid and isinstance(rows, list) and any(isinstance(r, dict) and "from_cell" in r for r in rows):
        try:
            bands = {f"{hazard}:in_zone" for hazard in HAZARDS}
            grid = Inputs(RevisionSource(engine, project_id, revision), project_id).raster("grid.hazards", bands)
        except MissingInputs:
            pass

    def center(i: int) -> Point | None:
        return grid.center(i) if grid is not None and 0 <= i < grid.n else None

    def hazard(i: int) -> Hazard | None:
        if grid is None or not 0 <= i < grid.n:
            return None
        return next((name for key, name in HAZARDS.items() if grid.has(f"{key}:in_zone")
                     and grid.bands[f"{key}:in_zone"][i] > 0), None)

    moves = relocation_stops(rows if isinstance(rows, list) else [], freed, districts, center, hazard)
    catalog = moves + interventions
    stops, emphasis = _llm_story(engine, catalog) if direct and catalog else (select_story(catalog, None), None)
    return ProposalFlight(
        revision=revision, baseline_commit=base.hex(), proposal_commit=commit.hex(),
        stops=stops, outcome=outcome, moves=moves[:6], story="smart" if emphasis else "default",
        emphasis=emphasis or "change",
    )
