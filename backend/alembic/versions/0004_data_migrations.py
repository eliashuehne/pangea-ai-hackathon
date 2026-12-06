"""Data migrations: record which versioned data migrations have run."""

import sqlalchemy as sa
from alembic import op

revision = "0004_data_migrations"
down_revision = "0003_revision_assets"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "data_migrations",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("description", sa.Text, nullable=False),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )


def downgrade() -> None:
    op.drop_table("data_migrations")
