"""Checkpoint and manifest storage for Save the city runs."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import BYTEA, JSONB

revision = "0009_save_city_runs"
down_revision = "0007_revision_history"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "save_city_runs",
        sa.Column("job_id", sa.Text, sa.ForeignKey("project_jobs.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("baseline_commit", BYTEA, nullable=False),
        sa.Column("checkpoint", JSONB, nullable=False, server_default="{}"),
        sa.Column("manifest", JSONB),
        sa.CheckConstraint("length(baseline_commit) = 32", name="save_city_baseline_hash"),
    )


def downgrade() -> None:
    op.drop_table("save_city_runs")
