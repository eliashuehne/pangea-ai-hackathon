import os

from sqlalchemy import (
    BigInteger,
    Column,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    LargeBinary,
    MetaData,
    Table,
    Text,
    create_engine,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.types import UserDefinedType


class Geometry(UserDefinedType):
    """A PostGIS geometry column in EPSG:4326. Values go in and out as GeoJSON text
    through ST_GeomFromGeoJSON / ST_AsGeoJSON in the queries."""

    cache_ok = True

    def get_col_spec(self, **kw):
        return "geometry(Geometry, 4326)"


metadata = MetaData()

projects = Table(
    "projects",
    metadata,
    Column("id", Text, primary_key=True),
    Column("name", Text, nullable=False),
    # Saved PangeAI boundary reference; null until find_place has run.
    Column("boundary_ref", Text),
    # locating, not_found, located, importing, ready, failed (see twin_api.workflow).
    Column("status", Text, nullable=False, server_default="ready"),
    Column("query", JSONB),
    Column("place", JSONB),
    Column("check", JSONB),
    Column("message", Text),
    Column("boundary", Geometry),
    Column("current_revision", Integer),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

# One row per worker job of a project: a place lookup or a data import.
project_jobs = Table(
    "project_jobs",
    metadata,
    Column("id", Text, primary_key=True),
    Column("project_id", Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
    Column("kind", Text, nullable=False),  # locate, import
    Column("state", Text, nullable=False),  # queued, running, succeeded, failed
    Column("step", Text),
    Column("steps_done", Integer, nullable=False, server_default="0"),
    Column("steps_total", Integer, nullable=False, server_default="0"),
    Column("message", Text),
    Column("revision", Integer),
    Column("queue_job_id", BigInteger),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

# An immutable, published snapshot of a project's data. projects.current_revision
# moves to a new revision only after all its rows are written.
revisions = Table(
    "revisions",
    metadata,
    Column("project_id", Text, ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True),
    Column("revision", Integer, primary_key=True),
    Column("job_id", Text, ForeignKey("project_jobs.id", ondelete="SET NULL")),
    Column("data_version", Text),
    Column("receipt_ids", ARRAY(Text), nullable=False, server_default="{}"),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

_revision_fk = ForeignKeyConstraint(
    ["project_id", "revision"], ["revisions.project_id", "revisions.revision"], ondelete="CASCADE"
)

revision_layers = Table(
    "revision_layers",
    metadata,
    Column("project_id", Text, primary_key=True),
    Column("revision", Integer, primary_key=True),
    Column("key", Text, primary_key=True),
    Column("title", Text, nullable=False),
    Column("receipt_ids", ARRAY(Text), nullable=False, server_default="{}"),
    Column("feature_count", Integer, nullable=False, server_default="0"),
    _revision_fk,
)

features = Table(
    "features",
    metadata,
    Column("project_id", Text, primary_key=True),
    Column("revision", Integer, primary_key=True),
    Column("layer", Text, primary_key=True),
    Column("seq", Integer, primary_key=True),
    Column("geom", Geometry, nullable=False),
    Column("properties", JSONB, nullable=False, server_default="{}"),
    ForeignKeyConstraint(
        ["project_id", "revision", "layer"],
        ["revision_layers.project_id", "revision_layers.revision", "revision_layers.key"],
        ondelete="CASCADE",
    ),
)

revision_numbers = Table(
    "revision_numbers",
    metadata,
    Column("project_id", Text, primary_key=True),
    Column("revision", Integer, primary_key=True),
    Column("id", Text, primary_key=True),
    Column("entry", JSONB, nullable=False),  # a NumberEntry
    ForeignKeyConstraint(
        ["project_id", "revision"], ["revisions.project_id", "revisions.revision"], ondelete="CASCADE"
    ),
)

# One source-agreement Comparison per defined pair present in the revision
# (twin_api.agreement). Absent for revisions imported before the stage existed.
revision_comparisons = Table(
    "revision_comparisons",
    metadata,
    Column("project_id", Text, primary_key=True),
    Column("revision", Integer, primary_key=True),
    Column("key", Text, primary_key=True),
    Column("entry", JSONB, nullable=False),  # a Comparison
    ForeignKeyConstraint(
        ["project_id", "revision"], ["revisions.project_id", "revisions.revision"], ondelete="CASCADE"
    ),
)

# Browser-ready city parts of the 3D twin (twin_api.city), one JSON document each.
revision_city_parts = Table(
    "revision_city_parts",
    metadata,
    Column("project_id", Text, primary_key=True),
    Column("revision", Integer, primary_key=True),
    Column("part", Text, primary_key=True),
    Column("body", LargeBinary, nullable=False),
    ForeignKeyConstraint(
        ["project_id", "revision"], ["revisions.project_id", "revisions.revision"], ondelete="CASCADE"
    ),
)

# Files of a revision (export_grid GeoTIFFs), stored by twin_api.storage under their
# SHA-256. meta holds width, height, cell_m, extent and bands.
revision_assets = Table(
    "revision_assets",
    metadata,
    Column("project_id", Text, primary_key=True),
    Column("revision", Integer, primary_key=True),
    Column("key", Text, primary_key=True),
    Column("kind", Text, nullable=False),  # grid
    Column("title", Text, nullable=False),
    Column("storage_key", Text, nullable=False),
    Column("media_type", Text, nullable=False),
    Column("bytes", BigInteger, nullable=False),
    Column("sha256", Text, nullable=False),
    Column("receipt_ids", ARRAY(Text), nullable=False, server_default="{}"),
    Column("meta", JSONB, nullable=False, server_default="{}"),
    ForeignKeyConstraint(
        ["project_id", "revision"], ["revisions.project_id", "revisions.revision"], ondelete="CASCADE"
    ),
)

# Every finished PangeAI call a job made, as written to the call log, and every
# open-data request (twin_api.opendata, source != "pangeai", call_id "src_...").
receipts = Table(
    "receipts",
    metadata,
    Column("project_id", Text, ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True),
    Column("call_id", Text, primary_key=True),
    Column("job_id", Text, ForeignKey("project_jobs.id", ondelete="SET NULL")),
    Column("tool", Text, nullable=False),
    Column("args", JSONB, nullable=False),
    Column("data_version", Text),
    Column("summary", Text),
    Column("files", JSONB, nullable=False, server_default="[]"),
    Column("ts_utc", Text),
    Column("source", Text, nullable=False, server_default="pangeai"),
    Column("license", Text),
    Column("attribution", Text),
    Column("sha256", Text),
)


# Data migrations that have run, by id (see twin_api/data_migrations/).
data_migrations = Table(
    "data_migrations",
    metadata,
    Column("id", Text, primary_key=True),
    Column("description", Text, nullable=False),
    Column("applied_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

def database_url() -> URL | None:
    value = os.environ.get("DATABASE_URL")
    if not value:
        return None

    try:
        url = make_url(value)
    except (ArgumentError, ValueError):
        raise RuntimeError("DATABASE_URL must be a PostgreSQL URL") from None
    if url.drivername not in {"postgres", "postgresql", "postgresql+psycopg"}:
        raise RuntimeError("DATABASE_URL must be a PostgreSQL URL")
    return url.set(drivername="postgresql+psycopg")


def require_database_url() -> URL:
    url = database_url()
    if url is None:
        raise RuntimeError("DATABASE_URL is required")
    return url


def create_database_engine(url: URL, **kwargs):
    return create_engine(
        url,
        connect_args={"connect_timeout": 2},
        hide_parameters=True,
        pool_pre_ping=True,
        **kwargs,
    )
