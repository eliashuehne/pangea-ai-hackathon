"""Versioned data migrations: data changes that must reach every database once.

Schema changes are Alembic revisions in ``backend/alembic/versions``. Changes to
the data itself (seeding a project, backfilling a column, copying checked-in
files into PostGIS, fixing rows) are modules in this package. ``init_db`` runs
the pending ones in id order after the schema migrations, on every deploy, while
it holds the migration lock.

A migration is a module named ``d<NNNN>_<what>.py`` with a docstring and::

    def upgrade(engine: Engine) -> None: ...

Rules:

- Never edit or rename a migration that has been merged; write a new one.
- Make ``upgrade`` idempotent. It is recorded in ``data_migrations`` only after
  it returns, so a crash halfway runs it again on the next deploy.
- Raise when it cannot finish. The ``migrate`` service then fails, the API keeps
  its previous containers and the deploy shows red.
- Raise ``Skip`` to leave it pending without failing (for example when a
  setting turns it off); it is tried again on the next run.
"""

from __future__ import annotations

import importlib
import logging
import pkgutil
import re
from dataclasses import dataclass
from types import ModuleType
from typing import Callable

from sqlalchemy import insert, select
from sqlalchemy.engine import Engine

from ..db import data_migrations

log = logging.getLogger(__name__)
NAME = re.compile(r"^d\d{4}_[a-z0-9_]+$")


class Skip(Exception):
    """Raised by a migration that should stay pending without failing the run."""


@dataclass(frozen=True)
class DataMigration:
    id: str
    description: str
    upgrade: Callable[[Engine], None]


def _load(module: ModuleType) -> DataMigration:
    doc = (module.__doc__ or "").strip()
    if not doc or not hasattr(module, "upgrade"):
        raise RuntimeError(f"data migration {module.__name__} needs a docstring and upgrade(engine)")
    return DataMigration(module.__name__.rsplit(".", 1)[1], doc.splitlines()[0], module.upgrade)


def discover() -> list[DataMigration]:
    names = sorted(info.name for info in pkgutil.iter_modules(__path__) if NAME.match(info.name))
    found = [_load(importlib.import_module(f"{__name__}.{name}")) for name in names]
    numbers = [migration.id[:5] for migration in found]
    if len(set(numbers)) != len(numbers):
        raise RuntimeError(f"two data migrations share a number: {numbers}")
    return found


def applied(engine: Engine) -> set[str]:
    with engine.connect() as connection:
        return set(connection.scalars(select(data_migrations.c.id)))


def run_pending(engine: Engine) -> list[str]:
    """Run every migration that has not been recorded yet; returns the ids that ran."""
    done = applied(engine)
    ran = []
    for migration in discover():
        if migration.id in done:
            continue
        log.info("data migration %s: %s", migration.id, migration.description)
        try:
            migration.upgrade(engine)
        except Skip as reason:
            log.info("data migration %s skipped: %s", migration.id, reason)
            continue
        with engine.begin() as connection:
            connection.execute(insert(data_migrations).values(id=migration.id, description=migration.description))
        ran.append(migration.id)
    return ran
