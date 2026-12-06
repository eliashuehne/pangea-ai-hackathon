"""The write path of the revision history: commits, refs and the record of each import.

Every function takes an open connection and runs inside the caller's transaction, so a
commit, its patch rows and the branch move land together or not at all.
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterable, Literal

from sqlalchemy import insert, select, text, update
from sqlalchemy.engine import Connection

from ..db import commit_changes, commit_parents, commits, ref_log, refs, revision_assets, revision_layers, revisions
from . import hashing, query
from .objects import (
    Entries,
    FeatureVersion,
    bucket_members,
    get_tree,
    make_version,
    put_blob,
    put_blob_ref,
    put_features,
    put_trees,
    versions_from_features,
    write_full_layer,
    write_layer,
)

BASELINE = "baseline"
PROPOSAL_PREFIX = "proposals/"
REF_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]*(/[a-z0-9][a-z0-9._-]*)*$")
LAYER_KEY = re.compile(r"^[a-z0-9][a-z0-9._-]{0,79}$")
AuthorKind = Literal["human", "agent", "pipeline"]


class HistoryError(Exception):
    """A write the history refuses; the message says why."""


class StaleBase(HistoryError):
    """The branch moved since the base commit the caller worked from."""

    def __init__(self, head: bytes) -> None:
        super().__init__("branch moved")
        self.head = head


class Conflict(HistoryError):
    """A change names a version of a feature that is not the one at the base commit."""


@dataclass(frozen=True)
class Author:
    kind: AuthorKind
    name: str


PIPELINE = Author("pipeline", "worker")


@dataclass
class FeatureChange:
    op: Literal["add", "modify", "delete"]
    layer: str
    feature_id: str | None = None
    base_version: bytes | None = None  # required for modify and delete
    geometry: dict[str, Any] | None = None
    properties: dict[str, Any] = field(default_factory=dict)
    layer_title: str | None = None  # title of a layer the change creates


# --- commits -------------------------------------------------------------------------

def write_commit(connection: Connection, project_id: str, *, tree: bytes, parents: list[bytes],
                 author: Author, message: str, receipt_ids: Iterable[str] = (), job_id: str | None = None,
                 revision: int | None = None, created_at: datetime | None = None) -> bytes:
    """Insert a commit with its parents and its patch against the first parent."""
    created_at = created_at or datetime.now(timezone.utc)
    receipts = sorted(set(receipt_ids))
    digest = hashing.commit_hash(tree=tree, parents=parents, author_kind=author.kind, author=author.name,
                                 created_at=created_at, message=message, receipt_ids=receipts,
                                 revision=revision)
    parent_tree = None
    if parents:
        parent_tree = connection.scalar(select(commits.c.tree_hash).where(
            commits.c.project_id == project_id, commits.c.hash == parents[0]))
        parent_tree = bytes(parent_tree) if parent_tree is not None else None
    changes = query.diff_trees(connection, project_id, parent_tree, tree)
    connection.execute(insert(commits).values(
        project_id=project_id, hash=digest, tree_hash=tree, author_kind=author.kind, author=author.name,
        job_id=job_id, message=message, created_at=created_at, change_count=len(changes),
        receipt_ids=receipts, revision=revision,
    ))
    if parents:
        connection.execute(insert(commit_parents), [
            {"project_id": project_id, "commit_hash": digest, "ord": i, "parent_hash": p}
            for i, p in enumerate(parents)
        ])
    rows = [{"project_id": project_id, "commit_hash": digest, "path": c.path, "op": c.op,
             "old_hash": c.old, "new_hash": c.new} for c in changes]
    for start in range(0, len(rows), 5000):
        connection.execute(insert(commit_changes), rows[start:start + 5000])
    return digest


# --- refs ----------------------------------------------------------------------------

def _log_move(connection: Connection, project_id: str, name: str, old: bytes | None, new: bytes,
              actor: Author, reason: str) -> None:
    connection.execute(insert(ref_log).values(project_id=project_id, name=name, old_hash=old, new_hash=new,
                                              actor_kind=actor.kind, actor=actor.name, reason=reason))


def create_ref(connection: Connection, project_id: str, name: str, kind: Literal["branch", "tag"],
               target: bytes, actor: Author, *, title: str | None = None, reason: str = "create") -> None:
    if not REF_NAME.match(name):
        raise HistoryError(f"invalid ref name {name!r}")
    if query.get_ref(connection, project_id, name) is not None:
        raise HistoryError(f"ref {name} exists")
    connection.execute(insert(refs).values(project_id=project_id, name=name, kind=kind, commit_hash=target,
                                           title=title))
    _log_move(connection, project_id, name, None, target, actor, reason)


def move_branch(connection: Connection, project_id: str, name: str, expected: bytes, new: bytes,
                actor: Author, reason: str = "commit") -> None:
    """Compare-and-swap: moves the branch only if it still points at ``expected``."""
    moved = connection.execute(
        update(refs).where(refs.c.project_id == project_id, refs.c.name == name, refs.c.kind == "branch",
                           refs.c.commit_hash == expected)
        .values(commit_hash=new, updated_at=datetime.now(timezone.utc))
    ).rowcount
    if moved != 1:
        current = query.get_ref(connection, project_id, name)
        if current is None or current["kind"] != "branch":
            raise HistoryError(f"no branch {name}")
        raise StaleBase(bytes(current["commit_hash"]))
    _log_move(connection, project_id, name, expected, new, actor, reason)


def _lock_branch(connection: Connection, project_id: str, name: str) -> dict[str, Any] | None:
    row = connection.execute(
        select(refs).where(refs.c.project_id == project_id, refs.c.name == name).with_for_update()
    ).mappings().first()
    return dict(row) if row else None


# --- patch commits -------------------------------------------------------------------

def commit_patch(connection: Connection, project_id: str, branch: str, base: bytes,
                 changes: list[FeatureChange], author: Author, message: str, *,
                 receipt_ids: Iterable[str] = (), job_id: str | None = None) -> tuple[bytes, list[str]]:
    """Apply feature changes to the state at ``base`` and commit them on ``branch``.

    ``base`` must be the branch head (StaleBase otherwise). Each modify and delete names the
    version it replaces (Conflict otherwise). Returns the new commit and the ids of added
    features, in the order of the changes.
    """
    if not changes:
        raise HistoryError("a commit needs at least one change")
    if not message.strip():
        raise HistoryError("a commit needs a message")
    ref = _lock_branch(connection, project_id, branch)
    if ref is None or ref["kind"] != "branch":
        raise HistoryError(f"no branch {branch}")
    if bytes(ref["commit_hash"]) != base:
        raise StaleBase(bytes(ref["commit_hash"]))
    root = query.root_of(connection, project_id, base)

    by_layer: dict[str, list[FeatureChange]] = {}
    for change in changes:
        by_layer.setdefault(change.layer, []).append(change)
    root_entries: Entries = dict(root.entries)
    added_ids: list[str] = []
    for layer_key, layer_changes in by_layer.items():
        name = f"{query.LAYER_PREFIX}{layer_key}"
        layer_tree = get_tree(connection, project_id, root_entries[name][1]) if name in root_entries else None
        new_hash, added = _apply_layer(connection, project_id, layer_key, layer_tree, layer_changes)
        added_ids += added
        root_entries[name] = ("tree", new_hash)
    new_root = put_trees(connection, project_id, [("root", {}, root_entries)])[0]
    commit = write_commit(connection, project_id, tree=new_root, parents=[base], author=author,
                          message=message, receipt_ids=receipt_ids, job_id=job_id)
    move_branch(connection, project_id, branch, base, commit, author)
    return commit, added_ids


def _apply_layer(connection: Connection, project_id: str, key: str, layer, changes: list[FeatureChange]) -> tuple[bytes, list[str]]:
    if layer is None and not LAYER_KEY.match(key):
        raise HistoryError(f"invalid layer key {key!r}")
    ids: list[str] = []
    for change in changes:
        if change.op == "add":
            change.feature_id = change.feature_id or str(uuid.uuid4())
            ids.append(change.feature_id)
        elif not change.feature_id or change.base_version is None:
            raise HistoryError(f"{change.op} needs feature_id and base_version")
    if len({c.feature_id for c in changes}) != len(changes):
        raise HistoryError("a commit changes each feature at most once")

    touched = {hashing.bucket_of(c.feature_id) for c in changes}
    buckets = bucket_members(connection, project_id, layer, touched) if layer else {b: {} for b in touched}
    versions: list[FeatureVersion] = []
    delta = 0
    for change in changes:
        bucket = buckets[hashing.bucket_of(change.feature_id)]
        current = bucket.get(change.feature_id)
        if change.op == "add":
            if current is not None:
                raise Conflict(f"feature {change.feature_id} exists in {key}")
        elif current is None or current[1] != change.base_version:
            raise Conflict(f"feature {change.feature_id} in {key} is not at version {change.base_version.hex()}")
        if change.op == "delete":
            del bucket[change.feature_id]
            delta -= 1
            continue
        if not change.geometry:
            raise HistoryError(f"{change.op} of {change.feature_id} needs a geometry")
        version = make_version(change.feature_id, change.geometry, change.properties)
        versions.append(version)
        bucket[change.feature_id] = ("feature", version.hash)
        delta += 1 if change.op == "add" else 0
    put_features(connection, project_id, versions)
    if layer is None:
        title = next((c.layer_title for c in changes if c.layer_title), None) or key
        meta = {"title": title, "receipt_ids": [], "feature_count": delta}
        keep: Entries = {}
    else:
        meta = {**layer.meta, "feature_count": int(layer.meta.get("feature_count", 0)) + delta}
        keep = layer.entries
    return write_layer(connection, project_id, meta, buckets, keep), ids


# --- full-state proposal commits -----------------------------------------------------

def commit_state(connection: Connection, project_id: str, branch: str, base: bytes, *,
                 layers: dict[str, list[dict[str, Any]]],
                 blobs: dict[str, tuple[bytes, str]],
                 author: Author, message: str,
                 receipt_ids: Iterable[str] = ()) -> bytes:
    """Write a whole proposal state (feature layers plus inline blobs) as a commit on
    ``branch`` on top of ``base``.

    ``base`` must be the branch head (StaleBase otherwise); when the branch does not
    exist it is created at ``base`` first. ``layers`` maps a layer key to a list of
    feature dicts (``geometry`` + ``properties``); ``blobs`` maps a root entry name
    such as ``blobs/proposal.state`` to ``(body, media_type)`` stored inline in the
    blobs table. Returns the new commit hash.
    """
    if not branch.startswith(PROPOSAL_PREFIX):
        raise HistoryError(f"branch {branch} is not under {PROPOSAL_PREFIX}")
    if not message.strip():
        raise HistoryError("a commit needs a message")
    ref = _lock_branch(connection, project_id, branch)
    if ref is None:
        create_ref(connection, project_id, branch, "branch", base, author, reason="create")
        ref = _lock_branch(connection, project_id, branch)
    if ref["kind"] != "branch":
        raise HistoryError(f"{branch} is not a branch")
    if bytes(ref["commit_hash"]) != base:
        raise StaleBase(bytes(ref["commit_hash"]))
    root = query.root_of(connection, project_id, base)
    root_entries: Entries = dict(root.entries)
    for layer_key, feats in layers.items():
        if not LAYER_KEY.match(layer_key):
            raise HistoryError(f"invalid layer key {layer_key!r}")
        versions = versions_from_features(
            (f.get("geometry"), f.get("properties") or {}) for f in feats)
        meta = {"title": layer_key, "receipt_ids": sorted(set(receipt_ids))}
        root_entries[f"{query.LAYER_PREFIX}{layer_key}"] = (
            "tree", write_full_layer(connection, project_id, meta, versions))
    for name, (body, media_type) in blobs.items():
        root_entries[name] = ("blob", put_blob(connection, project_id, body, media_type))
    new_root = put_trees(connection, project_id, [("root", {}, root_entries)])[0]
    commit = write_commit(connection, project_id, tree=new_root, parents=[base],
                          author=author, message=message, receipt_ids=receipt_ids)
    move_branch(connection, project_id, branch, base, commit, author)
    return commit


# --- imports -------------------------------------------------------------------------

def revision_commit(connection: Connection, project_id: str, revision: int) -> bytes | None:
    """The newest commit that records ``revision``."""
    found = connection.scalar(
        select(commits.c.hash).where(commits.c.project_id == project_id, commits.c.revision == revision)
        .order_by(commits.c.created_at.desc()).limit(1)
    )
    return bytes(found) if found is not None else None


_REVISION_FEATURES = text(
    "SELECT ST_AsGeoJSON(geom, 7) AS g, properties AS p FROM features "
    "WHERE project_id = :p AND revision = :r AND layer = :k ORDER BY seq"
)


def record_revision(connection: Connection, project_id: str, revision: int, *,
                    author: Author = PIPELINE) -> bytes:
    """Record a published revision as a commit on ``baseline`` and tag it ``baseline/r<n>``.

    Reads the revision's layers, features and grid files from the revision tables, builds
    the state, and commits it on top of the current baseline head (the first commit
    creates the branch). A revision that is already recorded with the same state returns
    its commit. A revision whose rows changed after it was recorded (a data migration that
    adds layers to it) gets a second commit; its tag stays on the first one.
    """
    existing = revision_commit(connection, project_id, revision)
    rev = connection.execute(select(revisions).where(revisions.c.project_id == project_id,
                                                     revisions.c.revision == revision)).mappings().first()
    if rev is None:
        raise HistoryError(f"{project_id} has no revision {revision}")

    root_entries: Entries = {}
    layers = connection.execute(
        select(revision_layers).where(revision_layers.c.project_id == project_id,
                                      revision_layers.c.revision == revision).order_by(revision_layers.c.key)
    ).mappings().all()
    for layer in layers:
        rows = connection.execute(_REVISION_FEATURES, {"p": project_id, "r": revision, "k": layer["key"]})
        versions = versions_from_features((json.loads(g), p) for g, p in rows)
        meta = {"title": layer["title"], "receipt_ids": sorted(layer["receipt_ids"] or [])}
        root_entries[f"{query.LAYER_PREFIX}{layer['key']}"] = (
            "tree", write_full_layer(connection, project_id, meta, versions))

    assets = connection.execute(
        select(revision_assets).where(revision_assets.c.project_id == project_id,
                                      revision_assets.c.revision == revision).order_by(revision_assets.c.key)
    ).mappings().all()
    for asset in assets:
        blob = put_blob_ref(connection, project_id, asset["sha256"], asset["media_type"], asset["bytes"])
        meta = {"title": asset["title"], "kind": asset["kind"], "media_type": asset["media_type"],
                "bytes": asset["bytes"], "receipt_ids": sorted(asset["receipt_ids"] or []), "meta": asset["meta"]}
        asset_tree = put_trees(connection, project_id, [("asset", meta, {"data": ("blob", blob)})])[0]
        root_entries[f"{query.GRID_PREFIX}{asset['key']}"] = ("tree", asset_tree)

    root = put_trees(connection, project_id, [("root", {}, root_entries)])[0]
    if existing is not None:
        recorded = connection.scalar(select(commits.c.tree_hash).where(
            commits.c.project_id == project_id, commits.c.hash == existing))
        if bytes(recorded) == root:
            return existing
    head = _lock_branch(connection, project_id, BASELINE)
    if existing is not None and head is not None:
        head_revision = connection.scalar(select(commits.c.revision).where(
            commits.c.project_id == project_id, commits.c.hash == head["commit_hash"]))
        if head_revision != revision:
            # Only the revision at the head of baseline is recorded again; an older one
            # keeps its commit, so baseline never moves back to an older state.
            return existing
    parents = [bytes(head["commit_hash"])] if head else []
    message = (f"Import revision {revision}" if existing is None
               else f"Record revision {revision} again: its rows changed after it was recorded")
    commit = write_commit(
        connection, project_id, tree=root, parents=parents, author=author, message=message,
        receipt_ids=rev["receipt_ids"] or [], job_id=rev["job_id"], revision=revision,
        created_at=rev["created_at"] if existing is None else None,
    )
    if head is None:
        create_ref(connection, project_id, BASELINE, "branch", commit, author, title="Today (imported data)")
    else:
        move_branch(connection, project_id, BASELINE, parents[0], commit, author, reason="import")
    tag = f"{BASELINE}/r{revision}"
    if query.get_ref(connection, project_id, tag) is None:
        create_ref(connection, project_id, tag, "tag", commit, author, title=f"Revision {revision}")
    return commit
