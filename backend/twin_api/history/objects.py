"""Reads and writes of content-addressed history objects: feature versions, blobs, trees.

All writes are idempotent (``ON CONFLICT DO NOTHING``): an object with a given hash is
written once and never changes.
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Iterable

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import Connection

from ..db import blobs, tree_entries, trees
from . import hashing

BATCH = 2000

Entries = dict[str, tuple[str, bytes]]  # name -> (child_kind, child_hash)


@dataclass(frozen=True)
class Tree:
    hash: bytes
    kind: str
    meta: dict[str, Any]
    entries: Entries = field(default_factory=dict)


@dataclass(frozen=True)
class FeatureVersion:
    feature_id: str
    geometry: dict[str, Any]  # rounded GeoJSON geometry
    properties: dict[str, Any]
    hash: bytes


GEOMETRY_TYPES = {"Point", "MultiPoint", "LineString", "MultiLineString", "Polygon", "MultiPolygon",
                  "GeometryCollection"}


def make_version(feature_id: str, geometry: dict[str, Any], properties: dict[str, Any] | None) -> FeatureVersion:
    """A new feature version from a GeoJSON geometry; ValueError when it is not one."""
    if not isinstance(geometry, dict) or geometry.get("type") not in GEOMETRY_TYPES:
        raise ValueError("geometry must be a GeoJSON geometry object")
    try:
        rounded = hashing.round_geometry(geometry)
    except (KeyError, TypeError) as exc:
        raise ValueError(f"geometry has no valid coordinates ({exc})") from None
    props = properties or {}
    return FeatureVersion(feature_id, rounded, props, hashing.feature_hash(feature_id, rounded, props))


def versions_from_features(features: Iterable[tuple[dict[str, Any] | None, dict[str, Any] | None]]) -> list[FeatureVersion]:
    """Feature versions of one layer, from (geometry, properties) in source order.

    The id is ``properties.id`` when the source gives one, otherwise the hash of the rounded
    geometry. A repeated id gets ``~2``, ``~3`` ... in source order, so every id is unique
    within the layer and stays the same when the same data is imported again.
    """
    seen: dict[str, int] = {}
    out = []
    for geometry, properties in features:
        if not geometry:
            continue
        props = properties or {}
        rounded = hashing.round_geometry(geometry)
        source_id = props.get("id")
        base = str(source_id) if source_id not in (None, "") else hashing.geometry_key(rounded)
        n = seen.get(base, 0) + 1
        seen[base] = n
        feature_id = base if n == 1 else f"{base}~{n}"
        out.append(FeatureVersion(feature_id, rounded, props, hashing.feature_hash(feature_id, rounded, props)))
    return out


_INSERT_FEATURE = text(
    "INSERT INTO feature_versions (project_id, hash, feature_id, geom, properties) VALUES "
    "(:p, :h, :f, ST_SetSRID(ST_GeomFromGeoJSON(:g), 4326), CAST(:props AS jsonb)) "
    "ON CONFLICT DO NOTHING"
)


def put_features(connection: Connection, project_id: str, versions: Iterable[FeatureVersion]) -> None:
    rows = [{"p": project_id, "h": v.hash, "f": v.feature_id, "g": json.dumps(v.geometry),
             "props": json.dumps(v.properties)} for v in versions]
    if not rows:
        return
    existing = set(connection.scalars(text(
        "SELECT hash FROM feature_versions WHERE project_id = :p AND hash = ANY(:hs)"
    ), {"p": project_id, "hs": [r["h"] for r in rows]}))
    rows = [r for r in rows if r["h"] not in existing]
    for start in range(0, len(rows), BATCH):
        connection.execute(_INSERT_FEATURE, rows[start:start + BATCH])


def put_blob_ref(connection: Connection, project_id: str, sha256_hex: str, media_type: str, size: int) -> bytes:
    """Register a file already in twin_api.storage (stored under its SHA-256) as a blob."""
    digest = bytes.fromhex(sha256_hex)
    connection.execute(pg_insert(blobs).values(
        project_id=project_id, hash=digest, media_type=media_type, bytes=size, storage_key=sha256_hex,
    ).on_conflict_do_nothing())
    return digest


def put_blob(connection: Connection, project_id: str, body: bytes, media_type: str) -> bytes:
    """Store bytes inline in a blob (small documents such as proposal.state JSON)."""
    import hashlib

    digest = hashlib.sha256(body).digest()
    connection.execute(pg_insert(blobs).values(
        project_id=project_id, hash=digest, media_type=media_type, bytes=len(body), body=body,
    ).on_conflict_do_nothing())
    return digest


def put_trees(connection: Connection, project_id: str, items: list[tuple[str, dict[str, Any], Entries]]) -> list[bytes]:
    """Write trees given as (kind, meta, entries); returns their hashes in order."""
    hashed = [(hashing.tree_hash(kind, meta, entries), kind, meta, entries) for kind, meta, entries in items]
    if not hashed:
        return []
    existing = set(connection.scalars(
        select(trees.c.hash).where(trees.c.project_id == project_id,
                                   trees.c.hash.in_([h for h, *_ in hashed]))
    ))
    new: dict[bytes, tuple[str, dict[str, Any], Entries]] = {}
    for h, kind, meta, entries in hashed:
        if h not in existing:
            new[h] = (kind, meta, entries)
    if new:
        connection.execute(pg_insert(trees).on_conflict_do_nothing(), [
            {"project_id": project_id, "hash": h, "kind": kind, "meta": meta, "entry_count": len(entries)}
            for h, (kind, meta, entries) in new.items()
        ])
        rows = [
            {"project_id": project_id, "tree_hash": h, "name": name, "child_kind": ck, "child_hash": ch}
            for h, (_kind, _meta, entries) in new.items() for name, (ck, ch) in entries.items()
        ]
        for start in range(0, len(rows), BATCH):
            connection.execute(pg_insert(tree_entries).on_conflict_do_nothing(), rows[start:start + BATCH])
    return [h for h, *_ in hashed]


def get_trees(connection: Connection, project_id: str, hashes: Iterable[bytes]) -> dict[bytes, Tree]:
    """Trees with their entries, by hash. Missing hashes are left out."""
    wanted = list({h for h in hashes if h is not None})
    if not wanted:
        return {}
    heads = connection.execute(
        select(trees.c.hash, trees.c.kind, trees.c.meta)
        .where(trees.c.project_id == project_id, trees.c.hash.in_(wanted))
    ).all()
    entries: dict[bytes, Entries] = defaultdict(dict)
    for row in connection.execute(
        select(tree_entries.c.tree_hash, tree_entries.c.name, tree_entries.c.child_kind, tree_entries.c.child_hash)
        .where(tree_entries.c.project_id == project_id, tree_entries.c.tree_hash.in_(wanted))
    ):
        entries[bytes(row.tree_hash)][row.name] = (row.child_kind, bytes(row.child_hash))
    return {bytes(h): Tree(bytes(h), kind, meta, entries.get(bytes(h), {})) for h, kind, meta in heads}


def get_tree(connection: Connection, project_id: str, tree: bytes | None) -> Tree | None:
    if tree is None:
        return None
    return get_trees(connection, project_id, [tree]).get(tree)


# --- layers ----------------------------------------------------------------------

def _buckets(members: dict[str, bytes]) -> dict[str, Entries]:
    grouped: dict[str, Entries] = defaultdict(dict)
    for feature_id, version in members.items():
        grouped[hashing.bucket_of(feature_id)][feature_id] = ("feature", version)
    return grouped


def write_layer(connection: Connection, project_id: str, meta: dict[str, Any],
                buckets: dict[str, Entries], keep: Entries | None = None) -> bytes:
    """Write a layer tree. ``buckets`` holds the full entries of new or changed buckets,
    ``keep`` the unchanged bucket entries of the previous layer tree. Empty buckets are dropped."""
    names = [name for name, entries in sorted(buckets.items()) if entries]
    hashes = put_trees(connection, project_id, [("bucket", {}, buckets[name]) for name in names])
    layer_entries: Entries = dict(keep or {})
    for name in buckets:
        layer_entries.pop(name, None)
    layer_entries.update({name: ("tree", h) for name, h in zip(names, hashes)})
    count = meta.get("feature_count")
    if count is None:
        raise ValueError("layer meta needs feature_count")
    return put_trees(connection, project_id, [("layer", meta, layer_entries)])[0]


def write_full_layer(connection: Connection, project_id: str, meta: dict[str, Any],
                     versions: list[FeatureVersion]) -> bytes:
    put_features(connection, project_id, versions)
    members = {v.feature_id: v.hash for v in versions}
    return write_layer(connection, project_id, {**meta, "feature_count": len(members)}, _buckets(members))


def bucket_members(connection: Connection, project_id: str, layer: Tree, names: Iterable[str]) -> dict[str, Entries]:
    """Entries of the named buckets of a layer tree (empty dict for a bucket that does not exist)."""
    names = list(names)
    hashes = {name: layer.entries[name][1] for name in names if name in layer.entries}
    loaded = get_trees(connection, project_id, hashes.values())
    return {name: dict(loaded[hashes[name]].entries) if name in hashes else {} for name in names}
