"""Project workflow: status and place on projects, jobs, revisions, layers, features, numbers, city parts, receipts."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

revision = "0002_project_workflow"
down_revision = "0001_projects"
branch_labels = None
depends_on = None

NOW = sa.text("now()")


def _geometry() -> sa.types.TypeEngine:
    class Geometry(sa.types.UserDefinedType):
        cache_ok = True

        def get_col_spec(self, **kw):
            return "geometry(Geometry, 4326)"

    return Geometry()


def upgrade() -> None:
    op.alter_column("projects", "boundary_ref", nullable=True)
    op.add_column("projects", sa.Column("status", sa.Text, nullable=False, server_default="ready"))
    op.add_column("projects", sa.Column("query", JSONB))
    op.add_column("projects", sa.Column("place", JSONB))
    op.add_column("projects", sa.Column("check", JSONB))
    op.add_column("projects", sa.Column("message", sa.Text))
    op.add_column("projects", sa.Column("boundary", _geometry()))
    op.add_column("projects", sa.Column("current_revision", sa.Integer))
    op.add_column("projects", sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW))
    op.add_column("projects", sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW))

    op.create_table(
        "project_jobs",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("project_id", sa.Text, sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("state", sa.Text, nullable=False),
        sa.Column("step", sa.Text),
        sa.Column("steps_done", sa.Integer, nullable=False, server_default="0"),
        sa.Column("steps_total", sa.Integer, nullable=False, server_default="0"),
        sa.Column("message", sa.Text),
        sa.Column("revision", sa.Integer),
        sa.Column("queue_job_id", sa.BigInteger),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
    )
    op.create_index("project_jobs_project", "project_jobs", ["project_id", "created_at"])

    op.create_table(
        "revisions",
        sa.Column("project_id", sa.Text, sa.ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("revision", sa.Integer, primary_key=True),
        sa.Column("job_id", sa.Text, sa.ForeignKey("project_jobs.id", ondelete="SET NULL")),
        sa.Column("data_version", sa.Text),
        sa.Column("receipt_ids", ARRAY(sa.Text), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
    )
    revision_fk = lambda: sa.ForeignKeyConstraint(  # noqa: E731
        ["project_id", "revision"], ["revisions.project_id", "revisions.revision"], ondelete="CASCADE"
    )
    op.create_table(
        "revision_layers",
        sa.Column("project_id", sa.Text, primary_key=True),
        sa.Column("revision", sa.Integer, primary_key=True),
        sa.Column("key", sa.Text, primary_key=True),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("receipt_ids", ARRAY(sa.Text), nullable=False, server_default="{}"),
        sa.Column("feature_count", sa.Integer, nullable=False, server_default="0"),
        revision_fk(),
    )
    op.create_table(
        "features",
        sa.Column("project_id", sa.Text, primary_key=True),
        sa.Column("revision", sa.Integer, primary_key=True),
        sa.Column("layer", sa.Text, primary_key=True),
        sa.Column("seq", sa.Integer, primary_key=True),
        sa.Column("geom", _geometry(), nullable=False),
        sa.Column("properties", JSONB, nullable=False, server_default="{}"),
        sa.ForeignKeyConstraint(
            ["project_id", "revision", "layer"],
            ["revision_layers.project_id", "revision_layers.revision", "revision_layers.key"],
            ondelete="CASCADE",
        ),
    )
    op.execute("CREATE INDEX features_geom ON features USING gist (geom)")
    op.create_table(
        "revision_numbers",
        sa.Column("project_id", sa.Text, primary_key=True),
        sa.Column("revision", sa.Integer, primary_key=True),
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("entry", JSONB, nullable=False),
        revision_fk(),
    )
    op.create_table(
        "revision_city_parts",
        sa.Column("project_id", sa.Text, primary_key=True),
        sa.Column("revision", sa.Integer, primary_key=True),
        sa.Column("part", sa.Text, primary_key=True),
        sa.Column("body", sa.LargeBinary, nullable=False),
        revision_fk(),
    )
    op.create_table(
        "receipts",
        sa.Column("project_id", sa.Text, sa.ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("call_id", sa.Text, primary_key=True),
        sa.Column("job_id", sa.Text, sa.ForeignKey("project_jobs.id", ondelete="SET NULL")),
        sa.Column("tool", sa.Text, nullable=False),
        sa.Column("args", JSONB, nullable=False),
        sa.Column("data_version", sa.Text),
        sa.Column("summary", sa.Text),
        sa.Column("files", JSONB, nullable=False, server_default="[]"),
        sa.Column("ts_utc", sa.Text),
    )


def downgrade() -> None:
    for table in ("receipts", "revision_city_parts", "revision_numbers", "features",
                  "revision_layers", "revisions", "project_jobs"):
        op.drop_table(table)
    for column in ("updated_at", "created_at", "current_revision", "boundary", "message",
                   "check", "place", "query", "status"):
        op.drop_column("projects", column)
    op.alter_column("projects", "boundary_ref", nullable=False)
