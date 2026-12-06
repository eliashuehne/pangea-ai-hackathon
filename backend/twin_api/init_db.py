from pathlib import Path
from time import sleep

from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.pool import NullPool

from .db import create_database_engine, projects, require_database_url
from .sources import Project

BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_FIXTURE = BACKEND_DIR.parent / "contracts/examples/project.json"
TRY_MIGRATION_LOCK = text("SELECT pg_try_advisory_lock(1864920721)")


def main() -> None:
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
                .values(**project.model_dump())
                .on_conflict_do_nothing(index_elements=[projects.c.id])
            )
            connection.commit()
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
