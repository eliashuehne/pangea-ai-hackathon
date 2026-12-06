"""Carry previous revision rows into the current revision of every project.

Imports published before carry-forward existed in workflow.store.publish_revision
(revision 2 of Valencia on 2026-12-07 holds only the 17 layers and 115 numbers the
import produced; revision 1's fixture layers, numbers, assets and city parts were
lost) miss every layer, number, asset and city part the import did not write. For
every project whose current revision has an earlier revision this copies the
missing rows from the highest earlier revision and records the revision again, so
the baseline commit describes the carried state. A rerun copies nothing and
record_revision returns the existing commit.
"""

from sqlalchemy import func, select
from sqlalchemy.engine import Engine

from ..db import projects, revisions
from ..history.commits import record_revision
from ..workflow.store import carry_forward


def upgrade(engine: Engine) -> None:
    with engine.connect() as connection:
        current = connection.execute(
            select(projects.c.id, projects.c.current_revision)
            .where(projects.c.current_revision.is_not(None))
        ).all()
    for project_id, revision in current:
        with engine.begin() as connection:
            previous = connection.scalar(
                select(func.max(revisions.c.revision))
                .where(revisions.c.project_id == project_id,
                       revisions.c.revision < revision)
            )
            if previous is None:
                continue
            carry_forward(connection, project_id, previous, revision)
            record_revision(connection, project_id, revision)
