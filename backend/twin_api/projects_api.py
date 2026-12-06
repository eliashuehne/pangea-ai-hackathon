"""Project workflow endpoints: create a project, locate its city, import its data.

Writes need the ``postgis`` data source: the API stores the request, records a job
and defers a Procrastinate task; the worker does the PangeAI calls
(twin_api.workflow.run). The browser polls the project and its latest job.
Models: below. Examples: contracts/examples/project-*.json.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, insert, select, update
from sqlalchemy.engine import Engine

from .admin import usage as admin_usage
from .admin.access import require_admin
from .db import (
    project_jobs,
    projects,
    receipts,
    revision_layers,
    revision_numbers,
    revisions,
)
from .inventory import Inventory
from .inventory import build as build_inventory
from .jobs import IMPORT, LOCATE, PREPARE
from .save_city.api import router as save_city_router
from .save_city.view import router as save_city_baseline_router
from .sources import FixtureSource, PostGISSource
from .storage import default_storage
from .workflow.import_status import ImportProgress
from .workflow.store import create_job, new_project_id

router = APIRouter(prefix="/api/v1")
router.include_router(save_city_router)
router.include_router(save_city_baseline_router)


class CityQuery(BaseModel):
    """Arguments of PangeAI find_place."""

    name: str = Field(min_length=1, max_length=200)
    country: str | None = Field(default=None, max_length=100)
    admin_level: int | None = Field(default=None, ge=2, le=10)


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    city: CityQuery
    auto_import: bool = False


class Job(BaseModel):
    id: str
    project_id: str
    kind: str  # locate, import
    state: str  # queued, running, succeeded, failed
    step: str | None
    steps_done: int
    steps_total: int
    import_progress: ImportProgress | None = None
    message: str | None
    revision: int | None
    created_at: datetime
    updated_at: datetime


class Place(BaseModel):
    ref: str
    display_name: str
    country: str | None = None
    admin_level: int | None = None
    area_km2: float | None = None
    bbox: list[float] | None = None
    call_id: str | None = None


class HazardCheck(BaseModel):
    layer: str
    title: str
    modelled: bool | None
    meets_threshold: bool | None
    city_wide: bool | None
    residents_in_zone: float | None
    zone_share: float | None
    reason: str | None


class CityCheck(BaseModel):
    """check_city for the boundary: residents, the two hackathon locks, each hazard."""

    call_id: str
    data_version: str | None
    residents: float | None
    population_passes: bool | None
    population_minimum: int | None
    hazards_passing: int | None
    hazards_minimum: int | None
    hazards_pass: bool | None
    hazards: list[HazardCheck]


class ProjectDetail(BaseModel):
    id: str
    name: str
    boundary_ref: str | None
    status: str
    revision: int | None
    query: CityQuery | None
    place: Place | None
    check: CityCheck | None
    message: str | None
    latest_job: Job | None
    boundary_preview: dict[str, Any] | None = None
    selected_proposal: str | None = None


class Receipt(BaseModel):
    call_id: str
    tool: str
    args: dict[str, Any]
    data_version: str | None
    summary: str | None
    ts_utc: str | None
    # "pangeai" for toolkit calls; the provider (osm-overpass, catastro-inspire, ign-pnoa,
    # open-meteo, ...) for open-data requests, whose call ids start with "src_".
    source: str = "pangeai"
    license: str | None = None
    attribution: str | None = None
    sha256: str | None = None


class ReceiptList(BaseModel):
    receipts: list[Receipt]


def _engine(request: Request) -> Engine:
    source = request.app.state.source
    if not isinstance(source, PostGISSource):
        raise HTTPException(status_code=409, detail="Projects can be created and imported only with TWIN_DATA_SOURCE=postgis")
    return source.engine


def _detail(engine: Engine, project_id: str) -> ProjectDetail:
    with engine.connect() as connection:
        row = connection.execute(select(projects).where(projects.c.id == project_id)).mappings().first()
        if row is None:
            raise HTTPException(status_code=404, detail="Unknown project")
        preview = None
        if row["current_revision"] is None and row["boundary_ref"] is not None:
            preview = connection.scalar(
                select(func.ST_AsGeoJSON(projects.c.boundary)).where(projects.c.id == project_id)
            )
        job = connection.execute(
            select(project_jobs).where(
                project_jobs.c.project_id == project_id,
                project_jobs.c.kind.notin_(("save_city", "planner")),
            )
            .order_by(project_jobs.c.created_at.desc()).limit(1)
        ).mappings().first()
    check = dict(row["check"]) if row["check"] else None
    if check:
        check.pop("numbers", None)
    return ProjectDetail(
        id=row["id"], name=row["name"], boundary_ref=row["boundary_ref"], status=row["status"],
        revision=row["current_revision"], query=row["query"], place=row["place"], check=check,
        message=row["message"], latest_job=Job.model_validate(dict(job)) if job else None,
        boundary_preview=json.loads(preview) if preview else None,
        selected_proposal=row["selected_proposal"],
    )


async def _defer(request: Request, task: str, engine: Engine, project_id: str, job_id: str) -> None:
    queue = request.app.state.queue
    queue_job_id = await queue.configure_task(task).defer_async(project_id=project_id, job_id=job_id)
    with engine.begin() as connection:
        connection.execute(update(project_jobs).where(project_jobs.c.id == job_id)
                           .values(queue_job_id=queue_job_id))


@router.post("/projects", status_code=201)
async def create_project(body: ProjectCreate, request: Request) -> ProjectDetail:
    engine = _engine(request)
    with engine.begin() as connection:
        project_id = new_project_id(connection, body.name)
        connection.execute(insert(projects).values(
            id=project_id, name=body.name.strip(), status="locating",
            query=body.city.model_dump(exclude_none=True),
        ))
        job_id = create_job(connection, project_id, "locate")
    await _defer(request, PREPARE if body.auto_import else LOCATE, engine, project_id, job_id)
    return _detail(engine, project_id)


@router.get("/projects/{project_id}")
def get_project(project_id: str, request: Request) -> ProjectDetail:
    source = request.app.state.source
    if isinstance(source, FixtureSource):
        project = next((p for p in source.list_projects() if p.id == project_id), None)
        if project is None:
            raise HTTPException(status_code=404, detail="Unknown project")
        return ProjectDetail(**project.model_dump(include={"id", "name", "boundary_ref", "status", "revision"}),
                             query=None, place=None, check=None, message=None, latest_job=None)
    return _detail(_engine(request), project_id)


@router.post("/projects/{project_id}/locate", status_code=202)
async def locate_again(
    project_id: str, body: CityQuery, request: Request, auto_import: bool = False,
) -> ProjectDetail:
    """Run find_place again with a corrected name, country or admin level."""
    engine = _engine(request)
    with engine.begin() as connection:
        status = connection.scalar(select(projects.c.status).where(projects.c.id == project_id).with_for_update())
        if status is None:
            raise HTTPException(status_code=404, detail="Unknown project")
        if status in {"locating", "importing"}:
            raise HTTPException(status_code=409, detail=f"Project is {status}")
        connection.execute(update(projects).where(projects.c.id == project_id).values(
            status="locating", query=body.model_dump(exclude_none=True), message=None,
            boundary_ref=None, place=None, check=None, boundary=None, updated_at=func.now(),
        ))
        job_id = create_job(connection, project_id, "locate")
    await _defer(request, PREPARE if auto_import else LOCATE, engine, project_id, job_id)
    return _detail(engine, project_id)


@router.post("/projects/{project_id}/imports", status_code=202)
async def start_import(project_id: str, request: Request) -> ProjectDetail:
    """Acquire the city's PangeAI data into a new revision."""
    engine = _engine(request)
    with engine.begin() as connection:
        row = connection.execute(
            select(projects.c.status, projects.c.boundary_ref, projects.c.place)
            .where(projects.c.id == project_id).with_for_update()
        ).first()
        if row is None:
            raise HTTPException(status_code=404, detail="Unknown project")
        if row.status in {"locating", "importing"}:
            raise HTTPException(status_code=409, detail=f"Project is {row.status}")
        if not row.boundary_ref or not (row.place or {}).get("bbox"):
            raise HTTPException(status_code=409, detail="Locate the city before importing")
        connection.execute(update(projects).where(projects.c.id == project_id)
                           .values(status="importing", message=None, updated_at=func.now()))
        job_id = create_job(connection, project_id, "import")
    await _defer(request, IMPORT, engine, project_id, job_id)
    return _detail(engine, project_id)


@router.get("/projects/{project_id}/jobs/{job_id}")
def get_job(project_id: str, job_id: str, request: Request) -> Job:
    engine = _engine(request)
    with engine.connect() as connection:
        row = connection.execute(select(project_jobs).where(
            project_jobs.c.id == job_id, project_jobs.c.project_id == project_id
        )).mappings().first()
    if row is None:
        raise HTTPException(status_code=404, detail="Unknown job")
    return Job.model_validate(dict(row))


@router.get("/projects/{project_id}/receipts")
def list_receipts(project_id: str, request: Request) -> ReceiptList:
    """The PangeAI calls the worker made for this project, with their call ids."""
    engine = _engine(request)
    with engine.connect() as connection:
        if connection.scalar(select(projects.c.id).where(projects.c.id == project_id)) is None:
            raise HTTPException(status_code=404, detail="Unknown project")
        rows = connection.execute(
            select(receipts).where(receipts.c.project_id == project_id).order_by(receipts.c.ts_utc)
        ).mappings()
        return ReceiptList(receipts=[Receipt.model_validate(dict(r)) for r in rows])


# Housekeeping: rename, delete, job and revision history.


class ProjectUpdate(BaseModel):
    """Fields of a project the user can change. Omitted fields stay as they are."""

    name: str | None = Field(default=None, min_length=1, max_length=120)
    selected_proposal: str | None = Field(default=None, max_length=200)


class JobList(BaseModel):
    jobs: list[Job]


class RevisionInfo(BaseModel):
    revision: int
    job_id: str | None
    data_version: str | None
    receipt_ids: list[str]
    created_at: datetime
    layer_count: int
    number_count: int
    current: bool


class RevisionList(BaseModel):
    revisions: list[RevisionInfo]


def _require_project(connection, project_id: str, *, lock: bool = False):
    query = select(projects.c.status, projects.c.current_revision).where(projects.c.id == project_id)
    row = connection.execute(query.with_for_update() if lock else query).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Unknown project")
    return row


@router.patch("/projects/{project_id}")
def update_project(project_id: str, body: ProjectUpdate, request: Request) -> ProjectDetail:
    """Rename a project or choose its active proposal. The id stays the same, so links keep working."""
    from .history import query as history_query

    engine = _engine(request)
    values: dict[str, Any] = {}
    if body.name is not None:
        if not body.name.strip():
            raise HTTPException(status_code=422, detail="Name must not be blank")
        values["name"] = body.name.strip()
    if "selected_proposal" in body.model_fields_set:
        selected = body.selected_proposal.strip() if body.selected_proposal else None
        values["selected_proposal"] = selected
    with engine.begin() as connection:
        _require_project(connection, project_id, lock=True)
        if values.get("selected_proposal"):
            try:
                history_query.resolve(connection, project_id, values["selected_proposal"])
            except (history_query.NotFound, history_query.Ambiguous) as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from None
        if values:
            connection.execute(update(projects).where(projects.c.id == project_id)
                               .values(updated_at=func.now(), **values))
    return _detail(engine, project_id)


@router.delete("/projects/{project_id}", status_code=204, dependencies=[Depends(require_admin)])
def delete_project(project_id: str, request: Request) -> Response:
    """Delete a project with its jobs, revisions, features, receipts and unused files.

    Same as ``DELETE /api/v1/admin/projects/{id}`` (twin_api.admin), without the summary.
    Refused through Tailscale Funnel and while a worker job runs. The call log keeps its PangeAI calls.
    """
    engine = _engine(request)
    try:
        admin_usage.delete_project(engine, default_storage(), project_id)
    except admin_usage.UnknownProject:
        raise HTTPException(status_code=404, detail="Unknown project") from None
    except admin_usage.ProjectBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    return Response(status_code=204)


@router.get("/projects/{project_id}/jobs")
def list_jobs(project_id: str, request: Request) -> JobList:
    """All locate and import jobs of a project, newest first."""
    engine = _engine(request)
    with engine.connect() as connection:
        _require_project(connection, project_id)
        rows = connection.execute(
            select(project_jobs).where(
                project_jobs.c.project_id == project_id,
                project_jobs.c.kind.notin_(("save_city", "planner")),
            )
            .order_by(project_jobs.c.created_at.desc(), project_jobs.c.id)
        ).mappings()
        return JobList(jobs=[Job.model_validate(dict(r)) for r in rows])


@router.get("/projects/{project_id}/revisions")
def list_revisions(project_id: str, request: Request) -> RevisionList:
    """Published revisions of a project, newest first, with layer and number counts."""
    engine = _engine(request)
    layer_count = (
        select(func.count()).select_from(revision_layers)
        .where(revision_layers.c.project_id == revisions.c.project_id,
               revision_layers.c.revision == revisions.c.revision)
        .scalar_subquery()
    )
    number_count = (
        select(func.count()).select_from(revision_numbers)
        .where(revision_numbers.c.project_id == revisions.c.project_id,
               revision_numbers.c.revision == revisions.c.revision)
        .scalar_subquery()
    )
    with engine.connect() as connection:
        current = _require_project(connection, project_id).current_revision
        rows = connection.execute(
            select(revisions.c.revision, revisions.c.job_id, revisions.c.data_version,
                   revisions.c.receipt_ids, revisions.c.created_at,
                   layer_count.label("layer_count"), number_count.label("number_count"))
            .where(revisions.c.project_id == project_id)
            .order_by(revisions.c.revision.desc())
        ).mappings()
        return RevisionList(revisions=[
            RevisionInfo(**dict(r), current=r["revision"] == current) for r in rows
        ])


@router.get("/projects/{project_id}/inventory")
def get_inventory(project_id: str, request: Request) -> Inventory:
    """What the current revision holds, grouped by topic (twin_api.inventory)."""
    found = build_inventory(request.app.state.source, project_id)
    if found is None:
        raise HTTPException(status_code=404, detail="Unknown project")
    return found
