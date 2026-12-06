"""Restore missing checked-in Valencia grids without replacing imported grids.

An import can publish an incomplete grid document. The fixture and both
served Valencia revisions use the same city frame. Add missing grid entries
and their receipts as one transaction.
"""

import json

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Engine

from ..city.grid_parts import compatible_grid_parts, fill_missing_grids
from ..db import projects, revision_city_parts
from ..paths import REPO_ROOT
from . import Skip

PROJECT_ID = "valencia"


def upgrade(engine: Engine) -> None:
    folder = REPO_ROOT / "data/city" / PROJECT_ID
    fixture_metadata = json.loads((folder / "meta.json").read_bytes())
    fixture_grids = json.loads((folder / "grids.json").read_bytes())

    with engine.begin() as connection:
        revision = connection.scalar(
            select(projects.c.current_revision).where(projects.c.id == PROJECT_ID).with_for_update()
        )
        if revision is None:
            raise Skip(f"{PROJECT_ID} has no revision yet")

        scope = (revision_city_parts.c.project_id == PROJECT_ID, revision_city_parts.c.revision == revision)
        parts = dict(connection.execute(
            select(revision_city_parts.c.part, revision_city_parts.c.body).where(
                *scope, revision_city_parts.c.part.in_(("meta", "grids")),
            )
        ).all())
        if "meta" not in parts:
            raise Skip(f"{PROJECT_ID} has no city frame yet")
        metadata = json.loads(parts["meta"])
        document = json.loads(parts["grids"]) if "grids" in parts else {**fixture_grids, "grids": []}
        if not compatible_grid_parts(metadata, document, fixture_metadata, fixture_grids):
            raise Skip(f"{PROJECT_ID} city frame, boundary, or grid schema differs from the checked-in grids")

        documents = {"meta": metadata, "grids": document}
        for part in fill_missing_grids(metadata, document, fixture_grids):
            upsert = insert(revision_city_parts).values(
                project_id=PROJECT_ID, revision=revision, part=part,
                body=json.dumps(documents[part], separators=(",", ":")).encode(),
            )
            connection.execute(upsert.on_conflict_do_update(
                index_elements=[revision_city_parts.c.project_id, revision_city_parts.c.revision, revision_city_parts.c.part],
                set_={"body": upsert.excluded.body},
            ))
