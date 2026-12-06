"""One data-source interface behind the API.

The API never reads files or tables directly. It asks a ``DataSource``, and a
setting decides which implementation answers:

* ``fixture``: files checked into the repo, listed in ``data/fixtures.json``.
  Runs without a database, for the demo, tests and judges re-running numbers.
* ``postgis``: the PostgreSQL/PostGIS database that imports and jobs write to.

``TWIN_DATA_SOURCE`` picks one explicitly. Without it, ``postgis`` is used when
``DATABASE_URL`` is set, otherwise ``fixture``.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel
from sqlalchemy import and_, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from .db import (
    create_database_engine,
    database_url,
    projects,
    revision_city_parts,
    revision_layers,
    revision_numbers,
)

from .paths import REPO_ROOT


class Project(BaseModel):
    id: str
    name: str
    # Saved PangeAI boundary; null until the worker's find_place call has run.
    boundary_ref: str | None
    # new, locating, not_found, located, importing, ready or failed (twin_api.workflow.run).
    status: str = "ready"
    # The published revision the viewer reads; null before the first import.
    revision: int | None = None


class LayerInfo(BaseModel):
    key: str
    title: str
    receipt_ids: list[str]
    available: bool


class NumberEntry(BaseModel):
    """One number of the register (data/numbers.json), as the viewer shows it."""

    id: str
    value: float | int | str | None
    unit: str
    text: str
    verified: bool
    call_id: str | None
    data_version: str | None = None
    source: dict[str, Any]


class SourceUnavailable(Exception):
    """The configured source cannot answer right now (for example, the database is down)."""


class DataSource(Protocol):
    name: str

    def ready(self) -> bool: ...

    def list_projects(self) -> list[Project]: ...

    def list_layers(self, project_id: str) -> list[LayerInfo] | None:
        """Layers of a project, or None if the project does not exist."""
        ...

    def get_layer(self, project_id: str, key: str) -> dict[str, Any] | None:
        """A layer as a GeoJSON FeatureCollection, or None if it is unknown or not built yet."""
        ...

    def list_numbers(self, project_id: str) -> list[NumberEntry] | None:
        """The project's number register, or None if the project does not exist."""
        ...

    def close(self) -> None: ...


class FixtureSource:
    """Reads the repo's checked-in files through the manifest ``data/fixtures.json``."""

    name = "fixture"

    def __init__(self, root: Path) -> None:
        self.root = root
        manifest = json.loads((root / "data/fixtures.json").read_text(encoding="utf-8"))
        self._projects = {
            entry["project"]["id"]: entry for entry in manifest["projects"]
        }

    def ready(self) -> bool:
        return True

    def list_projects(self) -> list[Project]:
        return [
            Project.model_validate(self._projects[key]["project"])
            for key in sorted(self._projects)
        ]

    def _path(self, relative: str) -> Path:
        path = (self.root / relative).resolve()
        if not path.is_relative_to(self.root.resolve()):
            raise ValueError(f"fixture path leaves the repo: {relative}")
        return path

    def list_layers(self, project_id: str) -> list[LayerInfo] | None:
        entry = self._projects.get(project_id)
        if entry is None:
            return None
        return [
            LayerInfo(
                key=key,
                title=layer["title"],
                receipt_ids=layer.get("receipt_ids", []),
                available=self._path(layer["path"]).is_file(),
            )
            for key, layer in sorted(entry["layers"].items())
        ]

    def get_layer(self, project_id: str, key: str) -> dict[str, Any] | None:
        entry = self._projects.get(project_id)
        layer = entry["layers"].get(key) if entry else None
        if layer is None:
            return None
        path = self._path(layer["path"])
        if not path.is_file():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def list_numbers(self, project_id: str) -> list[NumberEntry] | None:
        entry = self._projects.get(project_id)
        if entry is None:
            return None
        relative = entry.get("numbers")
        path = self._path(relative) if relative else None
        if path is None or not path.is_file():
            return []
        register = json.loads(path.read_text(encoding="utf-8"))
        return [NumberEntry.model_validate(n) for n in register["numbers"]]

    def close(self) -> None:
        pass


class PostGISSource:
    """Reads projects and layers from PostgreSQL/PostGIS.

    Layer tables arrive with the import jobs; until then this source lists no layers.
    """

    name = "postgis"

    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def ready(self) -> bool:
        try:
            with self.engine.connect() as connection:
                connection.execute(text("SELECT postgis_version()"))
            return True
        except SQLAlchemyError:
            return False

    def _project_row(self, connection, project_id: str):
        return connection.execute(
            select(projects.c.id, projects.c.current_revision).where(projects.c.id == project_id)
        ).first()

    def list_projects(self) -> list[Project]:
        try:
            with self.engine.connect() as connection:
                rows = connection.execute(
                    select(projects.c.id, projects.c.name, projects.c.boundary_ref, projects.c.status,
                           projects.c.current_revision.label("revision"))
                    .order_by(projects.c.created_at, projects.c.id)
                ).mappings()
                return [Project.model_validate(row) for row in rows]
        except SQLAlchemyError:
            raise SourceUnavailable("database unavailable") from None

    def list_layers(self, project_id: str) -> list[LayerInfo] | None:
        try:
            with self.engine.connect() as connection:
                project = self._project_row(connection, project_id)
                if project is None:
                    return None
                rows = connection.execute(
                    select(revision_layers.c.key, revision_layers.c.title, revision_layers.c.receipt_ids)
                    .where(revision_layers.c.project_id == project_id,
                           revision_layers.c.revision == project.current_revision)
                    .order_by(revision_layers.c.key)
                ).mappings()
                return [LayerInfo(key=r["key"], title=r["title"], receipt_ids=list(r["receipt_ids"]),
                                  available=True) for r in rows]
        except SQLAlchemyError:
            raise SourceUnavailable("database unavailable") from None

    def get_layer(self, project_id: str, key: str) -> dict[str, Any] | None:
        try:
            with self.engine.connect() as connection:
                project = self._project_row(connection, project_id)
                if project is None or project.current_revision is None:
                    return None
                exists = connection.scalar(select(revision_layers.c.key).where(
                    revision_layers.c.project_id == project_id,
                    revision_layers.c.revision == project.current_revision,
                    revision_layers.c.key == key,
                ))
                if exists is None:
                    return None
                body = connection.scalar(text(
                    "SELECT json_build_object('type', 'FeatureCollection', 'features', "
                    "coalesce(json_agg(json_build_object('type', 'Feature', "
                    "'geometry', ST_AsGeoJSON(geom, 7)::json, 'properties', properties) ORDER BY seq), '[]'::json)) "
                    "FROM features WHERE project_id = :p AND revision = :r AND layer = :k"
                ), {"p": project_id, "r": project.current_revision, "k": key})
                return body
        except SQLAlchemyError:
            raise SourceUnavailable("database unavailable") from None

    def list_numbers(self, project_id: str) -> list[NumberEntry] | None:
        try:
            with self.engine.connect() as connection:
                project = self._project_row(connection, project_id)
                if project is None:
                    return None
                rows = connection.scalars(
                    select(revision_numbers.c.entry)
                    .where(revision_numbers.c.project_id == project_id,
                           revision_numbers.c.revision == project.current_revision)
                    .order_by(revision_numbers.c.id)
                )
                return [NumberEntry.model_validate(entry) for entry in rows]
        except SQLAlchemyError:
            raise SourceUnavailable("database unavailable") from None

    def get_city(self, project_id: str, part: str) -> bytes | None:
        try:
            with self.engine.connect() as connection:
                return connection.scalar(
                    select(revision_city_parts.c.body)
                    .select_from(revision_city_parts.join(projects, and_(
                        projects.c.id == revision_city_parts.c.project_id,
                        projects.c.current_revision == revision_city_parts.c.revision,
                    )))
                    .where(revision_city_parts.c.project_id == project_id,
                           revision_city_parts.c.part == part)
                )
        except SQLAlchemyError:
            raise SourceUnavailable("database unavailable") from None

    def close(self) -> None:
        self.engine.dispose()


class UnconfiguredSource:
    """Stands in when ``postgis`` is chosen but no database is configured."""

    name = "postgis"

    def ready(self) -> bool:
        return False

    def list_projects(self) -> list[Project]:
        raise SourceUnavailable("DATABASE_URL is not set")

    def list_layers(self, project_id: str) -> list[LayerInfo] | None:
        raise SourceUnavailable("DATABASE_URL is not set")

    def get_layer(self, project_id: str, key: str) -> dict[str, Any] | None:
        raise SourceUnavailable("DATABASE_URL is not set")

    def list_numbers(self, project_id: str) -> list[NumberEntry] | None:
        raise SourceUnavailable("DATABASE_URL is not set")

    def close(self) -> None:
        pass


def create_data_source() -> DataSource:
    url = database_url()
    choice = os.environ.get("TWIN_DATA_SOURCE") or ("postgis" if url else "fixture")
    if choice == "fixture":
        root = Path(os.environ.get("TWIN_FIXTURE_ROOT") or REPO_ROOT)
        return FixtureSource(root)
    if choice == "postgis":
        return PostGISSource(create_database_engine(url)) if url else UnconfiguredSource()
    raise RuntimeError("TWIN_DATA_SOURCE must be 'fixture' or 'postgis'")
