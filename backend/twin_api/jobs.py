"""Procrastinate tasks of the project workflow.

The API defers them (twin_api.main), the worker runs them (twin_api.worker). Both use
the PostgreSQL database of DATABASE_URL as the queue.
"""

from __future__ import annotations

from functools import cache

from procrastinate import App, Blueprint, PsycopgConnector

from .db import create_database_engine, require_database_url

QUEUE = "projects"
LOCATE = "project:locate"
IMPORT = "project:import"
HOUSEKEEPING = "project:housekeeping"

tasks = Blueprint()


@cache
def _engine():
    return create_database_engine(require_database_url())


@tasks.task(name="locate", queue=QUEUE)
async def locate(project_id: str, job_id: str) -> None:
    from .workflow.run import locate as run

    await run(_engine(), project_id, job_id)


@tasks.task(name="import", queue=QUEUE)
async def import_city(project_id: str, job_id: str) -> None:
    from .workflow.run import import_city as run

    await run(_engine(), project_id, job_id)


@tasks.periodic(cron="*/5 * * * *")
@tasks.task(name="housekeeping", queue=QUEUE, queueing_lock="housekeeping")
async def housekeeping(timestamp: int) -> None:
    """Fail jobs whose worker died (twin_api.workflow.housekeeping)."""
    from .workflow.housekeeping import fail_stale_jobs

    fail_stale_jobs(_engine())


def make_app() -> App:
    url = require_database_url().set(drivername="postgresql")
    app = App(connector=PsycopgConnector(conninfo=url.render_as_string(hide_password=False)))
    app.add_tasks_from(tasks, namespace="project")
    return app
