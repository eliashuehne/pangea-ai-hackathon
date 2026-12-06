from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel

from .admin.api import router as admin_router
from .city.models import CITY_PARTS
from .assets_api import router as assets_router
from .health.api import router as health_router
from .history.api import router as history_router
from .impact.api import router as impact_router
from .places import router as places_router
from .planner.api import router as planner_router
from .projects_api import router as projects_router
from .utopia.api import router as utopia_router
from .sources import (
    DataSource,
    LayerInfo,
    NumberEntry,
    PostGISSource,
    Project,
    SourceUnavailable,
    create_data_source,
)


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
    app.state.queue = None
    try:
        if isinstance(source, PostGISSource):
            # The job queue lives in the same database; the API only defers tasks.
            from .jobs import make_app

            async with make_app().open_async() as queue:
                app.state.queue = queue
                yield
        else:
            yield
    finally:
        source.close()


app = FastAPI(title="Pangea Digital Twin", lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=2048, compresslevel=5)
app.include_router(admin_router)
app.include_router(places_router)
app.include_router(projects_router)
app.include_router(assets_router)
app.include_router(history_router)
app.include_router(impact_router)
app.include_router(utopia_router)
app.include_router(health_router)
app.include_router(planner_router)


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
def get_layer(project_id: str, key: str, request: Request, proposal: str | None = None) -> dict[str, Any]:
    layer = _source(request).get_layer(project_id, key, proposal=proposal)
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


@app.get("/api/v1/projects/{project_id}/city/ortho/{name}")
def get_city_photo(project_id: str, name: str, request: Request) -> Response:
    """An aerial photo listed in the project's ``ortho`` city part."""
    body = _source(request).get_city_asset(project_id, name)
    if body is None:
        raise HTTPException(status_code=404, detail="Unknown photo")
    media_type = "image/png" if name.endswith(".png") else "image/jpeg"
    return Response(content=body, media_type=media_type,
                    headers={"Cache-Control": "public, max-age=86400"})


TILE_MEDIA_TYPES = {".json": "application/json", ".pnts": "application/octet-stream",
                    ".b3dm": "application/octet-stream", ".glb": "model/gltf-binary"}


@app.get("/api/v1/projects/{project_id}/city/tiles/{name}/{path:path}")
def get_city_tile(project_id: str, name: str, path: str, request: Request) -> Response:
    """A file of a 3D Tiles tileset of the current revision, e.g. tiles/lidar/tileset.json.

    The tileset uses relative URIs, so every file it references is served under the same prefix.
    """
    local = _source(request).city_tile_path(project_id, name, path)
    if local is None:
        raise HTTPException(status_code=404, detail="Unknown tileset or file")
    suffix = "." + path.rsplit(".", 1)[-1] if "." in path else ""
    # The same path names a new file after a new revision, so caching stays short.
    return FileResponse(local, media_type=TILE_MEDIA_TYPES.get(suffix, "application/octet-stream"),
                        headers={"Cache-Control": "public, max-age=3600"})


@app.get("/api/v1/projects/{project_id}/city/{part}")
def get_city(project_id: str, part: str, request: Request) -> Response:
    """A city part of the 3D twin: meta, buildings, roads, trees, grids or ortho.

    Models: twin_api.city.models. Examples: contracts/examples/city-*.json.
    """
    if part not in CITY_PARTS:
        raise HTTPException(status_code=404, detail="Unknown city part")
    body = _source(request).get_city(project_id, part)
    if body is None:
        raise HTTPException(status_code=404, detail="Unknown project or unbuilt city part")
    return Response(content=body, media_type="application/json",
                    headers={"Cache-Control": "public, max-age=300"})
