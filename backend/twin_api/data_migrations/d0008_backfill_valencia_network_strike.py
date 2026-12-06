"""Add the Valencia strike simulation to databases seeded before it was checked in.

The tube rows must stay in fixture order because each frame has a radius
for each tube at the same position. The frames are stored as one JSON
asset. Existing data and proposal refs are preserved.
"""

import json

from sqlalchemy import insert, select
from sqlalchemy.engine import Engine

from ..db import projects, revision_assets, revision_layers
from ..history.commits import record_revision
from ..paths import REPO_ROOT
from ..storage import default_storage
from ..workflow.store import insert_feature_layer
from . import Skip

PROJECT_ID = "valencia"
PREFIX = "network.growth_strike_"


def upgrade(engine: Engine) -> None:
    manifest = json.loads((REPO_ROOT / "data/fixtures.json").read_text(encoding="utf-8"))
    layers = next(p["layers"] for p in manifest["projects"] if p["project"]["id"] == PROJECT_ID)

    with engine.begin() as connection:
        revision = connection.scalar(
            select(projects.c.current_revision).where(projects.c.id == PROJECT_ID).with_for_update()
        )
        if revision is None:
            raise Skip(f"{PROJECT_ID} has no revision yet")

        existing_layers = set(connection.scalars(select(revision_layers.c.key).where(
            revision_layers.c.project_id == PROJECT_ID, revision_layers.c.revision == revision,
        )))
        changed = False
        for suffix in ("tubes", "crossings", "final"):
            key = PREFIX + suffix
            if key in existing_layers:
                continue
            layer = layers[key]
            insert_feature_layer(connection, PROJECT_ID, revision, key, layer["title"],
                                 layer.get("receipt_ids", []), REPO_ROOT / layer["path"])
            changed = True

        frames_key = PREFIX + "frames"
        frames_exist = connection.scalar(select(revision_assets.c.key).where(
            revision_assets.c.project_id == PROJECT_ID, revision_assets.c.revision == revision,
            revision_assets.c.key == frames_key,
        ))
        if frames_exist is None:
            layer = layers[frames_key]
            stored = default_storage().put(REPO_ROOT / layer["path"])
            connection.execute(insert(revision_assets).values(
                project_id=PROJECT_ID, revision=revision, key=frames_key, kind="json",
                title=layer["title"], storage_key=stored.key, media_type="application/json",
                bytes=stored.bytes, sha256=stored.sha256, receipt_ids=layer.get("receipt_ids", []),
            ))
            changed = True

        if changed:
            record_revision(connection, PROJECT_ID, revision)
