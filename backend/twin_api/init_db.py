import logging
from pathlib import Path
from time import sleep

from alembic import command
from alembic.config import Config
from sqlalchemy import func, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.pool import NullPool

from .db import create_database_engine, projects, require_database_url
from .sources import Project

BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_FIXTURE = BACKEND_DIR.parent / "contracts/examples/project.json"
# find_place arguments of the seeded project (call 6d3ee25abd3381f0 in data/calllog.jsonl).
SEED_QUERY = {"name": "València", "country": "Spain", "admin_level": 8}
TRY_MIGRATION_LOCK = text("SELECT pg_try_advisory_lock(1864920721)")


def seed(engine, project_id: str) -> None:
    from .workflow.seed import seed_from_call_log

    try:
        revision = seed_from_call_log(engine, project_id)
    except Exception:  # noqa: BLE001 - a failed seed must not block the API from starting
        logging.exception("seeding %s from the call log failed", project_id)
        return
    if revision is not None:
        logging.info("seeded %s from the call log: revision %s", project_id, revision)
    from .city.seed import seed_city_parts

    try:
        seed_city_parts(engine, project_id)
    except Exception:  # noqa: BLE001 - the twin can wait; the API must still start
        logging.exception("copying the city parts of %s failed", project_id)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    project = Project.model_validate_json(PROJECT_FIXTURE.read_text(encoding="utf-8"))
    config = Config(BACKEND_DIR / "alembic.ini")
    engine = create_database_engine(require_database_url(), poolclass=NullPool)
    try:
        with engine.connect() as connection:
            # Poll without a waiting transaction so a concurrent index build can finish.
            # The session lock survives commits and NullPool releases it on close.
            while not connection.scalar(TRY_MIGRATION_LOCK):
                connection.commit()
                sleep(0.25)
            connection.commit()
            config.attributes["connection"] = connection
            command.upgrade(config, "heads")
            connection.execute(
                insert(projects)
                .values(id=project.id, name=project.name, boundary_ref=project.boundary_ref,
                        status="new", query=SEED_QUERY)
                # A row from before the workflow (migration 0001) has no query; give it the
                # seed query so the call-log seed below can locate it.
                .on_conflict_do_update(
                    index_elements=[projects.c.id],
                    set_={"query": func.coalesce(projects.c.query, insert(projects).excluded.query)},
                )
            )
            connection.commit()
            # Still holding the migration lock, so a second init_db waits and then skips.
            seed(engine, project.id)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
