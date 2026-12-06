"""Revision history: content-addressed feature versions, trees, commits, refs (docs/design/revision-history.md)."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, BYTEA, JSONB

revision = "0007_revision_history"
down_revision = "0006_revision_comparisons"
branch_labels = None
depends_on = None

NOW = sa.text("now()")
HASH_CHECK = "length({col}) = 32"


def _geometry() -> sa.types.TypeEngine:
    class Geometry(sa.types.UserDefinedType):
        cache_ok = True

        def get_col_spec(self, **kw):
            return "geometry(Geometry, 4326)"

    return Geometry()


def _project() -> sa.Column:
    return sa.Column("project_id", sa.Text, sa.ForeignKey("projects.id", ondelete="CASCADE"),
                     primary_key=True)


INSERT_ONLY = ("blobs", "feature_versions", "trees", "tree_entries", "commits", "commit_parents",
               "commit_changes", "ref_log")


def upgrade() -> None:
    op.create_table(
        "blobs",
        _project(),
        sa.Column("hash", BYTEA, primary_key=True),
        sa.Column("media_type", sa.Text, nullable=False),
        sa.Column("bytes", sa.BigInteger, nullable=False),
        sa.Column("body", BYTEA),
        sa.Column("storage_key", sa.Text),
        sa.CheckConstraint(HASH_CHECK.format(col="hash"), name="blobs_hash"),
        sa.CheckConstraint("(body IS NULL) <> (storage_key IS NULL)", name="blobs_one_body"),
    )
    op.create_table(
        "feature_versions",
        _project(),
        sa.Column("hash", BYTEA, primary_key=True),
        sa.Column("feature_id", sa.Text, nullable=False),
        sa.Column("geom", _geometry(), nullable=False),
        sa.Column("properties", JSONB, nullable=False, server_default="{}"),
        sa.CheckConstraint(HASH_CHECK.format(col="hash"), name="feature_versions_hash"),
    )
    op.execute("CREATE INDEX feature_versions_geom ON feature_versions USING gist (geom)")
    op.create_index("feature_versions_feature", "feature_versions", ["project_id", "feature_id"])

    op.create_table(
        "trees",
        _project(),
        sa.Column("hash", BYTEA, primary_key=True),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("meta", JSONB, nullable=False, server_default="{}"),
        sa.Column("entry_count", sa.Integer, nullable=False),
        sa.CheckConstraint(HASH_CHECK.format(col="hash"), name="trees_hash"),
        sa.CheckConstraint("kind IN ('root', 'layer', 'bucket', 'asset')", name="trees_kind"),
    )
    op.create_table(
        "tree_entries",
        sa.Column("project_id", sa.Text, primary_key=True),
        sa.Column("tree_hash", BYTEA, primary_key=True),
        sa.Column("name", sa.Text, primary_key=True),
        sa.Column("child_kind", sa.Text, nullable=False),
        sa.Column("child_hash", BYTEA, nullable=False),
        sa.CheckConstraint("child_kind IN ('tree', 'blob', 'feature')", name="tree_entries_kind"),
        sa.CheckConstraint(HASH_CHECK.format(col="child_hash"), name="tree_entries_hash"),
        sa.ForeignKeyConstraint(["project_id", "tree_hash"], ["trees.project_id", "trees.hash"],
                                ondelete="CASCADE"),
    )

    op.create_table(
        "commits",
        _project(),
        sa.Column("hash", BYTEA, primary_key=True),
        sa.Column("tree_hash", BYTEA, nullable=False),
        sa.Column("author_kind", sa.Text, nullable=False),
        sa.Column("author", sa.Text, nullable=False),
        sa.Column("job_id", sa.Text, sa.ForeignKey("project_jobs.id", ondelete="SET NULL")),
        sa.Column("message", sa.Text, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("change_count", sa.Integer, nullable=False),
        sa.Column("receipt_ids", ARRAY(sa.Text), nullable=False, server_default="{}"),
        # The published revision this commit records (import commits only). Numbers, city
        # parts and comparisons of the commit are read from that revision until they move
        # into derivations (design, phase 3).
        sa.Column("revision", sa.Integer),
        sa.CheckConstraint(HASH_CHECK.format(col="hash"), name="commits_hash"),
        sa.CheckConstraint("author_kind IN ('human', 'agent', 'pipeline')", name="commits_author_kind"),
        sa.ForeignKeyConstraint(["project_id", "tree_hash"], ["trees.project_id", "trees.hash"]),
    )
    op.create_index("commits_created", "commits", ["project_id", "created_at"])
    op.create_index("commits_revision", "commits", ["project_id", "revision"])

    op.create_table(
        "commit_parents",
        sa.Column("project_id", sa.Text, primary_key=True),
        sa.Column("commit_hash", BYTEA, primary_key=True),
        sa.Column("ord", sa.SmallInteger, primary_key=True),
        sa.Column("parent_hash", BYTEA, nullable=False),
        sa.ForeignKeyConstraint(["project_id", "commit_hash"], ["commits.project_id", "commits.hash"],
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id", "parent_hash"], ["commits.project_id", "commits.hash"],
                                ondelete="CASCADE"),
    )
    op.create_index("commit_parents_parent", "commit_parents", ["project_id", "parent_hash"])

    op.create_table(
        "commit_changes",
        sa.Column("project_id", sa.Text, primary_key=True),
        sa.Column("commit_hash", BYTEA, primary_key=True),
        sa.Column("path", sa.Text, primary_key=True),
        sa.Column("op", sa.Text, nullable=False),
        sa.Column("old_hash", BYTEA),
        sa.Column("new_hash", BYTEA),
        sa.ForeignKeyConstraint(["project_id", "commit_hash"], ["commits.project_id", "commits.hash"],
                                ondelete="CASCADE"),
        sa.CheckConstraint(
            "(op = 'add' AND old_hash IS NULL AND new_hash IS NOT NULL)"
            " OR (op = 'delete' AND old_hash IS NOT NULL AND new_hash IS NULL)"
            " OR (op = 'modify' AND old_hash IS NOT NULL AND new_hash IS NOT NULL)",
            name="commit_changes_op",
        ),
    )
    op.create_index("commit_changes_path", "commit_changes", ["project_id", "path"])

    op.create_table(
        "refs",
        _project(),
        sa.Column("name", sa.Text, primary_key=True),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("commit_hash", BYTEA, nullable=False),
        sa.Column("title", sa.Text),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.CheckConstraint("name ~ '^[a-z0-9][a-z0-9._/-]*$' AND name !~ '//' AND name !~ '/$'",
                           name="refs_name"),
        sa.CheckConstraint("kind IN ('branch', 'tag')", name="refs_kind"),
        sa.ForeignKeyConstraint(["project_id", "commit_hash"], ["commits.project_id", "commits.hash"]),
    )
    op.create_table(
        "ref_log",
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column("project_id", sa.Text, sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("old_hash", BYTEA),
        sa.Column("new_hash", BYTEA, nullable=False),
        sa.Column("actor_kind", sa.Text, nullable=False),
        sa.Column("actor", sa.Text, nullable=False),
        sa.Column("reason", sa.Text, nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.CheckConstraint("actor_kind IN ('human', 'agent', 'pipeline')", name="ref_log_actor_kind"),
    )
    op.create_index("ref_log_ref", "ref_log", ["project_id", "name", "at"])

    # Insert-only: UPDATE always raises; DELETE only goes through when the row's project is
    # being deleted (the cascade runs after the project row is gone) or when garbage
    # collection set SET LOCAL twin.gc = 'on'.
    op.execute("""
        CREATE FUNCTION twin_insert_only() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' AND (
                current_setting('twin.gc', true) = 'on'
                OR NOT EXISTS (SELECT 1 FROM projects WHERE id = OLD.project_id)
            ) THEN
                RETURN OLD;
            END IF;
            RAISE EXCEPTION '% is insert-only (% refused)', TG_TABLE_NAME, TG_OP
                USING ERRCODE = 'insufficient_privilege';
        END $$
    """)
    for table in INSERT_ONLY:
        op.execute(f"CREATE TRIGGER {table}_insert_only BEFORE UPDATE OR DELETE ON {table} "
                   "FOR EACH ROW EXECUTE FUNCTION twin_insert_only()")

    # Tags never move. Branch moves are compare-and-swap in twin_api.history and logged in ref_log.
    op.execute("""
        CREATE FUNCTION twin_refs_guard() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'UPDATE' THEN
                IF NEW.kind <> OLD.kind OR NEW.name <> OLD.name OR NEW.project_id <> OLD.project_id THEN
                    RAISE EXCEPTION 'ref % cannot be renamed or change kind', OLD.name
                        USING ERRCODE = 'insufficient_privilege';
                END IF;
                IF OLD.kind = 'tag' AND NEW.commit_hash <> OLD.commit_hash THEN
                    RAISE EXCEPTION 'tag % cannot move', OLD.name USING ERRCODE = 'insufficient_privilege';
                END IF;
                RETURN NEW;
            END IF;
            IF OLD.kind = 'tag' AND current_setting('twin.gc', true) IS DISTINCT FROM 'on'
               AND EXISTS (SELECT 1 FROM projects WHERE id = OLD.project_id) THEN
                RAISE EXCEPTION 'tag % cannot be deleted', OLD.name USING ERRCODE = 'insufficient_privilege';
            END IF;
            RETURN OLD;
        END $$
    """)
    op.execute("CREATE TRIGGER refs_guard BEFORE UPDATE OR DELETE ON refs "
               "FOR EACH ROW EXECUTE FUNCTION twin_refs_guard()")


def downgrade() -> None:
    op.execute("DROP TRIGGER refs_guard ON refs")
    op.execute("DROP FUNCTION twin_refs_guard()")
    for table in INSERT_ONLY:
        op.execute(f"DROP TRIGGER {table}_insert_only ON {table}")
    op.execute("DROP FUNCTION twin_insert_only()")
    for table in ("ref_log", "refs", "commit_changes", "commit_parents", "commits", "tree_entries",
                  "trees", "feature_versions", "blobs"):
        op.drop_table(table)
