"""Selected proposal on projects and planner mode/params on save_city_runs."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0012_city_planner"
down_revision = ("0010_city_import_progress", "0008_revision_derivations")
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("projects", sa.Column("selected_proposal", sa.Text))
    op.add_column("save_city_runs", sa.Column("mode", sa.Text, nullable=False, server_default="save_city"))
    op.add_column("save_city_runs", sa.Column("params", JSONB, nullable=False, server_default="{}"))


def downgrade() -> None:
    op.drop_column("save_city_runs", "params")
    op.drop_column("save_city_runs", "mode")
    op.drop_column("projects", "selected_proposal")
