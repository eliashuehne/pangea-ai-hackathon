"""Create the seeded Valencia project row from contracts/examples/project.json."""

from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Engine

from ..db import projects
from ..paths import REPO_ROOT
from ..sources import Project

PROJECT_FIXTURE = REPO_ROOT / "contracts/examples/project.json"
# find_place arguments of the seeded project (call 6d3ee25abd3381f0 in data/calllog.jsonl).
SEED_QUERY = {"name": "València", "country": "Spain", "admin_level": 8}


def upgrade(engine: Engine) -> None:
    project = Project.model_validate_json(PROJECT_FIXTURE.read_text(encoding="utf-8"))
    statement = insert(projects).values(
        id=project.id, name=project.name, boundary_ref=project.boundary_ref, status="new", query=SEED_QUERY
    )
    with engine.begin() as connection:
        connection.execute(
            # A row from before the workflow (migration 0001) has no query; give it the
            # seed query so the call-log import can locate it.
            statement.on_conflict_do_update(
                index_elements=[projects.c.id],
                set_={"query": func.coalesce(projects.c.query, statement.excluded.query)},
            )
        )
