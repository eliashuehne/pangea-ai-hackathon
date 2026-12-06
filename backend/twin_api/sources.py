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
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel
from sqlalchemy import and_, select, text
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from .agreement.models import Comparison
from .db import (
    create_database_engine,
    database_url,
    project_jobs,
    projects,
    revision_assets,
    revision_city_parts,
    revision_comparisons,
    revision_layers,
    revision_numbers,
)
from .paths import REPO_ROOT
from .register import for_project
from .storage import default_storage, sha256_file


class Project(BaseModel):
    id: str
    name: str
    # Saved PangeAI boundary; null until the worker's find_place call has run.
    boundary_ref: str | None
    # new, locating, not_found, located, importing, ready or failed (twin_api.workflow.run).
    status: str = "ready"
    # The published revision the viewer reads; null before the first import.
    revision: int | None = None
    # Summary for the project gallery. The fixture source leaves these null.
    country: str | None = None
    residents: float | None = None  # check_city residents, receipt check_call_id
    hazards_passing: int | None = None
    hazards_minimum: int | None = None
    check_call_id: str | None = None
    message: str | None = None  # why locating or importing failed
    updated_at: datetime | None = None
    job: JobProgress | None = None  # the latest job, for progress while it runs
    thumbnail: str | None = None  # href of the 3D preview of the current revision
    thumbnail_build: str | None = None  # deployed build the preview was captured on


class JobProgress(BaseModel):
    kind: str
    state: str
    step: str | None = None
    steps_done: int = 0
    steps_total: int = 0
    message: str | None = None


Project.model_rebuild()

THUMBNAIL_KEY = "thumbnail"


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


class GridBand(BaseModel):
    layer: str
    unit: str | None = None
    aggregation: str | None = None


class Extent(BaseModel):
    west: float
    south: float
    east: float
    north: float


class GridMeta(BaseModel):
    width: int
    height: int
    cell_m: float | None
    crs: str = "EPSG:4326"
    extent: Extent
    nodata: str | float | None = None
    bands: list[GridBand]


class AssetInfo(BaseModel):
    """A file of the current revision, such as an export_grid GeoTIFF."""

    key: str
    kind: str  # grid, json, image
    title: str
    media_type: str
    bytes: int
    sha256: str
    receipt_ids: list[str]
    meta: GridMeta | dict[str, Any]  # GridMeta for grids; free-form for json and image assets


class SourceUnavailable(Exception):
    """The configured source cannot answer right now (for example, the database is down)."""


class DataSource(Protocol):
    name: str

    def ready(self) -> bool: ...

    def list_projects(self) -> list[Project]: ...

    def list_layers(self, project_id: str) -> list[LayerInfo] | None:
        """Layers of a project, or None if the project does not exist."""
        ...

    def get_layer(self, project_id: str, key: str, *, proposal: str | None = None) -> dict[str, Any] | None:
        """A layer as a GeoJSON FeatureCollection, or None if it is unknown or not built yet."""
        ...

    def list_numbers(self, project_id: str) -> list[NumberEntry] | None:
        """The project's number register, or None if the project does not exist."""
        ...

    def comparisons(self, project_id: str) -> list[Comparison] | None:
        """Source-agreement comparisons of the current revision, or None if the
        project does not exist. Empty when the revision has none."""
        ...

    def get_city(self, project_id: str, part: str) -> bytes | None:
        """One city part of the 3D twin (see ``twin_api.city.models``) as a JSON document,
        or None if the project or part is unknown or not built yet."""
        ...

    def get_city_asset(self, project_id: str, name: str) -> bytes | None:
        """A binary city asset (an aerial photo named in the ``ortho`` part), or None."""
        ...

    def city_tile_path(self, project_id: str, name: str, path: str) -> Path | None:
        """The local file of one file of a 3D Tiles tileset of the current revision
        (asset kind ``tileset``, key ``tiles.<name>``, twin_api.lidar.tiles), or None."""
        ...

    def list_assets(self, project_id: str) -> list[AssetInfo] | None:
        """Files of the project's current revision, or None if the project does not exist."""
        ...

    def asset_path(self, project_id: str, key: str) -> tuple[AssetInfo, Path] | None:
        """An asset of the current revision and the local path of its bytes, or None."""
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

    def get_layer(self, project_id: str, key: str, *, proposal: str | None = None) -> dict[str, Any] | None:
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
        return [NumberEntry.model_validate(n) for n in for_project(register["numbers"], project_id)]

    def comparisons(self, project_id: str) -> list[Comparison] | None:
        entry = self._projects.get(project_id)
        if entry is None:
            return None
        relative = entry.get("comparisons")
        path = self._path(relative) if relative else None
        if path is None or not path.is_file():
            return []
        data = json.loads(path.read_text(encoding="utf-8"))
        return [Comparison.model_validate(c) for c in data["comparisons"]]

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
        if folder is None or not re.fullmatch(r"[a-z0-9_-]+\.(jpg|png)", name):
            return None
        path = self._path(f"{folder}/{name}")
        return path.read_bytes() if path.is_file() else None

    def city_tile_path(self, project_id: str, name: str, path: str) -> Path | None:
        return None  # tilesets come from imports only

    def _asset(self, key: str, asset: dict[str, Any]) -> tuple[AssetInfo, Path] | None:
        path = self._path(asset["path"])
        if not path.is_file():
            return None
        sha, size = sha256_file(path)
        info = AssetInfo(key=key, kind=asset.get("kind", "grid"), title=asset["title"],
                         media_type=asset.get("media_type", "image/tiff"), bytes=size, sha256=sha,
                         receipt_ids=asset.get("receipt_ids", []), meta=asset["meta"])
        return info, path

    def list_assets(self, project_id: str) -> list[AssetInfo] | None:
        entry = self._projects.get(project_id)
        if entry is None:
            return None
        found = (self._asset(k, a) for k, a in sorted((entry.get("assets") or {}).items()))
        return [f[0] for f in found if f]

    def asset_path(self, project_id: str, key: str) -> tuple[AssetInfo, Path] | None:
        entry = self._projects.get(project_id)
        asset = (entry.get("assets") or {}).get(key) if entry else None
        return self._asset(key, asset) if asset else None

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
                           projects.c.current_revision, projects.c.place, projects.c.check,
                           projects.c.message, projects.c.updated_at)
                    .order_by(projects.c.created_at, projects.c.id)
                ).mappings().all()
                jobs = {
                    row["project_id"]: row
                    for row in connection.execute(
                        select(project_jobs.c.project_id, project_jobs.c.kind, project_jobs.c.state,
                               project_jobs.c.step, project_jobs.c.steps_done, project_jobs.c.steps_total,
                               project_jobs.c.message, project_jobs.c.updated_at)
                        .where(project_jobs.c.kind.notin_(("save_city", "planner")))
                        .ext(distinct_on(project_jobs.c.project_id))
                        .order_by(project_jobs.c.project_id, project_jobs.c.created_at.desc())
                    ).mappings()
                }
                thumbs = {
                    row["project_id"]: (row["sha256"], (row["meta"] or {}).get("view"), (row["meta"] or {}).get("build"))
                    for row in connection.execute(
                        select(revision_assets.c.project_id, revision_assets.c.sha256, revision_assets.c.meta)
                        .select_from(revision_assets.join(projects, and_(
                            projects.c.id == revision_assets.c.project_id,
                            projects.c.current_revision == revision_assets.c.revision,
                        )))
                        .where(revision_assets.c.key == THUMBNAIL_KEY)
                    ).mappings()
                }
        except SQLAlchemyError:
            raise SourceUnavailable("database unavailable") from None
        return [self._summary(row, jobs.get(row["id"]), thumbs.get(row["id"])) for row in rows]

    @staticmethod
    def _summary(row, job, thumbnail: tuple[str, str | None, str | None] | None) -> Project:
        thumb_sha, thumb_view, thumb_build = thumbnail or (None, None, None)
        thumb_variant = "&view=city-center" if thumb_view == "city-center" else ""
        place = row["place"] or {}
        check = row["check"] or {}
        updated = row["updated_at"]
        if job is not None and job["updated_at"] and (updated is None or job["updated_at"] > updated):
            updated = job["updated_at"]
        return Project(
            id=row["id"], name=row["name"], boundary_ref=row["boundary_ref"], status=row["status"],
            revision=row["current_revision"], country=place.get("country"),
            residents=check.get("residents"), hazards_passing=check.get("hazards_passing"),
            hazards_minimum=check.get("hazards_minimum"), check_call_id=check.get("call_id"),
            message=row["message"], updated_at=updated,
            job=JobProgress.model_validate({k: v for k, v in job.items() if k not in ("project_id", "updated_at")})
            if job is not None else None,
            thumbnail=(f"/api/v1/projects/{row['id']}/assets/{THUMBNAIL_KEY}?v={thumb_sha}{thumb_variant}"
                       if thumb_sha else None),
            thumbnail_build=thumb_build,
        )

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

    def get_layer(self, project_id: str, key: str, *, proposal: str | None = None) -> dict[str, Any] | None:
        from .planner.proposals import get_plan_layer

        try:
            with self.engine.connect() as connection:
                project = self._project_row(connection, project_id)
                if project is None:
                    return None
                if key.startswith("plan."):
                    found = get_plan_layer(connection, project_id, key, proposal=proposal)
                    if found is not None or proposal is not None:
                        return found
                if project.current_revision is None:
                    return None
                exists = connection.scalar(select(revision_layers.c.key).where(
                    revision_layers.c.project_id == project_id,
                    revision_layers.c.revision == project.current_revision,
                    revision_layers.c.key == key,
                ))
                if exists is not None:
                    return connection.scalar(text(
                        "SELECT json_build_object('type', 'FeatureCollection', 'features', "
                        "coalesce(json_agg(json_build_object('type', 'Feature', "
                        "'geometry', ST_AsGeoJSON(geom, 7)::json, 'properties', properties) ORDER BY seq), '[]'::json)) "
                        "FROM features WHERE project_id = :p AND revision = :r AND layer = :k"
                    ), {"p": project_id, "r": project.current_revision, "k": key})
                # Frame sequences are JSON layers without individual feature rows.
                storage_key = connection.scalar(select(revision_assets.c.storage_key).where(
                    revision_assets.c.project_id == project_id,
                    revision_assets.c.revision == project.current_revision,
                    revision_assets.c.key == key,
                    revision_assets.c.kind == "json",
                ))
            if storage_key is None:
                return None
            return json.loads(default_storage().path(storage_key).read_text(encoding="utf-8"))
        except SQLAlchemyError:
            raise SourceUnavailable("database unavailable") from None
        except (OSError, ValueError):
            raise SourceUnavailable("stored JSON layer unavailable") from None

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

    def comparisons(self, project_id: str) -> list[Comparison] | None:
        try:
            with self.engine.connect() as connection:
                project = self._project_row(connection, project_id)
                if project is None:
                    return None
                rows = connection.scalars(
                    select(revision_comparisons.c.entry)
                    .where(revision_comparisons.c.project_id == project_id,
                           revision_comparisons.c.revision == project.current_revision)
                    .order_by(revision_comparisons.c.key)
                )
                return [Comparison.model_validate(entry) for entry in rows]
        except SQLAlchemyError:
            raise SourceUnavailable("database unavailable") from None

    def _asset_rows(self, connection, project_id: str, key: str | None = None):
        query = (
            select(revision_assets)
            .select_from(revision_assets.join(projects, and_(
                projects.c.id == revision_assets.c.project_id,
                projects.c.current_revision == revision_assets.c.revision,
            )))
            .where(revision_assets.c.project_id == project_id)
            .order_by(revision_assets.c.key)
        )
        if key is not None:
            query = query.where(revision_assets.c.key == key)
        return connection.execute(query).mappings()

    @staticmethod
    def _asset_info(row) -> AssetInfo:
        return AssetInfo(key=row["key"], kind=row["kind"], title=row["title"], media_type=row["media_type"],
                         bytes=row["bytes"], sha256=row["sha256"], receipt_ids=list(row["receipt_ids"]),
                         meta=row["meta"])

    def list_assets(self, project_id: str) -> list[AssetInfo] | None:
        try:
            with self.engine.connect() as connection:
                if self._project_row(connection, project_id) is None:
                    return None
                return [self._asset_info(r) for r in self._asset_rows(connection, project_id)]
        except SQLAlchemyError:
            raise SourceUnavailable("database unavailable") from None

    def asset_path(self, project_id: str, key: str) -> tuple[AssetInfo, Path] | None:
        try:
            with self.engine.connect() as connection:
                row = self._asset_rows(connection, project_id, key).first()
        except SQLAlchemyError:
            raise SourceUnavailable("database unavailable") from None
        if row is None:
            return None
        path = default_storage().path(row["storage_key"])
        return (self._asset_info(row), path) if path.is_file() else None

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

    def get_city_asset(self, project_id: str, name: str) -> bytes | None:
        # Aerial photos are stored as city parts named "ortho/<file>" (twin_api.city.seed).
        if not re.fullmatch(r"[a-z0-9_-]+\.(jpg|png)", name):
            return None
        return self.get_city(project_id, f"ortho/{name}")

    def city_tile_path(self, project_id: str, name: str, path: str) -> Path | None:
        try:
            with self.engine.connect() as connection:
                row = self._asset_rows(connection, project_id, f"tiles.{name}").first()
        except SQLAlchemyError:
            raise SourceUnavailable("database unavailable") from None
        if row is None or row["kind"] != "tileset":
            return None
        record = (row["meta"] or {}).get("files", {}).get(path)
        if not record:
            return None
        local = default_storage().path(record["sha256"])
        return local if local.is_file() else None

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

    def comparisons(self, project_id: str) -> list[Comparison] | None:
        raise SourceUnavailable("DATABASE_URL is not set")

    def get_city(self, project_id: str, part: str) -> bytes | None:
        raise SourceUnavailable("DATABASE_URL is not set")

    def get_city_asset(self, project_id: str, name: str) -> bytes | None:
        raise SourceUnavailable("DATABASE_URL is not set")

    def city_tile_path(self, project_id: str, name: str, path: str) -> Path | None:
        raise SourceUnavailable("DATABASE_URL is not set")

    def list_assets(self, project_id: str) -> list[AssetInfo] | None:
        raise SourceUnavailable("DATABASE_URL is not set")

    def asset_path(self, project_id: str, key: str) -> tuple[AssetInfo, Path] | None:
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
