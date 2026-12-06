"""HTTP interface of the revision history (docs/design/revision-history.md, section 14).

Refs, commits, patches, comparisons and the contents of any state, under
``/api/v1/projects/{id}/``. Needs the ``postgis`` data source; with the fixture source
every endpoint answers 409. Hashes travel as lowercase hex; any unique prefix of at
least 8 characters is accepted where a commit is named. Examples: contracts/examples/history-*.json.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import DataError, InternalError

from ..db import projects
from ..sources import PostGISSource
from . import commits as write
from . import query
from .query import Change

router = APIRouter(prefix="/api/v1/projects/{project_id}")


# --- models --------------------------------------------------------------------------

class Author(BaseModel):
    kind: Literal["human", "agent", "pipeline"]
    name: str = Field(min_length=1, max_length=200)


class WriterAuthor(Author):
    """Who writes through the API: a person (GitHub login) or an agent (session id)."""

    kind: Literal["human", "agent"]


class CommitInfo(BaseModel):
    hash: str
    tree: str
    parents: list[str]
    author: Author
    # True for a commit by a person or an agent; such a commit on baseline is a manual
    # correction without a source receipt (decision 4 of the design).
    manual: bool
    message: str
    created_at: datetime
    change_count: int
    receipt_ids: list[str]
    revision: int | None
    refs: list[str]


class RefInfo(BaseModel):
    name: str
    kind: Literal["branch", "tag"]
    commit: str
    title: str | None
    created_at: datetime
    updated_at: datetime


class RefList(BaseModel):
    refs: list[RefInfo]


class RefCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    kind: Literal["branch", "tag"] = "branch"
    start: str = Field(default="baseline", description="Ref name or commit hash the new ref points at")
    title: str | None = Field(default=None, max_length=200)
    author: WriterAuthor


class CommitLog(BaseModel):
    ref: str
    commits: list[CommitInfo]


class ChangeInfo(BaseModel):
    path: str
    op: Literal["add", "modify", "delete"]
    layer: str | None
    feature_id: str | None
    old: str | None
    new: str | None
    old_feature: dict[str, Any] | None = None
    new_feature: dict[str, Any] | None = None


class ChangeList(BaseModel):
    commit: str
    total: int
    changes: list[ChangeInfo]


class FeatureChangeIn(BaseModel):
    op: Literal["add", "modify", "delete"]
    layer: str = Field(min_length=1, max_length=80)
    feature_id: str | None = Field(default=None, max_length=200)
    base_version: str | None = Field(default=None, description="Version hash being replaced (modify, delete)")
    geometry: dict[str, Any] | None = None
    properties: dict[str, Any] = Field(default_factory=dict)
    layer_title: str | None = Field(default=None, max_length=200)


class CommitCreate(BaseModel):
    branch: str
    base: str = Field(description="The branch head the changes were made against")
    message: str = Field(min_length=1, max_length=2000)
    author: WriterAuthor
    changes: list[FeatureChangeIn] = Field(min_length=1, max_length=5000)


class CommitCreated(BaseModel):
    commit: CommitInfo
    added_feature_ids: list[str]


class LayerDiff(BaseModel):
    key: str
    layer: Literal["add", "modify", "delete"] | None
    added: int
    modified: int
    deleted: int


class GridDiff(BaseModel):
    key: str
    op: Literal["add", "modify", "delete"]


class Comparison(BaseModel):
    base: str
    head: str
    base_commit: str
    head_commit: str
    layers: list[LayerDiff]
    grids: list[GridDiff]
    total: int
    changes: list[ChangeInfo]
    truncated: bool


class StateLayer(BaseModel):
    key: str
    hash: str
    title: str
    feature_count: int
    receipt_ids: list[str]


class StateGrid(BaseModel):
    key: str
    hash: str
    title: str
    kind: str
    media_type: str
    bytes: int
    receipt_ids: list[str]


class StateContents(BaseModel):
    ref: str
    commit: str
    layers: list[StateLayer]
    grids: list[StateGrid]


class FeatureHistoryEntry(BaseModel):
    commit: CommitInfo
    op: Literal["add", "modify", "delete"]
    old: str | None
    new: str | None
    feature: dict[str, Any] | None


class FeatureHistory(BaseModel):
    ref: str
    layer: str
    feature_id: str
    entries: list[FeatureHistoryEntry]


# --- helpers -------------------------------------------------------------------------

def _engine(request: Request) -> Engine:
    source = request.app.state.source
    if not isinstance(source, PostGISSource):
        raise HTTPException(status_code=409, detail="The revision history needs TWIN_DATA_SOURCE=postgis")
    return source.engine


def _require_project(connection: Connection, project_id: str) -> None:
    if connection.scalar(select(projects.c.id).where(projects.c.id == project_id)) is None:
        raise HTTPException(status_code=404, detail="Unknown project")


def _resolve(connection: Connection, project_id: str, rev: str) -> bytes:
    try:
        return query.resolve(connection, project_id, rev)
    except query.Ambiguous:
        raise HTTPException(status_code=400, detail=f"Commit prefix {rev} is ambiguous") from None
    except query.NotFound:
        raise HTTPException(status_code=404, detail=f"Unknown ref or commit {rev}") from None


def _hex(value: bytes | None) -> str | None:
    return value.hex() if value is not None else None


def _parse_hash(value: str | None, what: str) -> bytes | None:
    if value is None:
        return None
    try:
        digest = bytes.fromhex(value)
    except ValueError:
        raise HTTPException(status_code=422, detail=f"{what} must be a hex hash") from None
    if len(digest) != 32:
        raise HTTPException(status_code=422, detail=f"{what} must be a full 64-character hash")
    return digest


def _commit_info(row: dict[str, Any]) -> CommitInfo:
    return CommitInfo(
        hash=bytes(row["hash"]).hex(), tree=bytes(row["tree_hash"]).hex(),
        parents=[p.hex() for p in row["parents"]],
        author=Author(kind=row["author_kind"], name=row["author"]), manual=row["author_kind"] != "pipeline",
        message=row["message"], created_at=row["created_at"], change_count=row["change_count"],
        receipt_ids=list(row["receipt_ids"]), revision=row["revision"], refs=row["refs"],
    )


def _ref_info(row: dict[str, Any]) -> RefInfo:
    return RefInfo(name=row["name"], kind=row["kind"], commit=bytes(row["commit_hash"]).hex(), title=row["title"],
                   created_at=row["created_at"], updated_at=row["updated_at"])


def _change_info(connection: Connection, project_id: str, change: Change, geometry: bool) -> ChangeInfo:
    info = ChangeInfo(path=change.path, op=change.op, layer=change.layer, feature_id=change.feature_id,
                      old=_hex(change.old), new=_hex(change.new))
    if geometry and change.feature_id is not None:
        info.old_feature = query.feature_version(connection, project_id, change.old) if change.old else None
        info.new_feature = query.feature_version(connection, project_id, change.new) if change.new else None
    return info


def _author(author: Author) -> write.Author:
    return write.Author(author.kind, author.name)


# --- refs ----------------------------------------------------------------------------

@router.get("/refs")
def list_refs(project_id: str, request: Request) -> RefList:
    """Branches and tags of a project."""
    with _engine(request).connect() as connection:
        _require_project(connection, project_id)
        return RefList(refs=[_ref_info(r) for r in query.list_refs(connection, project_id)])


@router.post("/refs", status_code=201)
def create_ref(project_id: str, body: RefCreate, request: Request) -> RefInfo:
    """Start a branch (a proposal) or set a tag at a commit.

    ``baseline`` and the ``baseline/`` namespace belong to the import pipeline.
    """
    if body.name == write.BASELINE or body.name.startswith(f"{write.BASELINE}/"):
        raise HTTPException(status_code=422, detail="baseline and baseline/... are written by the import pipeline")
    with _engine(request).begin() as connection:
        _require_project(connection, project_id)
        target = _resolve(connection, project_id, body.start)
        try:
            write.create_ref(connection, project_id, body.name, body.kind, target, _author(body.author),
                             title=body.title)
        except write.HistoryError as exc:
            status = 409 if "exists" in str(exc) else 422
            raise HTTPException(status_code=status, detail=str(exc)) from None
        return _ref_info(query.get_ref(connection, project_id, body.name))


@router.get("/refs/{name:path}")
def get_ref(project_id: str, name: str, request: Request) -> RefInfo:
    with _engine(request).connect() as connection:
        _require_project(connection, project_id)
        row = query.get_ref(connection, project_id, name)
        if row is None:
            raise HTTPException(status_code=404, detail=f"Unknown ref {name}")
        return _ref_info(row)


# --- commits -------------------------------------------------------------------------

@router.get("/commits")
def commit_log(project_id: str, request: Request, ref: str = "baseline",
               limit: int = Query(default=50, ge=1, le=500)) -> CommitLog:
    """First-parent history of a ref or commit, newest first."""
    with _engine(request).connect() as connection:
        _require_project(connection, project_id)
        start = _resolve(connection, project_id, ref)
        return CommitLog(ref=ref, commits=[_commit_info(r) for r in query.log(connection, project_id, start, limit)])


@router.post("/commits", status_code=201)
def create_commit(project_id: str, body: CommitCreate, request: Request):
    """Commit feature changes on a branch.

    ``base`` must be the branch head: a stale base answers 409 with the current head, so
    the client can re-apply its changes. Each modify and delete names the version it
    replaces (409 when the feature is at another version). Tags cannot be committed to.
    """
    base = _parse_hash(body.base, "base")
    changes = [
        write.FeatureChange(op=c.op, layer=c.layer, feature_id=c.feature_id,
                            base_version=_parse_hash(c.base_version, "base_version"),
                            geometry=c.geometry, properties=c.properties, layer_title=c.layer_title)
        for c in body.changes
    ]
    engine = _engine(request)
    try:
        with engine.begin() as connection:
            _require_project(connection, project_id)
            commit, added = write.commit_patch(connection, project_id, body.branch, base, changes,
                                               _author(body.author), body.message)
            info = _commit_info(query.commit_row(connection, project_id, commit))
    except write.StaleBase as exc:
        return JSONResponse(status_code=409, content={"detail": "The branch moved; re-apply the changes on its head",
                                                      "head": exc.head.hex()})
    except write.Conflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except write.HistoryError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except ValueError as exc:  # not a GeoJSON geometry
        raise HTTPException(status_code=422, detail=f"Invalid geometry: {exc}") from None
    except (DataError, InternalError) as exc:  # PostGIS refused the geometry
        raise HTTPException(status_code=422, detail=f"Invalid geometry: {exc.orig}") from None
    return CommitCreated(commit=info, added_feature_ids=added)


@router.get("/commits/{commit}")
def get_commit(project_id: str, commit: str, request: Request) -> CommitInfo:
    with _engine(request).connect() as connection:
        _require_project(connection, project_id)
        return _commit_info(query.commit_row(connection, project_id, _resolve(connection, project_id, commit)))


@router.get("/commits/{commit}/changes")
def commit_changes(project_id: str, commit: str, request: Request, layer: str | None = None,
                   geometry: bool = False, limit: int = Query(default=1000, ge=1, le=10000),
                   offset: int = Query(default=0, ge=0)) -> ChangeList:
    """The patch of a commit against its first parent."""
    with _engine(request).connect() as connection:
        _require_project(connection, project_id)
        digest = _resolve(connection, project_id, commit)
        total, changes = query.stored_changes(connection, project_id, digest, layer=layer, limit=limit, offset=offset)
        return ChangeList(commit=digest.hex(), total=total,
                          changes=[_change_info(connection, project_id, c, geometry) for c in changes])


# --- compare -------------------------------------------------------------------------

@router.get("/compare")
def compare(project_id: str, request: Request, head: str, base: str = "baseline", layer: str | None = None,
            geometry: bool = False, limit: int = Query(default=1000, ge=0, le=10000)) -> Comparison:
    """Feature-level differences between two states (refs or commits), per layer."""
    with _engine(request).connect() as connection:
        _require_project(connection, project_id)
        a, b = _resolve(connection, project_id, base), _resolve(connection, project_id, head)
        root_a = query.root_of(connection, project_id, a).hash
        root_b = query.root_of(connection, project_id, b).hash
        changes = query.diff_trees(connection, project_id, root_a, root_b, layer=layer)
        layers: dict[str, LayerDiff] = {}
        grids: list[GridDiff] = []
        for c in changes:
            if c.layer is None:
                # Blob entries (for example blobs/proposal.state) keep their full path.
                key = c.path[len(query.GRID_PREFIX):] if c.path.startswith(query.GRID_PREFIX) else c.path
                grids.append(GridDiff(key=key, op=c.op))
                continue
            entry = layers.setdefault(c.layer, LayerDiff(key=c.layer, layer=None, added=0, modified=0, deleted=0))
            if c.feature_id is None:
                entry.layer = c.op
            elif c.op == "add":
                entry.added += 1
            elif c.op == "modify":
                entry.modified += 1
            else:
                entry.deleted += 1
        return Comparison(
            base=base, head=head, base_commit=a.hex(), head_commit=b.hex(),
            layers=sorted(layers.values(), key=lambda d: d.key), grids=grids, total=len(changes),
            changes=[_change_info(connection, project_id, c, geometry) for c in changes[:limit]],
            truncated=len(changes) > limit,
        )


# --- state contents ------------------------------------------------------------------

@router.get("/state")
def state(project_id: str, request: Request, ref: str = "baseline") -> StateContents:
    """Layers and grid files of the state at a ref or commit."""
    with _engine(request).connect() as connection:
        _require_project(connection, project_id)
        digest = _resolve(connection, project_id, ref)
        contents = query.state_contents(connection, project_id, digest)
        return StateContents(
            ref=ref, commit=digest.hex(),
            layers=[StateLayer(key=lay["key"], hash=lay["hash"].hex(), title=lay.get("title", lay["key"]),
                               feature_count=lay.get("feature_count", 0), receipt_ids=lay.get("receipt_ids", []))
                    for lay in contents["layers"]],
            grids=[StateGrid(key=g["key"], hash=g["hash"].hex(), title=g.get("title", g["key"]),
                             kind=g.get("kind", "grid"), media_type=g.get("media_type", ""),
                             bytes=g.get("bytes", 0), receipt_ids=g.get("receipt_ids", []))
                   for g in contents["grids"]],
        )


@router.get("/state/layers/{key}")
def state_layer(project_id: str, key: str, request: Request, ref: str = "baseline") -> dict[str, Any]:
    """One layer of a state as a GeoJSON FeatureCollection; each feature's ``id`` is its stable id."""
    with _engine(request).connect() as connection:
        _require_project(connection, project_id)
        body = query.layer_geojson(connection, project_id, _resolve(connection, project_id, ref), key)
        if body is None:
            raise HTTPException(status_code=404, detail=f"No layer {key} at {ref}")
        return body


@router.get("/state/layers/{key}/features/{feature_id}/history")
def feature_history(project_id: str, key: str, feature_id: str, request: Request, ref: str = "baseline",
                    limit: int = Query(default=50, ge=1, le=500)) -> FeatureHistory:
    """Every commit reachable from a ref that added, changed or deleted one feature, newest first."""
    with _engine(request).connect() as connection:
        _require_project(connection, project_id)
        start = _resolve(connection, project_id, ref)
        entries = [
            FeatureHistoryEntry(commit=_commit_info(row), op=c.op, old=_hex(c.old), new=_hex(c.new),
                                feature=query.feature_version(connection, project_id, c.new) if c.new else None)
            for row, c in query.feature_history(connection, project_id, start, key, feature_id, limit)
        ]
        return FeatureHistory(ref=ref, layer=key, feature_id=feature_id, entries=entries)
