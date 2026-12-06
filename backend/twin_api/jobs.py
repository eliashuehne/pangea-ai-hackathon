"""Procrastinate tasks of the project workflow.

The API defers them (twin_api.main), the worker runs them (twin_api.worker). Both use
the PostgreSQL database of DATABASE_URL as the queue.
"""

from __future__ import annotations

import asyncio
import logging
from functools import cache

from procrastinate import App, JobContext, PsycopgConnector, SyncPsycopgConnector
from sqlalchemy.engine import Connection

from .db import create_database_engine, require_database_url

log = logging.getLogger(__name__)

QUEUE = "projects"
LOCATE = "project:locate"
PREPARE = "project:prepare"
IMPORT = "project:import"
HOUSEKEEPING = "project:housekeeping"
SAVE_CITY = "project:save-city"
PLANNER = "project:planner"
PROPOSAL_FLIGHT = "project:proposal-flight"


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

    await asyncio.to_thread(fail_stale_jobs, _engine())


def save_city(context: JobContext, project_id: str, job_id: str) -> None:
    from .save_city.workflow import run

    assert context.job.id is not None
    run(_engine(), project_id, job_id, context.job.id)


def planner(context: JobContext, project_id: str, job_id: str) -> None:
    from .planner.runner import run

    assert context.job.id is not None
    run(_engine(), project_id, job_id, context.job.id)


def proposal_flight(project_id: str, job_id: str) -> None:
    from .planner.flight_jobs import run_story

    run_story(_engine(), project_id, job_id)


def _defer_on_connection(connection: Connection, task_name: str, **kwargs: str) -> int:
    """Enqueue a Procrastinate task inside the caller's open SQLAlchemy transaction."""
    queue = App(connector=SyncPsycopgConnector())
    driver_conn = connection.connection.driver_connection
    deferrer = queue.configure_task(task_name, queue=QUEUE, connection=driver_conn)
    queue_id = deferrer.defer(**kwargs)
    log.info("Deferred %s queue_job_id=%s (%s)", task_name, queue_id, kwargs)
    return queue_id


def defer_save_city(connection: Connection, project_id: str, job_id: str) -> int:
    """Enqueue using the same transaction that records the run."""
    return _defer_on_connection(connection, SAVE_CITY, project_id=project_id, job_id=job_id)


def defer_planner(connection: Connection, project_id: str, job_id: str) -> int:
    """Enqueue a quick or smart planner run in the caller's transaction."""
    return _defer_on_connection(connection, PLANNER, project_id=project_id, job_id=job_id)


def defer_proposal_flight(connection: Connection, project_id: str, job_id: str) -> int:
    return _defer_on_connection(connection, PROPOSAL_FLIGHT, project_id=project_id, job_id=job_id)


def make_app() -> App:
    url = require_database_url().set(drivername="postgresql")
    app = App(connector=PsycopgConnector(conninfo=url.render_as_string(hide_password=False)))
    app.task(name=LOCATE, queue=QUEUE)(locate)
    app.task(name=PREPARE, queue=QUEUE, pass_context=True)(prepare)
    app.task(name=IMPORT, queue=QUEUE)(import_city)
    app.task(name=SAVE_CITY, queue=QUEUE, pass_context=True)(save_city)
    app.task(name=PLANNER, queue=QUEUE, pass_context=True)(planner)
    app.task(name=PROPOSAL_FLIGHT, queue=QUEUE)(proposal_flight)
    app.periodic(cron="*/5 * * * *")(
        app.task(name=HOUSEKEEPING, queue=QUEUE, queueing_lock="housekeeping")(housekeeping)
    )
    return app
