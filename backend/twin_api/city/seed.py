"""Copy a project's checked-in city parts into PostGIS for its current revision.

The fixture source serves ``data/city/<project>/`` directly. The PostGIS source
reads ``revision_city_parts`` of the current revision; for the seeded project
this step fills it from the same checked-in files at startup, so both sources
serve the same city. Aerial photos listed in the ``ortho`` part are stored as
parts named ``ortho/<file>``. It only writes when the revision has no city parts.
"""

from __future__ import annotations

import json
import logging

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Engine

from ..db import projects, revision_city_parts
from ..paths import REPO_ROOT
from .models import CITY_PARTS

log = logging.getLogger(__name__)


def seed_city_parts(engine: Engine, project_id: str) -> int:
    """Returns the number of parts written (0 when nothing was needed or found)."""
    folder = REPO_ROOT / "data/city" / project_id
    if not (folder / "meta.json").is_file():
        return 0
    with engine.begin() as connection:
        revision = connection.scalar(select(projects.c.current_revision).where(projects.c.id == project_id))
        if revision is None:
            return 0
        existing = connection.scalar(
            select(func.count()).select_from(revision_city_parts).where(
                revision_city_parts.c.project_id == project_id, revision_city_parts.c.revision == revision
            )
        )
        if existing:
            return 0
        rows = []
        for part in CITY_PARTS:
            path = folder / f"{part}.json"
            if path.is_file():
                rows.append({"part": part, "body": path.read_bytes()})
        ortho = folder / "ortho.json"
        if ortho.is_file():
            for image in json.loads(ortho.read_text(encoding="utf-8"))["images"]:
                photo = folder / "ortho" / image["file"]
                if photo.is_file():
                    rows.append({"part": f"ortho/{image['file']}", "body": photo.read_bytes()})
        for row in rows:
            connection.execute(
                insert(revision_city_parts)
                .values(project_id=project_id, revision=revision, **row)
                .on_conflict_do_nothing()
            )
    log.info("copied %d city parts of %s into revision %s", len(rows), project_id, revision)
    return len(rows)
