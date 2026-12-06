"""Copy the checked-in city parts of Valencia (data/city/valencia) into PostGIS."""

from sqlalchemy import select
from sqlalchemy.engine import Engine

from ..city.seed import seed_city_parts
from ..db import projects
from ..paths import REPO_ROOT
from . import Skip

PROJECT_ID = "valencia"


def upgrade(engine: Engine) -> None:
    if not (REPO_ROOT / "data/city" / PROJECT_ID / "meta.json").is_file():
        raise Skip("no city parts checked in")
    with engine.connect() as connection:
        revision = connection.scalar(select(projects.c.current_revision).where(projects.c.id == PROJECT_ID))
    if revision is None:
        raise Skip(f"{PROJECT_ID} has no revision yet")
    # Writes only when the current revision has no city parts, so a rerun is a no-op.
    seed_city_parts(engine, PROJECT_ID)
