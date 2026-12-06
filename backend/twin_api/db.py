import os

from sqlalchemy import (
    BigInteger,
    Column,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Integer,
    LargeBinary,
    MetaData,
    SmallInteger,
    Table,
    Text,
    create_engine,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, BYTEA, JSONB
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
    Column("selected_proposal", Text),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

# One row per worker job of a project.
project_jobs = Table(
    "project_jobs",
    metadata,
    Column("id", Text, primary_key=True),
    Column("project_id", Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
    Column("kind", Text, nullable=False),  # locate, import, save_city, planner
    Column("state", Text, nullable=False),  # queued, running, succeeded, failed
    Column("step", Text),
    Column("steps_done", Integer, nullable=False, server_default="0"),
    Column("steps_total", Integer, nullable=False, server_default="0"),
    Column("message", Text),
    Column("revision", Integer),
    Column("queue_job_id", BigInteger),
    Column("import_progress", JSONB),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

save_city_runs = Table(
    "save_city_runs",
    metadata,
    Column("job_id", Text, ForeignKey("project_jobs.id", ondelete="CASCADE"), primary_key=True),
    Column("baseline_commit", BYTEA, nullable=False),
    Column("mode", Text, nullable=False, server_default="save_city"),
    Column("params", JSONB, nullable=False, server_default="{}"),
    Column("checkpoint", JSONB, nullable=False, server_default="{}"),
    Column("manifest", JSONB),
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

# Runtime settings changed from the admin UI and shared between API and worker.
app_settings = Table(
    "app_settings",
    metadata,
    Column("key", Text, primary_key=True),
    Column("value", JSONB, nullable=False, server_default="{}"),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

# --- Revision history (docs/design/revision-history.md, migration 0007) -------------
# Content-addressed objects: every hash is the SHA-256 of the object's canonical form
# (twin_api.history.hashing). The tables are insert-only (database triggers).

blobs = Table(
    "blobs",
    metadata,
    Column("project_id", Text, ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True),
    Column("hash", BYTEA, primary_key=True),
    Column("media_type", Text, nullable=False),
    Column("bytes", BigInteger, nullable=False),
    Column("body", BYTEA),
    Column("storage_key", Text),  # hex SHA-256 in twin_api.storage when body is null
)

feature_versions = Table(
    "feature_versions",
    metadata,
    Column("project_id", Text, ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True),
    Column("hash", BYTEA, primary_key=True),
    Column("feature_id", Text, nullable=False),
    Column("geom", Geometry, nullable=False),
    Column("properties", JSONB, nullable=False, server_default="{}"),
)

# kind: root (one per state), layer (meta: title, receipt_ids, feature_count), bucket
# (features whose sha256(feature_id) starts with the bucket name), asset (a grid file).
trees = Table(
    "trees",
    metadata,
    Column("project_id", Text, ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True),
    Column("hash", BYTEA, primary_key=True),
    Column("kind", Text, nullable=False),
    Column("meta", JSONB, nullable=False, server_default="{}"),
    Column("entry_count", Integer, nullable=False),
)

tree_entries = Table(
    "tree_entries",
    metadata,
    Column("project_id", Text, primary_key=True),
    Column("tree_hash", BYTEA, primary_key=True),
    Column("name", Text, primary_key=True),
    Column("child_kind", Text, nullable=False),  # tree, blob, feature
    Column("child_hash", BYTEA, nullable=False),
    ForeignKeyConstraint(["project_id", "tree_hash"], ["trees.project_id", "trees.hash"], ondelete="CASCADE"),
)

commits = Table(
    "commits",
    metadata,
    Column("project_id", Text, ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True),
    Column("hash", BYTEA, primary_key=True),
    Column("tree_hash", BYTEA, nullable=False),
    Column("author_kind", Text, nullable=False),  # human, agent, pipeline
    Column("author", Text, nullable=False),
    Column("job_id", Text, ForeignKey("project_jobs.id", ondelete="SET NULL")),
    Column("message", Text, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("change_count", Integer, nullable=False),
    Column("receipt_ids", ARRAY(Text), nullable=False, server_default="{}"),
    Column("revision", Integer),  # the published revision an import commit records
    ForeignKeyConstraint(["project_id", "tree_hash"], ["trees.project_id", "trees.hash"]),
)

commit_parents = Table(
    "commit_parents",
    metadata,
    Column("project_id", Text, primary_key=True),
    Column("commit_hash", BYTEA, primary_key=True),
    Column("ord", SmallInteger, primary_key=True),
    Column("parent_hash", BYTEA, nullable=False),
    ForeignKeyConstraint(["project_id", "commit_hash"], ["commits.project_id", "commits.hash"], ondelete="CASCADE"),
    ForeignKeyConstraint(["project_id", "parent_hash"], ["commits.project_id", "commits.hash"], ondelete="CASCADE"),
)

# The patch of a commit against its first parent. path: layers/<key>/<feature_id>,
# layers/<key> (layer meta), grids/<key>.
commit_changes = Table(
    "commit_changes",
    metadata,
    Column("project_id", Text, primary_key=True),
    Column("commit_hash", BYTEA, primary_key=True),
    Column("path", Text, primary_key=True),
    Column("op", Text, nullable=False),  # add, modify, delete
    Column("old_hash", BYTEA),
    Column("new_hash", BYTEA),
    ForeignKeyConstraint(["project_id", "commit_hash"], ["commits.project_id", "commits.hash"], ondelete="CASCADE"),
)

refs = Table(
    "refs",
    metadata,
    Column("project_id", Text, ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True),
    Column("name", Text, primary_key=True),  # baseline, proposals/<slug>, baseline/r<n>
    Column("kind", Text, nullable=False),  # branch, tag
    Column("commit_hash", BYTEA, nullable=False),
    Column("title", Text),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    ForeignKeyConstraint(["project_id", "commit_hash"], ["commits.project_id", "commits.hash"]),
)

ref_log = Table(
    "ref_log",
    metadata,
    Column("id", BigInteger, Identity(always=True), primary_key=True),
    Column("project_id", Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
    Column("name", Text, nullable=False),
    Column("old_hash", BYTEA),
    Column("new_hash", BYTEA, nullable=False),
    Column("actor_kind", Text, nullable=False),
    Column("actor", Text, nullable=False),
    Column("reason", Text, nullable=False),
    Column("at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

# --- Derivations (docs/design/revision-history.md, section 10; migration 0008) --------
# Results computed from a state, cached by (kind, tree_hash, recipe, params_hash).

derivations = Table(
    "derivations",
    metadata,
    Column("project_id", Text, ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True),
    Column("id", Text, primary_key=True),
    Column("kind", Text, nullable=False),  # health_evaluation, ...
    Column("tree_hash", BYTEA, nullable=False),
    Column("commit_hash", BYTEA),  # the commit that asked first
    Column("recipe", Text, nullable=False),  # module@version, e.g. twin_api.health.engine@1
    Column("params", JSONB, nullable=False, server_default="{}"),
    Column("params_hash", Text, nullable=False),
    Column("state", Text, nullable=False),  # running, succeeded, failed
    Column("error", Text),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("finished_at", DateTime(timezone=True)),
    ForeignKeyConstraint(["project_id", "tree_hash"], ["trees.project_id", "trees.hash"]),
    ForeignKeyConstraint(["project_id", "commit_hash"], ["commits.project_id", "commits.hash"]),
)

derived_numbers = Table(
    "derived_numbers",
    metadata,
    Column("project_id", Text, primary_key=True),
    Column("derivation_id", Text, primary_key=True),
    Column("id", Text, primary_key=True),
    Column("entry", JSONB, nullable=False),
    Column("call_ids", ARRAY(Text), nullable=False),  # never empty: check in 0008
    ForeignKeyConstraint(["project_id", "derivation_id"],
                         ["derivations.project_id", "derivations.id"], ondelete="CASCADE"),
)

derivation_outputs = Table(
    "derivation_outputs",
    metadata,
    Column("project_id", Text, primary_key=True),
    Column("derivation_id", Text, primary_key=True),
    Column("name", Text, primary_key=True),  # evaluation.json, ...
    Column("blob_hash", BYTEA, nullable=False),
    ForeignKeyConstraint(["project_id", "derivation_id"],
                         ["derivations.project_id", "derivations.id"], ondelete="CASCADE"),
    ForeignKeyConstraint(["project_id", "blob_hash"], ["blobs.project_id", "blobs.hash"],
                         ondelete="CASCADE"),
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
