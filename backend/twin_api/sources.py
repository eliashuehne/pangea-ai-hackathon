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
import re
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel
from sqlalchemy import select, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from .db import create_database_engine, database_url, projects

from .paths import REPO_ROOT


class Project(BaseModel):
    id: str
    name: str
    boundary_ref: str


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

    def get_city(self, project_id: str, part: str) -> bytes | None:
        """One city part of the 3D twin (see ``twin_api.city.models``) as a JSON document,
        or None if the project or part is unknown or not built yet."""
        ...

    def get_city_asset(self, project_id: str, name: str) -> bytes | None:
        """A binary city asset (an aerial photo named in the ``ortho`` part), or None."""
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

    def get_city(self, project_id: str, part: str) -> bytes | None:
        entry = self._projects.get(project_id)
        relative = entry.get("city", {}).get(part) if entry else None
        if relative is None:
            return None
        path = self._path(relative)
        return path.read_bytes() if path.is_file() else None

    def get_city_asset(self, project_id: str, name: str) -> bytes | None:
        entry = self._projects.get(project_id)
        folder = entry.get("city_assets") if entry else None
        if folder is None or not re.fullmatch(r"[a-z0-9_-]+\.jpg", name):
            return None
        path = self._path(f"{folder}/{name}")
        return path.read_bytes() if path.is_file() else None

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

    def list_projects(self) -> list[Project]:
        try:
            with self.engine.connect() as connection:
                rows = connection.execute(select(projects).order_by(projects.c.id)).mappings()
                return [Project.model_validate(row) for row in rows]
        except SQLAlchemyError:
            raise SourceUnavailable("database unavailable") from None

    def list_layers(self, project_id: str) -> list[LayerInfo] | None:
        if not any(p.id == project_id for p in self.list_projects()):
            return None
        return []

    def get_layer(self, project_id: str, key: str) -> dict[str, Any] | None:
        return None

    def list_numbers(self, project_id: str) -> list[NumberEntry] | None:
        # The register table arrives with the import jobs; until then the list is empty.
        if not any(p.id == project_id for p in self.list_projects()):
            return None
        return []

    def get_city(self, project_id: str, part: str) -> bytes | None:
        # City tables arrive with the import jobs (follow-up: load twin_api.city.build
        # output into PostGIS); until then this source has no city parts.
        if not any(p.id == project_id for p in self.list_projects()):
            return None
        return None

    def get_city_asset(self, project_id: str, name: str) -> bytes | None:
        # Follow-up with the city parts: aerial photos as revision assets in PostGIS.
        if not any(p.id == project_id for p in self.list_projects()):
            return None
        return None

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

    def get_city(self, project_id: str, part: str) -> bytes | None:
        raise SourceUnavailable("DATABASE_URL is not set")

    def get_city_asset(self, project_id: str, name: str) -> bytes | None:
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
