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


def make_app() -> App:
    url = require_database_url().set(drivername="postgresql")
    app = App(connector=PsycopgConnector(conninfo=url.render_as_string(hide_password=False)))
    app.add_tasks_from(tasks, namespace="project")
    return app
