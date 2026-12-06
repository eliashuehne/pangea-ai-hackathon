"""Read the baseline snapshot underlying a saved flight."""

from fastapi import APIRouter, HTTPException, Request, Response

from ..city.models import CITY_PARTS
from ..sources import PostGISSource
from .snapshot import RevisionSource

router = APIRouter(prefix="/projects/{project_id}/save-city/baseline/{revision}")


def _snapshot(request: Request, project_id: str, revision: int) -> RevisionSource:
    source = request.app.state.source
    if not isinstance(source, PostGISSource):
        raise HTTPException(409, "Saved flights require revision history.")
    return RevisionSource(source.engine, project_id, revision)


@router.get("/city/{part}")
def city_part(project_id: str, revision: int, part: str, request: Request) -> Response:
    if part not in CITY_PARTS:
        raise HTTPException(404, "Unknown city part.")
    body = _snapshot(request, project_id, revision).get_city(project_id, part)
    if body is None:
        raise HTTPException(404, "Unknown baseline or unbuilt city part.")
    return Response(body, media_type="application/json")


@router.get("/city/ortho/{name}")
def city_photo(project_id: str, revision: int, name: str, request: Request) -> Response:
    body = _snapshot(request, project_id, revision).get_city_asset(project_id, name)
    if body is None:
        raise HTTPException(404, "Unknown baseline photo.")
    media_type = "image/png" if name.endswith(".png") else "image/jpeg"
    return Response(body, media_type=media_type)


@router.get("/layers/{key}")
def layer(project_id: str, revision: int, key: str, request: Request) -> dict:
    body = _snapshot(request, project_id, revision).get_layer(project_id, key)
    if body is None:
        raise HTTPException(404, "Unknown baseline or unbuilt layer.")
    return body


@router.get("/numbers")
def numbers(project_id: str, revision: int, request: Request, verified_only: bool = False) -> dict:
    source = _snapshot(request, project_id, revision)
    rows = source.list_numbers(project_id)
    if rows is None:
        raise HTTPException(404, "Unknown baseline.")
    return {"source": source.name, "numbers": [row for row in rows if row.verified or not verified_only]}
