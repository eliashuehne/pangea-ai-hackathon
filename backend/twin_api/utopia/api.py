"""GET /api/v1/projects/{project_id}/utopia: the utopia draft of the current revision with both scores."""

from __future__ import annotations

import threading
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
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
    # When the scene shows its own geometry; the player of Save the city waits 5.5 s by default.
    reveal_s: float | None = None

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
_running: dict[tuple[str, Any], Future] = {}
_lock = threading.Lock()
# One draft at a time: a large city takes minutes on the two cores of the server.
_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="utopia")


def _revision(source, project_id: str):
    if isinstance(source, PostGISSource):
        with source.engine.connect() as connection:
            return connection.scalar(select(projects.c.current_revision).where(projects.c.id == project_id))
    return None


def _build(source, project_id: str, revision) -> dict[str, Any]:
    return {**build_utopia(source, project_id), "revision": revision}


@router.get("/utopia", response_model=Utopia, response_model_by_alias=True,
            responses={202: {"description": "The draft is being computed; ask again."}})
def utopia(project_id: str, request: Request, wait_s: float = 20.0):
    """The draft of the current revision. A large city answers 202 until the draft is computed."""
    source = request.app.state.source
    revision = _revision(source, project_id)
    key = (project_id, revision)
    with _lock:
        cached = _cache.get(key)
        job = _running.get(key)
        if cached is None and job is None:
            job = _running[key] = _pool.submit(_build, source, project_id, revision)
    if cached is not None:
        return cached
    try:
        result = job.result(timeout=max(0.0, min(wait_s, 50.0)))
    except TimeoutError:
        return JSONResponse(status_code=202, content={"status": "computing", "project_id": project_id})
    except MissingInputs as exc:
        with _lock:
            _running.pop(key, None)
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except Exception:
        with _lock:
            _running.pop(key, None)
        raise
    with _lock:
        _cache[key] = result
        _running.pop(key, None)
    return result
