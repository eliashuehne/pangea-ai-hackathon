"""Refresh Valencia's ortho city part in PostGIS with 0.25 m/px PNOA tiles.

Overwrites the ortho part and every ortho/<file> picture part in place: they are
display images for the twin, not data, so replacing their bytes is safe.
"""

from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Engine

from ..db import projects, revision_city_parts
from ..paths import REPO_ROOT
from . import Skip

PROJECT_ID = "valencia"


def upgrade(engine: Engine) -> None:
    folder = REPO_ROOT / "data/city" / PROJECT_ID
    ortho_path = folder / "ortho.json"
    if not ortho_path.is_file():
        raise Skip("no ortho.json checked in")
    with engine.connect() as connection:
        revision = connection.scalar(select(projects.c.current_revision).where(projects.c.id == PROJECT_ID))
    if revision is None:
        raise Skip(f"{PROJECT_ID} has no revision yet")

    meta = json.loads(ortho_path.read_text(encoding="utf-8"))
    rows = [{"part": "ortho", "body": ortho_path.read_bytes()}]
    for image in meta["images"]:
        photo = folder / "ortho" / image["file"]
        if photo.is_file():
            rows.append({"part": f"ortho/{image['file']}", "body": photo.read_bytes()})

    with engine.begin() as connection:
        for row in rows:
            stmt = insert(revision_city_parts).values(project_id=PROJECT_ID, revision=revision, **row)
            connection.execute(
                stmt.on_conflict_do_update(
                    index_elements=["project_id", "revision", "part"],
                    set_={"body": stmt.excluded.body},
                )
            )
