"""Impact API: /api/v1/projects/{id}/impact/... (docs/impact-model.md, section 7)."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from .actions import ActionError
from .models import EvaluateRequest, Evaluation, ImpactModel, ImpactObjects, Optimization, OptimizeRequest
from .state import get_state

router = APIRouter(prefix="/api/v1/projects/{project_id}/impact", tags=["impact"])


def _state(project_id: str, request: Request):
    projects = {p.id for p in request.app.state.source.list_projects()}
    if project_id not in projects:
        raise HTTPException(status_code=404, detail="Unknown project")
    state = get_state(project_id)
    if state is None:
        raise HTTPException(status_code=404, detail="The impact model needs the plan's 100 m cells; this project has none yet")
    return state


@router.get("/model")
def impact_model(project_id: str, request: Request) -> ImpactModel:
    from .engine import model_doc
    return ImpactModel.model_validate(model_doc(_state(project_id, request)))


@router.get("/objects")
def impact_objects(project_id: str, request: Request) -> ImpactObjects:
    from .engine import objects_doc
    return ImpactObjects.model_validate(objects_doc(_state(project_id, request)))


@router.post("/evaluate")
def impact_evaluate(project_id: str, body: EvaluateRequest, request: Request) -> Evaluation:
    from .engine import evaluate
    state = _state(project_id, request)
    req = body.model_dump(by_alias=True)
    try:
        with state.lock:
            out = evaluate(state, req)
    except ActionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return Evaluation.model_validate(out)


@router.post("/optimize")
def impact_optimize(project_id: str, body: OptimizeRequest, request: Request) -> Optimization:
    from .optimize import optimize
    state = _state(project_id, request)
    req = body.model_dump(by_alias=True)
    try:
        with state.lock:
            out = optimize(state, req)
    except ActionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return Optimization.model_validate(out)
