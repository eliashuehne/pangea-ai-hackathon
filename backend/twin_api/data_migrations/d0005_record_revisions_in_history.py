"""Record every published revision as a commit on the baseline branch of its project.

Revisions written before the revision history existed (migration 0007) get one commit
each, in revision order, tagged baseline/r<n>, and baseline points at the newest. A
revision that data migrations changed after it was published (d0004 adds the Valencia
fixture layers to revision 1) is recorded with its rows as they are now. Runs one
transaction per revision; a rerun finds every revision recorded and writes nothing.
"""

from sqlalchemy import select
from sqlalchemy.engine import Engine

from ..db import revisions
from ..history.commits import record_revision


def upgrade(engine: Engine) -> None:
    with engine.connect() as connection:
        pairs = connection.execute(
            select(revisions.c.project_id, revisions.c.revision)
            .order_by(revisions.c.project_id, revisions.c.revision)
        ).all()
    for project_id, revision in pairs:
        with engine.begin() as connection:
            record_revision(connection, project_id, revision)
