"""Receipts of open-data sources next to PangeAI calls: source, licence, attribution, checksum."""

import sqlalchemy as sa
from alembic import op

revision = "0005_open_data_receipts"
down_revision = "0004_data_migrations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # pangeai for toolkit calls; the provider (osm-overpass, open-meteo, ...) for open data.
    op.add_column("receipts", sa.Column("source", sa.Text, nullable=False, server_default="pangeai"))
    op.add_column("receipts", sa.Column("license", sa.Text))
    op.add_column("receipts", sa.Column("attribution", sa.Text))
    op.add_column("receipts", sa.Column("sha256", sa.Text))


def downgrade() -> None:
    for name in ("sha256", "attribution", "license", "source"):
        op.drop_column("receipts", name)
