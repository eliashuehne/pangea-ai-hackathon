"""Source-agreement comparisons stored with their revision, like revision_numbers."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0006_revision_comparisons"
down_revision = "0005_open_data_receipts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "revision_comparisons",
        sa.Column("project_id", sa.Text, primary_key=True),
        sa.Column("revision", sa.Integer, primary_key=True),
        sa.Column("key", sa.Text, primary_key=True),
        sa.Column("entry", JSONB, nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id", "revision"], ["revisions.project_id", "revisions.revision"],
            ondelete="CASCADE",
        ),
    )


def downgrade() -> None:
    op.drop_table("revision_comparisons")
