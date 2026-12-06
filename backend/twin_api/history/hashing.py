"""Canonical forms and hashes of history objects. Standard library only.

Every object is stored under ``sha256(kind || 0x00 || canonical JSON)``. Canonical JSON
has sorted keys, no whitespace and UTF-8 text. Geometry coordinates are rounded to
7 decimals (about 1 cm), the precision ST_AsGeoJSON(geom, 7) reads back.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any, Iterable

COORD_DECIMALS = 7
BUCKET_HEX = 2  # 256 buckets per layer


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode()


def digest(kind: str, value: Any) -> bytes:
    return hashlib.sha256(kind.encode() + b"\0" + canonical(value)).digest()


def _round(coords: Any) -> Any:
    if isinstance(coords, float):
        rounded = round(coords, COORD_DECIMALS)
        return 0.0 if rounded == 0 else rounded
    if isinstance(coords, list):
        return [_round(c) for c in coords]
    return coords


def round_geometry(geometry: dict[str, Any]) -> dict[str, Any]:
    if geometry.get("type") == "GeometryCollection":
        return {"type": "GeometryCollection",
                "geometries": [round_geometry(g) for g in geometry.get("geometries") or []]}
    return {"type": geometry["type"], "coordinates": _round(geometry["coordinates"])}


def feature_hash(feature_id: str, geometry: dict[str, Any], properties: dict[str, Any]) -> bytes:
    """Hash of one feature version. ``geometry`` must already be rounded."""
    return digest("feature", {"id": feature_id, "geometry": geometry, "properties": properties})


def bucket_of(feature_id: str) -> str:
    return hashlib.sha256(feature_id.encode()).hexdigest()[:BUCKET_HEX]


def tree_hash(kind: str, meta: dict[str, Any], entries: dict[str, tuple[str, bytes]]) -> bytes:
    """entries: name -> (child_kind, child_hash)."""
    return digest("tree", {
        "kind": kind,
        "meta": meta,
        "entries": [[name, child_kind, child.hex()] for name, (child_kind, child) in sorted(entries.items())],
    })


def commit_hash(*, tree: bytes, parents: Iterable[bytes], author_kind: str, author: str,
                created_at: datetime, message: str, receipt_ids: Iterable[str],
                revision: int | None) -> bytes:
    return digest("commit", {
        "tree": tree.hex(),
        "parents": [p.hex() for p in parents],
        "author_kind": author_kind,
        "author": author,
        "created_at": created_at.isoformat(),
        "message": message,
        "receipt_ids": sorted(set(receipt_ids)),
        "revision": revision,
    })


def geometry_key(geometry: dict[str, Any]) -> str:
    """A stable id for a feature whose source gives none: hash of its rounded geometry."""
    return hashlib.sha256(canonical(geometry)).hexdigest()[:32]
