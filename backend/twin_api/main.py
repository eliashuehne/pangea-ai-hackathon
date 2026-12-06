from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from .sources import DataSource, LayerInfo, NumberEntry, Project, SourceUnavailable, create_data_source


class ProjectList(BaseModel):
    projects: list[Project]


class NumberList(BaseModel):
    source: str
    numbers: list[NumberEntry]


class LayerList(BaseModel):
    source: str
    layers: list[LayerInfo]


@asynccontextmanager
async def lifespan(app: FastAPI):
    source = create_data_source()
    app.state.source = source
    try:
        yield
    finally:
        source.close()


app = FastAPI(title="Pangea Digital Twin", lifespan=lifespan)


@app.exception_handler(SourceUnavailable)
def source_unavailable(request: Request, exc: SourceUnavailable):
    return JSONResponse(status_code=503, content={"detail": "Data source unavailable"})


def _source(request: Request) -> DataSource:
    return request.app.state.source


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.get("/readyz")
def readyz(request: Request):
    if _source(request).ready():
        return {"status": "ready"}
    return JSONResponse(status_code=503, content={"status": "not_ready"})


@app.get("/api/v1/projects")
def list_projects(request: Request) -> ProjectList:
    return ProjectList(projects=_source(request).list_projects())


@app.get("/api/v1/projects/{project_id}/layers")
def list_layers(project_id: str, request: Request) -> LayerList:
    source = _source(request)
    layers = source.list_layers(project_id)
    if layers is None:
        raise HTTPException(status_code=404, detail="Unknown project")
    return LayerList(source=source.name, layers=layers)


@app.get("/api/v1/projects/{project_id}/layers/{key}")
def get_layer(project_id: str, key: str, request: Request) -> dict[str, Any]:
    layer = _source(request).get_layer(project_id, key)
    if layer is None:
        raise HTTPException(status_code=404, detail="Unknown or unbuilt layer")
    return layer


@app.get("/api/v1/projects/{project_id}/numbers")
def list_numbers(project_id: str, request: Request, verified_only: bool = False) -> NumberList:
    source = _source(request)
    numbers = source.list_numbers(project_id)
    if numbers is None:
        raise HTTPException(status_code=404, detail="Unknown project")
    if verified_only:
        numbers = [n for n in numbers if n.verified]
    return NumberList(source=source.name, numbers=numbers)
