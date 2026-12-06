"""Read saved analyses and launch a run on the team tailnet."""

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select

from ..admin.access import is_public, require_admin
from ..db import projects
from ..history.commits import revision_commit
from ..sources import PostGISSource
from .models import Run
from .readiness import CityReadiness, inspect_city
from .store import BaselineRequired, UnknownProject, get_run, start_run

router = APIRouter(prefix="/projects/{project_id}/save-city", tags=["save the city"])


class ReadinessResponse(CityReadiness):
    can_start: bool


@router.get("/readiness")
def readiness(project_id: str, request: Request, revision: int | None = None) -> ReadinessResponse:
    source = request.app.state.source
    report = inspect_city(source, project_id, revision=revision)
    if report is None:
        raise HTTPException(status_code=404, detail="Unknown project or revision")
    can_start = False
    if isinstance(source, PostGISSource) and report["revision"] is not None and not is_public(request):
        with source.engine.connect() as connection:
            can_start = revision_commit(connection, project_id, report["revision"]) is not None
    return ReadinessResponse(**report, can_start=can_start)


@router.post("/runs", status_code=202, dependencies=[Depends(require_admin)])
def launch(project_id: str, request: Request) -> Run:
    source = request.app.state.source
    if not isinstance(source, PostGISSource):
        raise HTTPException(status_code=409, detail="A stored PostGIS baseline is required")
    try:
        return start_run(source.engine, project_id)
    except UnknownProject:
        raise HTTPException(status_code=404, detail="Unknown project") from None
    except BaselineRequired:
        raise HTTPException(status_code=409, detail="The project needs a published baseline") from None


@router.get("/runs/latest")
def latest(project_id: str, request: Request) -> Run | None:
    source = request.app.state.source
    if isinstance(source, PostGISSource):
        with source.engine.connect() as connection:
            known = connection.scalar(select(projects.c.id).where(projects.c.id == project_id)) is not None
    else:
        known = any(project.id == project_id for project in source.list_projects())
    if not known:
        raise HTTPException(status_code=404, detail="Unknown project")
    return get_run(source.engine, project_id) if isinstance(source, PostGISSource) else None


@router.get("/runs/{run_id}")
def history(project_id: str, run_id: str, request: Request) -> Run:
    source = request.app.state.source
    run = get_run(source.engine, project_id, run_id) if isinstance(source, PostGISSource) else None
    if run is None:
        raise HTTPException(status_code=404, detail="Unknown Save the city run")
    return run
