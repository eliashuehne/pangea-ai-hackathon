"""Admin routes under ``/api/v1/admin``: storage overview, project deletion, file clean-up.

Every route refuses public Funnel traffic (twin_api.admin.access) and needs the
``postgis`` data source. Examples: contracts/examples/admin-*.json.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.engine import Engine

from ..save_city.nim import PROVIDERS, ProviderId, get_llm_settings, save_llm_settings
from ..sources import PostGISSource
from ..storage import default_storage
from . import usage
from .access import require_admin

router = APIRouter(prefix="/api/v1/admin", dependencies=[Depends(require_admin)])

Group = Literal["jobs", "revisions", "map", "numbers", "receipts", "city", "files", "history", "other"]


class TableUsage(BaseModel):
    table: str
    group: Group
    rows: int
    bytes: int


class LastJob(BaseModel):
    kind: str
    state: str
    step: str | None
    message: str | None
    updated_at: datetime


class ProjectStorage(BaseModel):
    id: str
    name: str
    status: str
    current_revision: int | None
    created_at: datetime
    updated_at: datetime
    revisions: int
    commits: int
    row_bytes: int
    files: int
    file_bytes: int
    shared_file_bytes: int
    total_bytes: int
    tables: list[TableUsage]
    last_job: LastJob | None


class DatabaseTable(BaseModel):
    name: str
    bytes: int
    rows_estimate: int | None  # null until Postgres has analyzed the table


class DatabaseStatus(BaseModel):
    bytes: int
    tables: list[DatabaseTable]


class Disk(BaseModel):
    total: int
    used: int
    free: int


class StoreStatus(BaseModel):
    files: int
    bytes: int
    unused_files: int
    unused_bytes: int
    disk: Disk | None


class QueueStatus(BaseModel):
    available: bool
    jobs: dict[str, int]
    workers_alive: int | None


class ServerStatus(BaseModel):
    disk: Disk | None
    queue: QueueStatus


class AdminOverview(BaseModel):
    login: str | None
    projects: list[ProjectStorage]
    database: DatabaseStatus
    store: StoreStatus
    queue: QueueStatus
    last_pangeai_call: str | None


class DeleteResult(BaseModel):
    project_id: str
    removed_files: int
    freed_bytes: int
    kept_files: int  # unused files left for a later clean-up because another project imports


class CleanupResult(BaseModel):
    removed_files: int
    freed_bytes: int
    kept_files: int  # unused files younger than six hours


class LlmProviderOption(BaseModel):
    id: ProviderId
    label: str
    default_model: str
    models: list[str]
    key_env: str


class SaveCityLlmSettings(BaseModel):
    provider: ProviderId
    model: str
    providers: list[LlmProviderOption]


class SaveCityLlmUpdate(BaseModel):
    provider: ProviderId
    model: str | None = None


def _llm_response(provider: ProviderId, model: str) -> SaveCityLlmSettings:
    return SaveCityLlmSettings(
        provider=provider,
        model=model,
        providers=[
            LlmProviderOption(
                id=spec.id,
                label=spec.label,
                default_model=spec.default_model,
                models=list(spec.models),
                key_env=spec.env_key,
            )
            for spec in PROVIDERS.values()
        ],
    )


def _engine(request: Request) -> Engine:
    source = request.app.state.source
    if not isinstance(source, PostGISSource):
        raise HTTPException(status_code=409, detail="The admin page needs TWIN_DATA_SOURCE=postgis")
    return source.engine


@router.get("/status")
def server_status(request: Request) -> ServerStatus:
    with _engine(request).connect() as connection:
        queue = usage.queue_status(connection)
    return ServerStatus(
        disk=usage.disk_status(default_storage()),
        queue=QueueStatus.model_validate(queue),
    )


@router.get("/overview")
def overview(request: Request, login: str | None = Depends(require_admin)) -> AdminOverview:
    """Storage of every project, the database, the file store and the job queue."""
    engine = _engine(request)
    storage = default_storage()
    with engine.connect() as connection:
        projects = usage.project_usage(connection)
        database = usage.database_status(connection)
        queue = usage.queue_status(connection)
        last_call = usage.last_pangeai_call(connection)
        referenced = usage.referenced_keys(connection)
    return AdminOverview(
        login=login,
        projects=[ProjectStorage(**{**p.__dict__, "tables": [t.__dict__ for t in p.tables]},
                                 total_bytes=p.total_bytes) for p in projects],
        database=DatabaseStatus.model_validate(database),
        store=StoreStatus.model_validate(usage.store_status(storage, referenced)),
        queue=QueueStatus.model_validate(queue),
        last_pangeai_call=last_call,
    )


@router.delete("/projects/{project_id}")
def delete_project(project_id: str, request: Request) -> DeleteResult:
    """Delete a project, its rows in every table and the stored files no other project uses."""
    engine = _engine(request)
    try:
        result = usage.delete_project(engine, default_storage(), project_id)
    except usage.UnknownProject:
        raise HTTPException(status_code=404, detail="Unknown project") from None
    except usage.ProjectBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    return DeleteResult(project_id=project_id, **result.__dict__)


@router.post("/storage/cleanup")
def cleanup(request: Request) -> CleanupResult:
    """Remove stored files that no row names and that are older than six hours."""
    engine = _engine(request)
    try:
        result = usage.collect_garbage(engine, default_storage())
    except usage.ProjectBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    return CleanupResult(**result.__dict__)


@router.get("/llm")
def llm_settings(request: Request) -> SaveCityLlmSettings:
    """Return the active Save the city LLM provider and model options."""
    provider, model = get_llm_settings(_engine(request))
    return _llm_response(provider, model)


@router.put("/llm")
def update_llm_settings(body: SaveCityLlmUpdate, request: Request) -> SaveCityLlmSettings:
    """Update the Save the city LLM provider and model used by the worker."""
    provider, model = save_llm_settings(_engine(request), provider=body.provider, model=body.model)
    return _llm_response(provider, model)
