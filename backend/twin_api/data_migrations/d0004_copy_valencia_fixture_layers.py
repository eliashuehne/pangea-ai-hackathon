"""Copy the checked-in Valencia fixture layers and register numbers into PostGIS.

Revision 1 of Valencia holds only the layers the import pipeline produced
(boundary and the osm.* exports). The fixture manifest lists 12 more layers the
twin and the data page need, and the full register of numbers. This migration
inserts every fixture layer that is not already in the current revision, its
features through the same code path as store.publish_revision, and every
register number whose id is missing. A fixture layer whose file is not a
GeoJSON FeatureCollection (network.growth_frames, format living-city-growth/1)
has no place in the features table; it is stored as a json revision asset so
its document survives whole. A rerun writes nothing.
"""

import json
from pathlib import Path

from sqlalchemy import insert, select
from sqlalchemy.engine import Engine

from ..db import projects, revision_assets, revision_layers, revision_numbers
from ..paths import REPO_ROOT
from ..storage import default_storage
from ..workflow.store import insert_feature_layer
from . import Skip

PROJECT_ID = "valencia"


def _is_feature_collection(path: Path) -> bool:
    head = path.read_text(encoding="utf-8")[:4096]
    return '"FeatureCollection"' in head


def upgrade(engine: Engine) -> None:
    manifest = REPO_ROOT / "data/fixtures.json"
    if not manifest.is_file():
        raise Skip("no data/fixtures.json checked in")
    entry = next((p for p in json.loads(manifest.read_text(encoding="utf-8"))["projects"]
                  if p["project"]["id"] == PROJECT_ID), None)
    if entry is None:
        raise Skip(f"no {PROJECT_ID} project in data/fixtures.json")
    layers = entry.get("layers") or {}
    for key, layer in layers.items():
        if not (REPO_ROOT / layer["path"]).is_file():
            raise FileNotFoundError(f"fixture layer {key}: {layer['path']}")
    with engine.connect() as connection:
        revision = connection.scalar(
            select(projects.c.current_revision).where(projects.c.id == PROJECT_ID))
    if revision is None:
        raise Skip(f"{PROJECT_ID} has no revision yet")

    numbers_path = entry.get("numbers")
    register = (json.loads((REPO_ROOT / numbers_path).read_text(encoding="utf-8"))["numbers"]
                if numbers_path and (REPO_ROOT / numbers_path).is_file() else [])

    storage = default_storage()
    with engine.begin() as connection:
        present_layers = set(connection.scalars(
            select(revision_layers.c.key).where(revision_layers.c.project_id == PROJECT_ID,
                                                revision_layers.c.revision == revision)))
        present_assets = set(connection.scalars(
            select(revision_assets.c.key).where(revision_assets.c.project_id == PROJECT_ID,
                                                revision_assets.c.revision == revision)))
        for key, layer in sorted(layers.items()):
            if key in present_layers or key in present_assets:
                continue
            path = REPO_ROOT / layer["path"]
            if _is_feature_collection(path):
                insert_feature_layer(connection, PROJECT_ID, revision, key,
                                     layer["title"], list(layer.get("receipt_ids") or []), path)
            else:
                stored = storage.put(path)
                connection.execute(insert(revision_assets).values(
                    project_id=PROJECT_ID, revision=revision, key=key, kind="json",
                    title=layer["title"], storage_key=stored.key,
                    media_type="application/geo+json" if key.endswith("geojson") else "application/json",
                    bytes=stored.bytes, sha256=stored.sha256,
                    receipt_ids=list(layer.get("receipt_ids") or []),
                ))

        if register:
            present_numbers = set(connection.scalars(
                select(revision_numbers.c.id).where(revision_numbers.c.project_id == PROJECT_ID,
                                                    revision_numbers.c.revision == revision)))
            missing = [n for n in register if n["id"] not in present_numbers]
            if missing:
                connection.execute(insert(revision_numbers), [
                    {"project_id": PROJECT_ID, "revision": revision, "id": n["id"], "entry": n}
                    for n in missing
                ])
