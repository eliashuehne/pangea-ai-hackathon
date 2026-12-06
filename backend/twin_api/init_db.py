"""Bring the database up to date: Alembic schema migrations, then data migrations.

Runs as the one-shot ``migrate`` service before the API and worker start, on
every deploy. Data changes belong in ``twin_api/data_migrations``, never in code
that runs when the API starts.
"""

import logging
from collections.abc import Callable
from pathlib import Path
from time import sleep

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from .data_migrations import run_pending
from .db import create_database_engine, require_database_url

BACKEND_DIR = Path(__file__).resolve().parents[1]
TRY_MIGRATION_LOCK = text("SELECT pg_try_advisory_lock(1864920721)")


def retry_on_lock(run: Callable[[], None]) -> None:
    for attempt in range(1, 7):
        try:
            run()
            return
        except DBAPIError as exc:
            if getattr(exc.orig, "sqlstate", None) != "55P03" or attempt == 6:
                raise
            logging.warning("Migration lock unavailable on attempt %s/6. Retrying in 3 seconds.", attempt)
            sleep(3)


def migrate(engine: Engine, config: Config) -> None:
    with engine.connect() as connection:
        # Poll without a waiting transaction so a concurrent index build can finish.
        # The session lock survives commits and NullPool releases it on close.
        while not connection.scalar(TRY_MIGRATION_LOCK):
            connection.commit()
            sleep(0.25)
        connection.commit()
        config.attributes["connection"] = connection
        command.upgrade(config, "heads")
        connection.commit()
        # Keep the migration lock while the idempotent data migrations run.
        ran = run_pending(engine)
        logging.info("data migrations applied: %s", ", ".join(ran) or "none pending")


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    config = Config(BACKEND_DIR / "alembic.ini")
    engine = create_database_engine(require_database_url(), poolclass=NullPool)
    try:
        retry_on_lock(lambda: migrate(engine, config))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
