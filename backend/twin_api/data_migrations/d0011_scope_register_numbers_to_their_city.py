"""Remove other cities' register numbers from every project's revisions.

d0004 copied the whole shared register (data/numbers.json) into Valencia, and d0007
carried it forward, so Valencia's revisions also held the 22 Karachi and 8 San
Francisco entries of that file. A number whose id names another city
(register.city_of) is deleted from each revision of a project, and the revision is
recorded again in the history. Numbers of the project's own city and imported numbers
whose ids name no city stay. Running it again finds nothing to delete.
"""

from sqlalchemy import delete, select
from sqlalchemy.engine import Engine

from ..db import revision_numbers
from ..history.commits import record_revision
from ..register import city_of


def upgrade(engine: Engine) -> None:
    with engine.begin() as connection:
        rows = connection.execute(select(revision_numbers.c.project_id, revision_numbers.c.revision,
                                         revision_numbers.c.id)).all()
        foreign = [(p, r, i) for p, r, i in rows if city_of(i) not in (None, p.replace("-", "_"))]
        if not foreign:
            return
        touched = sorted({(p, r) for p, r, _ in foreign})
        for project_id, revision in touched:
            ids = [i for p, r, i in foreign if (p, r) == (project_id, revision)]
            connection.execute(delete(revision_numbers).where(
                revision_numbers.c.project_id == project_id, revision_numbers.c.revision == revision,
                revision_numbers.c.id.in_(ids),
            ))
            record_revision(connection, project_id, revision)
