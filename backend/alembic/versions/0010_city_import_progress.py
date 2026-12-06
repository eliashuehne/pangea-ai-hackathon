"""Store the current import phase and dataset outcomes with the worker job."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0010_city_import_progress"
down_revision = "0009_save_city_runs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("project_jobs", sa.Column("import_progress", JSONB))


def downgrade() -> None:
    op.drop_column("project_jobs", "import_progress")
