"""Revision assets: the export_grid GeoTIFFs of a revision, kept in content-addressed storage."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

revision = "0003_revision_assets"
down_revision = "0002_project_workflow"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "revision_assets",
        sa.Column("project_id", sa.Text, primary_key=True),
        sa.Column("revision", sa.Integer, primary_key=True),
        sa.Column("key", sa.Text, primary_key=True),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("storage_key", sa.Text, nullable=False),
        sa.Column("media_type", sa.Text, nullable=False),
        sa.Column("bytes", sa.BigInteger, nullable=False),
        sa.Column("sha256", sa.Text, nullable=False),
        sa.Column("receipt_ids", ARRAY(sa.Text), nullable=False, server_default="{}"),
        sa.Column("meta", JSONB, nullable=False, server_default="{}"),
        sa.ForeignKeyConstraint(
            ["project_id", "revision"], ["revisions.project_id", "revisions.revision"], ondelete="CASCADE"
        ),
    )


def downgrade() -> None:
    op.drop_table("revision_assets")
