"""Derivations: cached results computed from a state (docs/design/revision-history.md, section 10)."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, BYTEA, JSONB

revision = "0008_revision_derivations"
down_revision = "0007_revision_history"
branch_labels = None
depends_on = None

NOW = sa.text("now()")
HASH_CHECK = "length({col}) = 32"

INSERT_ONLY = ("derived_numbers", "derivation_outputs")


def upgrade() -> None:
    op.create_table(
        "derivations",
        sa.Column("project_id", sa.Text, sa.ForeignKey("projects.id", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("tree_hash", BYTEA, nullable=False),
        sa.Column("commit_hash", BYTEA),
        sa.Column("recipe", sa.Text, nullable=False),
        sa.Column("params", JSONB, nullable=False, server_default="{}"),
        sa.Column("params_hash", sa.Text, nullable=False),
        sa.Column("state", sa.Text, nullable=False),
        sa.Column("error", sa.Text),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(HASH_CHECK.format(col="tree_hash"), name="derivations_tree_hash"),
        sa.CheckConstraint("state IN ('running', 'succeeded', 'failed')", name="derivations_state"),
        sa.ForeignKeyConstraint(["project_id", "tree_hash"], ["trees.project_id", "trees.hash"]),
        sa.ForeignKeyConstraint(["project_id", "commit_hash"], ["commits.project_id", "commits.hash"]),
    )
    # The cache key: one succeeded run per (kind, tree, recipe, params) per project.
    op.execute(
        "CREATE UNIQUE INDEX derivations_cache ON derivations "
        "(project_id, kind, tree_hash, recipe, params_hash) WHERE state = 'succeeded'"
    )
    op.create_index("derivations_commit", "derivations", ["project_id", "commit_hash"])

    op.create_table(
        "derived_numbers",
        sa.Column("project_id", sa.Text, primary_key=True),
        sa.Column("derivation_id", sa.Text, primary_key=True),
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("entry", JSONB, nullable=False),
        sa.Column("call_ids", ARRAY(sa.Text), nullable=False),
        sa.CheckConstraint("cardinality(call_ids) > 0", name="derived_numbers_call_ids"),
        sa.ForeignKeyConstraint(["project_id", "derivation_id"],
                                ["derivations.project_id", "derivations.id"], ondelete="CASCADE"),
    )

    op.create_table(
        "derivation_outputs",
        sa.Column("project_id", sa.Text, primary_key=True),
        sa.Column("derivation_id", sa.Text, primary_key=True),
        sa.Column("name", sa.Text, primary_key=True),
        sa.Column("blob_hash", BYTEA, nullable=False),
        sa.CheckConstraint(HASH_CHECK.format(col="blob_hash"), name="derivation_outputs_blob_hash"),
        sa.ForeignKeyConstraint(["project_id", "derivation_id"],
                                ["derivations.project_id", "derivations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id", "blob_hash"], ["blobs.project_id", "blobs.hash"],
                                ondelete="CASCADE"),
    )

    for table in INSERT_ONLY:
        op.execute(f"CREATE TRIGGER {table}_insert_only BEFORE UPDATE OR DELETE ON {table} "
                   "FOR EACH ROW EXECUTE FUNCTION twin_insert_only()")


def downgrade() -> None:
    for table in INSERT_ONLY:
        op.execute(f"DROP TRIGGER {table}_insert_only ON {table}")
    for table in ("derivation_outputs", "derived_numbers", "derivations"):
        op.drop_table(table)
