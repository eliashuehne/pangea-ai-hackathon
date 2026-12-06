"""Import Valencia into revision 1 by replaying the logged PangeAI calls."""

import os

from sqlalchemy import select
from sqlalchemy.engine import Engine

from ..db import projects
from ..workflow.seed import seed_from_call_log
from . import Skip

PROJECT_ID = "valencia"


def upgrade(engine: Engine) -> None:
    if os.environ.get("TWIN_SEED", "1") == "0":
        raise Skip("TWIN_SEED=0")
    # Acts only while the project has no revision, so a rerun is a no-op.
    seed_from_call_log(engine, PROJECT_ID)
    with engine.connect() as connection:
        revision = connection.scalar(select(projects.c.current_revision).where(projects.c.id == PROJECT_ID))
    if revision is None:
        raise RuntimeError(f"replaying the call log did not publish a revision of {PROJECT_ID}")
