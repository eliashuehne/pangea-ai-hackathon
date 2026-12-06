"""Procrastinate tasks of the project workflow.

The API defers them (twin_api.main), the worker runs them (twin_api.worker). Both use
the PostgreSQL database of DATABASE_URL as the queue.
"""

from __future__ import annotations

from functools import cache

from procrastinate import App, JobContext, PsycopgConnector, SyncPsycopgConnector
from sqlalchemy.engine import Connection

from .db import create_database_engine, require_database_url

QUEUE = "projects"
LOCATE = "project:locate"
PREPARE = "project:prepare"
IMPORT = "project:import"
HOUSEKEEPING = "project:housekeeping"
SAVE_CITY = "project:save-city"


@cache
def _engine():
    return create_database_engine(require_database_url())


async def locate(project_id: str, job_id: str) -> None:
    from .workflow.run import locate as run

    await run(_engine(), project_id, job_id)


async def prepare(context: JobContext, project_id: str, job_id: str) -> None:
    """Resolve the city and build it in the same queued operation."""
    from .workflow.run import locate as run
    from .workflow.store import claim_preparation

    engine = _engine()
    if not claim_preparation(engine, project_id, job_id):
        return
    queue_id = context.job.id
    assert queue_id is not None
    import_job = await run(engine, project_id, job_id, import_queue_id=queue_id)
    if import_job is not None:
        await import_city(project_id, import_job)


async def import_city(project_id: str, job_id: str) -> None:
    from .workflow.run import import_city as run

    await run(_engine(), project_id, job_id)


async def housekeeping(timestamp: int) -> None:
    """Fail jobs whose worker died (twin_api.workflow.housekeeping)."""
    from .workflow.housekeeping import fail_stale_jobs

    fail_stale_jobs(_engine())


def save_city(context: JobContext, project_id: str, job_id: str) -> None:
    from .save_city.workflow import run

    assert context.job.id is not None
    run(_engine(), project_id, job_id, context.job.id)


def defer_save_city(connection: Connection, project_id: str, job_id: str) -> int:
    """Enqueue using the same transaction that records the run."""
    queue = App(connector=SyncPsycopgConnector())
    deferrer = queue.configure_task(SAVE_CITY, queue=QUEUE, connection=connection.connection.driver_connection)
    return deferrer.defer(project_id=project_id, job_id=job_id)


def make_app() -> App:
    url = require_database_url().set(drivername="postgresql")
    app = App(connector=PsycopgConnector(conninfo=url.render_as_string(hide_password=False)))
    app.task(name=LOCATE, queue=QUEUE)(locate)
    app.task(name=PREPARE, queue=QUEUE, pass_context=True)(prepare)
    app.task(name=IMPORT, queue=QUEUE)(import_city)
    app.task(name=SAVE_CITY, queue=QUEUE, pass_context=True)(save_city)
    app.periodic(cron="*/5 * * * *")(
        app.task(name=HOUSEKEEPING, queue=QUEUE, queueing_lock="housekeeping")(housekeeping)
    )
    return app
