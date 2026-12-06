"""GET /api/v1/projects/{project_id}/utopia: the utopia draft of the current revision with both scores."""

from __future__ import annotations

import threading
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..db import projects
from ..save_city.evaluate import MissingInputs
from ..save_city.models import Scene
from ..sources import PostGISSource
from .build import build_utopia

router = APIRouter(prefix="/api/v1/projects/{project_id}", tags=["utopia"])


class ScorePart(BaseModel):
    key: str
    label: str
    today: float
    utopia: float
    receipt_ids: list[str]


class Score(BaseModel):
    today: float | None
    utopia: float | None
    parts: list[ScorePart]


class SceneTiming(BaseModel):
    duration_s: float | None = None
    in_: Literal["move", "cut", "dissolve", "wipe"] | None = Field(default=None, alias="in")
    in_s: float | None = None

    model_config = {"populate_by_name": True}


class Utopia(BaseModel):
    project_id: str
    revision: int | None = None
    livability: Score
    resilience: Score
    outputs: dict[str, float | int | None]
    scenes: list[Scene]
    flight: dict[str, SceneTiming]
    receipt_ids: list[str]
    limitations: list[str]


_cache: dict[tuple[str, Any], dict[str, Any]] = {}
_lock = threading.Lock()


def _revision(source, project_id: str):
    if isinstance(source, PostGISSource):
        with source.engine.connect() as connection:
            return connection.scalar(select(projects.c.current_revision).where(projects.c.id == project_id))
    return None


@router.get("/utopia", response_model=Utopia, response_model_by_alias=True)
def utopia(project_id: str, request: Request) -> dict[str, Any]:
    source = request.app.state.source
    revision = _revision(source, project_id)
    key = (project_id, revision)
    with _lock:
        cached = _cache.get(key)
    if cached is not None:
        return cached
    try:
        result = {**build_utopia(source, project_id), "revision": revision}
    except MissingInputs as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    with _lock:
        _cache[key] = result
    return result
