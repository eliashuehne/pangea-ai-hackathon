"""Reads of the revision history: refs, commits, log, changes, compare, state contents."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.engine import Connection

from ..db import commit_changes, commit_parents, commits, refs
from .objects import Tree, bucket_members, get_tree, get_trees

HEX = re.compile(r"^[0-9a-f]{8,64}$")
LAYER_PREFIX = "layers/"
GRID_PREFIX = "grids/"


class NotFound(LookupError):
    pass


class Ambiguous(LookupError):
    pass


@dataclass(frozen=True)
class Change:
    path: str
    op: str  # add, modify, delete
    old: bytes | None
    new: bytes | None

    @property
    def layer(self) -> str | None:
        if not self.path.startswith(LAYER_PREFIX):
            return None
        return self.path[len(LAYER_PREFIX):].split("/", 1)[0]

    @property
    def feature_id(self) -> str | None:
        rest = self.path[len(LAYER_PREFIX):] if self.path.startswith(LAYER_PREFIX) else ""
        return rest.split("/", 1)[1] if "/" in rest else None


# --- refs and commits ---------------------------------------------------------------

def resolve(connection: Connection, project_id: str, rev: str) -> bytes:
    """A ref name or a commit hash (8 to 64 hex characters) to a commit hash."""
    target = connection.scalar(select(refs.c.commit_hash).where(refs.c.project_id == project_id,
                                                                refs.c.name == rev))
    if target is not None:
        return bytes(target)
    if HEX.match(rev):
        matches = connection.scalars(text(
            "SELECT hash FROM commits WHERE project_id = :p AND encode(hash, 'hex') LIKE :prefix LIMIT 2"
        ), {"p": project_id, "prefix": rev + "%"}).all()
        if len(matches) == 1:
            return bytes(matches[0])
        if len(matches) > 1:
            raise Ambiguous(rev)
    raise NotFound(rev)


def list_refs(connection: Connection, project_id: str) -> list[dict[str, Any]]:
    rows = connection.execute(
        select(refs).where(refs.c.project_id == project_id).order_by(refs.c.kind, refs.c.name)
    ).mappings()
    return [dict(r) for r in rows]


def get_ref(connection: Connection, project_id: str, name: str) -> dict[str, Any] | None:
    row = connection.execute(
        select(refs).where(refs.c.project_id == project_id, refs.c.name == name)
    ).mappings().first()
    return dict(row) if row else None


def commit_row(connection: Connection, project_id: str, commit: bytes) -> dict[str, Any] | None:
    row = connection.execute(
        select(commits).where(commits.c.project_id == project_id, commits.c.hash == commit)
    ).mappings().first()
    if row is None:
        return None
    out = dict(row)
    out["parents"] = [bytes(p) for p in connection.scalars(
        select(commit_parents.c.parent_hash)
        .where(commit_parents.c.project_id == project_id, commit_parents.c.commit_hash == commit)
        .order_by(commit_parents.c.ord)
    )]
    out["refs"] = list(connection.scalars(
        select(refs.c.name).where(refs.c.project_id == project_id, refs.c.commit_hash == commit)
        .order_by(refs.c.name)
    ))
    return out


def log(connection: Connection, project_id: str, start: bytes, limit: int = 50) -> list[dict[str, Any]]:
    """First-parent history from ``start``, newest first."""
    hashes = connection.scalars(text("""
        WITH RECURSIVE walk(hash, depth) AS (
            SELECT CAST(:start AS bytea), 0
            UNION ALL
            SELECT cp.parent_hash, walk.depth + 1
            FROM walk JOIN commit_parents cp
              ON cp.project_id = :p AND cp.commit_hash = walk.hash AND cp.ord = 0
            WHERE walk.depth + 1 < :limit
        )
        SELECT hash FROM walk ORDER BY depth
    """), {"p": project_id, "start": start, "limit": limit}).all()
    return [commit_row(connection, project_id, bytes(h)) for h in hashes]


def is_ancestor(connection: Connection, project_id: str, ancestor: bytes, descendant: bytes) -> bool:
    return bool(connection.scalar(text("""
        WITH RECURSIVE walk(hash) AS (
            SELECT CAST(:d AS bytea)
            UNION
            SELECT cp.parent_hash FROM walk JOIN commit_parents cp
              ON cp.project_id = :p AND cp.commit_hash = walk.hash
        )
        SELECT EXISTS (SELECT 1 FROM walk WHERE hash = :a)
    """), {"p": project_id, "a": ancestor, "d": descendant}))


def stored_changes(connection: Connection, project_id: str, commit: bytes, *, layer: str | None = None,
                   limit: int = 1000, offset: int = 0) -> tuple[int, list[Change]]:
    query = select(commit_changes).where(commit_changes.c.project_id == project_id,
                                         commit_changes.c.commit_hash == commit)
    if layer is not None:
        prefix = f"{LAYER_PREFIX}{layer}"
        query = query.where((commit_changes.c.path == prefix)
                            | commit_changes.c.path.startswith(prefix + "/", autoescape=True))
    total = connection.scalar(select(func.count()).select_from(query.subquery()))
    rows = connection.execute(query.order_by(commit_changes.c.path).limit(limit).offset(offset)).mappings()
    return total, [Change(r["path"], r["op"], _b(r["old_hash"]), _b(r["new_hash"])) for r in rows]


def _b(value) -> bytes | None:
    return bytes(value) if value is not None else None


# --- compare ------------------------------------------------------------------------

def diff_trees(connection: Connection, project_id: str, old_root: bytes | None, new_root: bytes | None,
               *, layer: str | None = None) -> list[Change]:
    """Feature-level changes from one root tree to another, sorted by path.

    Equal subtree hashes are skipped, so the cost follows the size of the change, not of
    the city. Paths: ``layers/<key>`` (layer added, deleted or meta changed),
    ``layers/<key>/<feature_id>``, ``grids/<key>``.
    """
    if old_root == new_root:
        return []
    roots = get_trees(connection, project_id, [old_root, new_root])
    old = roots.get(old_root).entries if old_root else {}
    new = roots.get(new_root).entries if new_root else {}
    changes: list[Change] = []
    for name in sorted(set(old) | set(new)):
        if layer is not None and name != f"{LAYER_PREFIX}{layer}":
            continue
        a, b = old.get(name), new.get(name)
        if a == b:
            continue
        if name.startswith(LAYER_PREFIX):
            changes += _diff_layer(connection, project_id, name, a and a[1], b and b[1])
        else:
            changes.append(_op(name, a and a[1], b and b[1]))
    return sorted(changes, key=lambda c: c.path)


def _op(path: str, old: bytes | None, new: bytes | None) -> Change:
    return Change(path, "add" if old is None else "delete" if new is None else "modify", old, new)


def _diff_layer(connection: Connection, project_id: str, path: str, old: bytes | None,
                new: bytes | None) -> list[Change]:
    layers = get_trees(connection, project_id, [old, new])
    a: Tree | None = layers.get(old) if old else None
    b: Tree | None = layers.get(new) if new else None
    out: list[Change] = []
    if a is None or b is None or _meta(a) != _meta(b):
        out.append(_op(path, old, new))
    a_entries = a.entries if a else {}
    b_entries = b.entries if b else {}
    differing = [n for n in set(a_entries) | set(b_entries) if a_entries.get(n) != b_entries.get(n)]
    a_members = bucket_members(connection, project_id, a, differing) if a else {}
    b_members = bucket_members(connection, project_id, b, differing) if b else {}
    for bucket in differing:
        x, y = a_members.get(bucket, {}), b_members.get(bucket, {})
        for feature_id in set(x) | set(y):
            vx, vy = x.get(feature_id), y.get(feature_id)
            if vx != vy:
                out.append(_op(f"{path}/{feature_id}", vx and vx[1], vy and vy[1]))
    return out


def _meta(tree: Tree) -> dict[str, Any]:
    return {k: v for k, v in tree.meta.items() if k != "feature_count"}


# --- state contents -----------------------------------------------------------------

def root_of(connection: Connection, project_id: str, commit: bytes) -> Tree:
    tree_hash = connection.scalar(select(commits.c.tree_hash).where(commits.c.project_id == project_id,
                                                                    commits.c.hash == commit))
    if tree_hash is None:
        raise NotFound(commit.hex())
    root = get_tree(connection, project_id, bytes(tree_hash))
    if root is None:
        raise NotFound(bytes(tree_hash).hex())
    return root


def state_contents(connection: Connection, project_id: str, commit: bytes) -> dict[str, list[dict[str, Any]]]:
    """Layers and grids of a state, with their meta."""
    root = root_of(connection, project_id, commit)
    children = get_trees(connection, project_id, [h for _k, h in root.entries.values()])
    layers, grids = [], []
    for name, (_kind, h) in sorted(root.entries.items()):
        child = children.get(h)
        meta = child.meta if child else {}
        if name.startswith(LAYER_PREFIX):
            layers.append({"key": name[len(LAYER_PREFIX):], "hash": h, **meta})
        elif name.startswith(GRID_PREFIX):
            grids.append({"key": name[len(GRID_PREFIX):], "hash": h, **meta})
    return {"layers": layers, "grids": grids}


_LAYER_GEOJSON = text("""
    SELECT json_build_object('type', 'FeatureCollection', 'features', coalesce(json_agg(
        json_build_object('type', 'Feature', 'id', v.feature_id,
                          'geometry', ST_AsGeoJSON(v.geom, 7)::json, 'properties', v.properties)
        ORDER BY v.feature_id), '[]'::json))
    FROM tree_entries b
    JOIN tree_entries f ON f.project_id = b.project_id AND f.tree_hash = b.child_hash
    JOIN feature_versions v ON v.project_id = f.project_id AND v.hash = f.child_hash
    WHERE b.project_id = :p AND b.tree_hash = :layer
""")


def layer_geojson(connection: Connection, project_id: str, commit: bytes, key: str) -> dict[str, Any] | None:
    root = root_of(connection, project_id, commit)
    entry = root.entries.get(f"{LAYER_PREFIX}{key}")
    if entry is None:
        return None
    return connection.scalar(_LAYER_GEOJSON, {"p": project_id, "layer": entry[1]})


def feature_version(connection: Connection, project_id: str, version: bytes) -> dict[str, Any] | None:
    row = connection.execute(text(
        "SELECT feature_id, ST_AsGeoJSON(geom, 7)::json AS geometry, properties "
        "FROM feature_versions WHERE project_id = :p AND hash = :h"
    ), {"p": project_id, "h": version}).mappings().first()
    if row is None:
        return None
    return {"type": "Feature", "id": row["feature_id"], "geometry": row["geometry"], "properties": row["properties"]}


def feature_history(connection: Connection, project_id: str, start: bytes, layer: str, feature_id: str,
                    limit: int = 50) -> list[tuple[dict[str, Any], Change]]:
    """Commits reachable from ``start`` that changed one feature, newest first."""
    rows = connection.execute(text("""
        WITH RECURSIVE walk(hash) AS (
            SELECT CAST(:start AS bytea)
            UNION
            SELECT cp.parent_hash FROM walk JOIN commit_parents cp
              ON cp.project_id = :p AND cp.commit_hash = walk.hash
        )
        SELECT cc.commit_hash, cc.path, cc.op, cc.old_hash, cc.new_hash
        FROM commit_changes cc
        JOIN walk ON walk.hash = cc.commit_hash
        JOIN commits c ON c.project_id = cc.project_id AND c.hash = cc.commit_hash
        WHERE cc.project_id = :p AND cc.path = :path
        ORDER BY c.created_at DESC
        LIMIT :limit
    """), {"p": project_id, "start": start, "path": f"{LAYER_PREFIX}{layer}/{feature_id}", "limit": limit}).mappings()
    out = []
    for r in rows:
        out.append((commit_row(connection, project_id, bytes(r["commit_hash"])),
                    Change(r["path"], r["op"], _b(r["old_hash"]), _b(r["new_hash"]))))
    return out
