"""FastAPI router for unified planner readiness, proposals, scorecards, and runs."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request

from ..admin.access import require_admin
from ..sources import PostGISSource
from .chat import run_city_chat
from .datasets import dataset_readiness
from .evaluate import evaluate_proposal, list_proposals
from .flight import ProposalFlight, build_flight
from .flight_jobs import enqueue_story, read_story
from .models import (
    ChatRequest,
    ChatResponse,
    EvaluateProposalRequest,
    PlannerRun,
    PlannerRunRequest,
    ProposalListResponse,
    Scorecard,
)
from .runner import BaselineRequired, UnknownProject, get_planner_run, start_planner_run

router = APIRouter(prefix="/api/v1/projects/{project_id}/planner", tags=["planner"])


def _require_postgis(request: Request) -> PostGISSource:
    source = request.app.state.source
    if not isinstance(source, PostGISSource):
        raise HTTPException(status_code=409, detail="Planner operations require PostGIS storage")
    return source


@router.get("/readiness")
def readiness(project_id: str, request: Request, revision: int | None = None) -> dict[str, Any]:
    report = dataset_readiness(request.app.state.source, project_id, revision=revision)
    if report is None:
        raise HTTPException(status_code=404, detail="Unknown project or revision")
    return report


@router.get("/proposals")
def proposals(project_id: str, request: Request) -> ProposalListResponse:
    source = _require_postgis(request)
    try:
        selected, items = list_proposals(source.engine, project_id)
    except LookupError:
        raise HTTPException(status_code=404, detail="Unknown project") from None
    return ProposalListResponse(selected_proposal=selected, proposals=items)


def _proposal_flight(source: PostGISSource, project_id: str, revision: int, proposal: str | None) -> ProposalFlight:
    try:
        return build_flight(source.engine, project_id, proposal, revision, direct=False)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


@router.get("/flight", response_model=ProposalFlight)
def read_proposal_flight(project_id: str, request: Request, revision: int,
                         proposal: str | None = None, smart: bool = False) -> ProposalFlight:
    source = _require_postgis(request)
    flight = _proposal_flight(source, project_id, revision, proposal)
    return read_story(source.engine, project_id, flight) if smart else flight


@router.post("/flight", response_model=ProposalFlight, dependencies=[Depends(require_admin)])
def direct_proposal_flight(project_id: str, request: Request, revision: int, proposal: str) -> ProposalFlight:
    source = _require_postgis(request)
    flight = _proposal_flight(source, project_id, revision, proposal)
    return enqueue_story(source.engine, project_id, flight)


@router.post("/proposals/evaluate")
def evaluate(project_id: str, body: EvaluateProposalRequest, request: Request) -> Scorecard:
    source = _require_postgis(request)
    try:
        return evaluate_proposal(source, project_id, body.ref, force=body.force)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@router.post("/runs", status_code=202, dependencies=[Depends(require_admin)])
def launch_run(project_id: str, body: PlannerRunRequest, request: Request) -> PlannerRun:
    source = _require_postgis(request)
    try:
        return start_planner_run(source.engine, project_id, mode=body.mode)
    except UnknownProject:
        raise HTTPException(status_code=404, detail="Unknown project") from None
    except BaselineRequired:
        raise HTTPException(status_code=409, detail="The project needs a published baseline") from None


@router.get("/runs/latest")
def latest_run(project_id: str, request: Request) -> PlannerRun | None:
    source = request.app.state.source
    if not isinstance(source, PostGISSource):
        return None
    return get_planner_run(source.engine, project_id)


@router.get("/runs/{run_id}")
def get_run(project_id: str, run_id: str, request: Request) -> PlannerRun:
    source = _require_postgis(request)
    found = get_planner_run(source.engine, project_id, run_id)
    if found is None:
        raise HTTPException(status_code=404, detail="Unknown planner run")
    return found


@router.post("/chat")
def city_chat(project_id: str, body: ChatRequest, request: Request) -> ChatResponse:
    try:
        return run_city_chat(request.app.state.source, project_id, body.messages)
    except LookupError:
        raise HTTPException(status_code=404, detail="Unknown project") from None
