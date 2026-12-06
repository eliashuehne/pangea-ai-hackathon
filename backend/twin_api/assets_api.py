"""Revision assets: the export_grid GeoTIFFs of a project's current revision.

GET /api/v1/projects/{id}/assets lists them; GET .../assets/{key} sends the file.
PUT /api/v1/projects/{id}/thumbnail stores the 3D preview that the twin captures for the
project gallery as the asset "thumbnail" of the current revision (PostGIS source only).
The list gives each asset an href that carries its SHA-256 (``?v=``); a request with
the current SHA-256 is cached as immutable, any other request is revalidated by ETag.
Model: AssetList. Example: contracts/examples/asset-list.json.
"""

from __future__ import annotations

import os
import re
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from .db import projects, revision_assets
from .sources import THUMBNAIL_KEY, AssetInfo, DataSource, PostGISSource
from .storage import default_storage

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


# Image types the gallery accepts, by their first bytes.
_IMAGE_MAGIC = {
    "image/webp": lambda b: b[:4] == b"RIFF" and b[8:12] == b"WEBP",
    "image/jpeg": lambda b: b[:3] == b"\xff\xd8\xff",
    "image/png": lambda b: b[:8] == b"\x89PNG\r\n\x1a\n",
}
THUMBNAIL_MAX_BYTES = 1_500_000


@router.put("/projects/{project_id}/thumbnail", status_code=204)
async def put_thumbnail(
    project_id: str, request: Request, view: str | None = None, revision: int | None = None,
    build: str | None = None,
) -> Response:
    """Store the twin's 3D preview of the current revision. A new upload replaces the old one."""
    source = _source(request)
    if not isinstance(source, PostGISSource):
        raise HTTPException(status_code=409, detail="Thumbnails are stored only with TWIN_DATA_SOURCE=postgis")
    if build is not None and not re.fullmatch(r"[0-9a-zA-Z._-]{1,64}", build):
        raise HTTPException(status_code=422, detail="build must match [0-9a-zA-Z._-], up to 64 chars")
    media_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if media_type not in _IMAGE_MAGIC:
        raise HTTPException(status_code=415, detail="Send image/webp, image/jpeg or image/png")
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > THUMBNAIL_MAX_BYTES:
            raise HTTPException(status_code=413, detail=f"Thumbnail is larger than {THUMBNAIL_MAX_BYTES} bytes")
    if not _IMAGE_MAGIC[media_type](bytes(body[:16])):
        raise HTTPException(status_code=415, detail=f"Body is not {media_type}")

    with source.engine.connect() as connection:
        current = connection.execute(
            select(projects.c.current_revision).where(projects.c.id == project_id)
        ).first()
    if current is None:
        raise HTTPException(status_code=404, detail="Unknown project")
    if current[0] is None:
        raise HTTPException(status_code=409, detail="The project has no imported revision yet")

    if revision is not None and revision != current[0]:
        raise HTTPException(status_code=409, detail="The current revision changed before preview capture")

    fd, tmp = tempfile.mkstemp(prefix="thumb-")
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(body)
        stored = default_storage().put(Path(tmp))
    finally:
        Path(tmp).unlink(missing_ok=True)
    values = {
        "kind": "thumbnail", "title": "3D preview", "storage_key": stored.key, "media_type": media_type,
        "bytes": stored.bytes, "sha256": stored.sha256, "receipt_ids": [],
        "meta": {
            "captured_at": datetime.now(UTC).isoformat(timespec="seconds"),
            **({"view": "city-center"} if view == "city-center" else {}),
            **({"build": build} if build is not None else {}),
        },
    }
    statement = insert(revision_assets).values(
        project_id=project_id, revision=current[0], key=THUMBNAIL_KEY, **values,
    )
    with source.engine.begin() as connection:
        connection.execute(statement.on_conflict_do_update(
            index_elements=[revision_assets.c.project_id, revision_assets.c.revision, revision_assets.c.key],
            set_=values,
        ))
    return Response(status_code=204)
