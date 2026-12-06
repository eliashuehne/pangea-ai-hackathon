"""Revision assets: the export_grid GeoTIFFs of a project's current revision.

GET /api/v1/projects/{id}/assets lists them; GET .../assets/{key} sends the file.
The list gives each asset an href that carries its SHA-256 (``?v=``); a request with
the current SHA-256 is cached as immutable, any other request is revalidated by ETag.
Model: AssetList. Example: contracts/examples/asset-list.json.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from .sources import AssetInfo, DataSource

router = APIRouter(prefix="/api/v1")

IMMUTABLE = "public, max-age=31536000, immutable"
REVALIDATE = "public, no-cache"


class Asset(AssetInfo):
    href: str


class AssetList(BaseModel):
    source: str
    assets: list[Asset]


def _source(request: Request) -> DataSource:
    return request.app.state.source


def _href(project_id: str, info: AssetInfo) -> str:
    return f"/api/v1/projects/{project_id}/assets/{info.key}?v={info.sha256}"


@router.get("/projects/{project_id}/assets")
def list_assets(project_id: str, request: Request) -> AssetList:
    source = _source(request)
    assets = source.list_assets(project_id)
    if assets is None:
        raise HTTPException(status_code=404, detail="Unknown project")
    return AssetList(source=source.name, assets=[
        Asset(**info.model_dump(), href=_href(project_id, info)) for info in assets
    ])


@router.get("/projects/{project_id}/assets/{key}")
def get_asset(project_id: str, key: str, request: Request, v: str | None = None) -> Response:
    found = _source(request).asset_path(project_id, key)
    if found is None:
        raise HTTPException(status_code=404, detail="Unknown or unstored asset")
    info, path = found
    etag = f'"{info.sha256}"'
    headers = {"ETag": etag, "Cache-Control": IMMUTABLE if v == info.sha256 else REVALIDATE}
    if etag in [t.strip() for t in request.headers.get("if-none-match", "").split(",")]:
        return Response(status_code=304, headers=headers)
    suffix = ".tif" if info.media_type == "image/tiff" else ""
    return FileResponse(path, media_type=info.media_type, headers=headers,
                        filename=f"{project_id}-{key}{suffix}", content_disposition_type="inline")
