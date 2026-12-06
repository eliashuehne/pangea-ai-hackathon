"""Fill the seeded Valencia project from the repo's call log at startup.

Runs the same locate and import jobs as the web app, with the replay toolkit, so
the seeded project has a published revision without a PangeAI login or network
call and every value keeps the call id of the logged call it came from. It only
acts while the project has no revision yet. TWIN_SEED=0 turns it off.
"""

from __future__ import annotations

import asyncio
import logging
import os
from functools import partial
from pathlib import Path

from sqlalchemy.engine import Engine

from ..paths import REPO_ROOT
from ..opendata.fetch import Fetcher
from ..pangeai.toolkit import ReplayToolkit
from . import store
from .run import import_city, locate

log = logging.getLogger(__name__)


def seed_from_call_log(engine: Engine, project_id: str) -> int | None:
    """Locate and import project_id with replayed calls; returns the published revision."""
    if os.environ.get("TWIN_SEED", "1") == "0":
        return None
    project = store.get_project(engine, project_id)
    if project is None or project["current_revision"] is not None:
        return None
    root = Path(os.environ.get("TWIN_FIXTURE_ROOT") or REPO_ROOT)
    toolkit = ReplayToolkit(root)
    # Open data replays too: seeding never goes to the network (Overpass, Open-Meteo, imagery).
    fetcher = Fetcher(root, mode="replay", replay_root=root)
    jobs = (("locate", locate, "located"), ("import", partial(import_city, fetcher=fetcher), "ready"))
    for kind, job, ready_status in jobs:
        with engine.begin() as connection:
            job_id = store.create_job(connection, project_id, kind)
        if kind == "import":
            store.update_project(engine, project_id, status="importing")
        asyncio.run(job(engine, project_id, job_id, toolkit))
        status = store.get_project(engine, project_id)["status"]
        if status != ready_status:
            log.warning("seeding %s stopped at %s: %s", project_id, kind, status)
            return None
    return store.get_project(engine, project_id)["current_revision"]


