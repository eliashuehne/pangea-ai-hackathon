-- Draft DDL for the revision history (docs/design/revision-history.md).
-- NOT an Alembic migration and not applied anywhere. It adds the new tables next to
-- the current ones (0001 to 0004); the old revision tables stay until the data
-- migration in section 15 of the design has copied them.
-- Hashes are SHA-256 digests stored as bytea (32 bytes); the app computes them.

-- 1. Content-addressed objects ------------------------------------------------

-- Opaque bytes: GeoTIFF grids, city parts, parameter documents, plan inputs.
-- Small bodies live inline; large ones in twin_api.storage under the same SHA-256.
CREATE TABLE blobs (
    project_id  text   NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    hash        bytea  NOT NULL CHECK (length(hash) = 32),
    media_type  text   NOT NULL,
    bytes       bigint NOT NULL,
    body        bytea,                  -- inline when bytes <= 1 MiB
    storage_key text,                   -- hex SHA-256 in twin_api.storage otherwise
    PRIMARY KEY (project_id, hash),
    CHECK ((body IS NULL) <> (storage_key IS NULL))
);

-- One version of one feature. hash = sha256(canonical {id, geometry, properties}).
-- The same version in two commits (or two branches) is stored once.
CREATE TABLE feature_versions (
    project_id text  NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    hash       bytea NOT NULL CHECK (length(hash) = 32),
    feature_id text  NOT NULL,          -- stable id: source id (Overture UUID) or UUIDv7
    geom       geometry(Geometry, 4326) NOT NULL,
    properties jsonb NOT NULL DEFAULT '{}',
    PRIMARY KEY (project_id, hash)
);
CREATE INDEX feature_versions_geom ON feature_versions USING gist (geom);
CREATE INDEX feature_versions_feature ON feature_versions (project_id, feature_id);

-- Trees are git trees: a root tree per commit, one tree per layer, and 256 bucket
-- trees per layer (feature ids sharded by the first byte of sha256(feature_id)).
-- hash = sha256(kind, meta, sorted entries). meta of a layer tree holds title,
-- receipt_ids, geometry_type and feature_count; it is part of the hash.
CREATE TABLE trees (
    project_id  text    NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    hash        bytea   NOT NULL CHECK (length(hash) = 32),
    kind        text    NOT NULL CHECK (kind IN ('root', 'layer', 'bucket')),
    meta        jsonb   NOT NULL DEFAULT '{}',
    entry_count integer NOT NULL,
    PRIMARY KEY (project_id, hash)
);

-- Root entries:   'layers/<key>' -> layer tree, 'grids/<key>' -> blob,
--                 'params/<key>' -> blob (scenario and plan parameters).
-- Layer entries:  '00' .. 'ff'   -> bucket tree (empty buckets are left out).
-- Bucket entries: '<feature_id>' -> feature version.
CREATE TABLE tree_entries (
    project_id text  NOT NULL,
    tree_hash  bytea NOT NULL,
    name       text  NOT NULL,
    child_kind text  NOT NULL CHECK (child_kind IN ('tree', 'blob', 'feature')),
    child_hash bytea NOT NULL CHECK (length(child_hash) = 32),
    PRIMARY KEY (project_id, tree_hash, name),
    FOREIGN KEY (project_id, tree_hash) REFERENCES trees (project_id, hash) ON DELETE CASCADE
);
CREATE INDEX tree_entries_child ON tree_entries (project_id, child_hash);

-- 2. Commits ------------------------------------------------------------------

-- hash = sha256(tree_hash, parent hashes in order, author_kind, author, created_at, message),
-- so a commit names its whole history, as in git.
CREATE TABLE commits (
    project_id   text  NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    hash         bytea NOT NULL CHECK (length(hash) = 32),
    tree_hash    bytea NOT NULL,
    author_kind  text  NOT NULL CHECK (author_kind IN ('human', 'agent', 'pipeline')),
    author       text  NOT NULL,        -- GitHub login, agent session id, or worker name
    job_id       text  REFERENCES project_jobs(id) ON DELETE SET NULL,
    message      text  NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now(),
    change_count integer NOT NULL,
    PRIMARY KEY (project_id, hash),
    FOREIGN KEY (project_id, tree_hash) REFERENCES trees (project_id, hash)
);
CREATE INDEX commits_created ON commits (project_id, created_at);

CREATE TABLE commit_parents (
    project_id  text     NOT NULL,
    commit_hash bytea    NOT NULL,
    ord         smallint NOT NULL,       -- 0 = first parent; >0 only for merges
    parent_hash bytea    NOT NULL,
    PRIMARY KEY (project_id, commit_hash, ord),
    FOREIGN KEY (project_id, commit_hash) REFERENCES commits (project_id, hash) ON DELETE CASCADE,
    FOREIGN KEY (project_id, parent_hash) REFERENCES commits (project_id, hash)
);
CREATE INDEX commit_parents_parent ON commit_parents (project_id, parent_hash);

-- The patch of a commit against its first parent, written with the commit.
-- path: 'layers/<key>/<feature_id>', 'layers/<key>' (meta), 'grids/<key>', 'params/<key>'.
CREATE TABLE commit_changes (
    project_id  text  NOT NULL,
    commit_hash bytea NOT NULL,
    path        text  NOT NULL,
    op          text  NOT NULL CHECK (op IN ('add', 'modify', 'delete')),
    old_hash    bytea,
    new_hash    bytea,
    PRIMARY KEY (project_id, commit_hash, path),
    FOREIGN KEY (project_id, commit_hash) REFERENCES commits (project_id, hash) ON DELETE CASCADE,
    CHECK ((op = 'add'    AND old_hash IS NULL AND new_hash IS NOT NULL)
        OR (op = 'delete' AND old_hash IS NOT NULL AND new_hash IS NULL)
        OR (op = 'modify' AND old_hash IS NOT NULL AND new_hash IS NOT NULL))
);
CREATE INDEX commit_changes_path ON commit_changes (project_id, path);

-- Receipts: PangeAI calls and free-source fetches.
ALTER TABLE receipts
    ADD COLUMN source_kind text NOT NULL DEFAULT 'pangeai'
        CHECK (source_kind IN ('pangeai', 'http')),
    ADD COLUMN url     text,           -- http: the fetched URL
    ADD COLUMN sha256  text,           -- http: checksum of the response body
    ADD COLUMN fetched_at timestamptz;

CREATE TABLE commit_receipts (
    project_id  text  NOT NULL,
    commit_hash bytea NOT NULL,
    call_id     text  NOT NULL,
    PRIMARY KEY (project_id, commit_hash, call_id),
    FOREIGN KEY (project_id, commit_hash) REFERENCES commits (project_id, hash) ON DELETE CASCADE,
    FOREIGN KEY (project_id, call_id) REFERENCES receipts (project_id, call_id)
);

-- 3. Refs ---------------------------------------------------------------------

-- Branches move (compare-and-swap on commit_hash); tags never move.
-- Names: 'baseline', 'proposals/<slug>', tags 'baseline/r<n>', 'submitted'.
CREATE TABLE refs (
    project_id  text  NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name        text  NOT NULL CHECK (name ~ '^[a-z0-9][a-z0-9._/-]*$'),
    kind        text  NOT NULL CHECK (kind IN ('branch', 'tag')),
    commit_hash bytea NOT NULL,
    title       text,
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (project_id, name),
    FOREIGN KEY (project_id, commit_hash) REFERENCES commits (project_id, hash)
);

-- Every ref move, append-only (git reflog). Written by the same statement batch as the move.
CREATE TABLE ref_log (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id  text  NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name        text  NOT NULL,
    old_hash    bytea,
    new_hash    bytea NOT NULL,
    actor_kind  text  NOT NULL CHECK (actor_kind IN ('human', 'agent', 'pipeline')),
    actor       text  NOT NULL,
    reason      text  NOT NULL,       -- commit, create, reset, fast-forward, rebase
    at          timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ref_log_ref ON ref_log (project_id, name, at);

ALTER TABLE projects ADD COLUMN default_ref text NOT NULL DEFAULT 'baseline';

-- 4. Snapshots (a cache, rebuildable from trees) ------------------------------

-- The flat member list of a layer tree, so the API and spatial queries read a layer
-- with one join instead of walking 256 buckets. Keyed by layer tree hash: never stale,
-- shared by every commit with that layer state, dropped by GC when cold.
CREATE TABLE layer_snapshots (
    project_id      text    NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    layer_tree_hash bytea   NOT NULL,
    feature_count   integer NOT NULL,
    built_at        timestamptz NOT NULL DEFAULT now(),
    last_read_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (project_id, layer_tree_hash)
);
CREATE TABLE layer_snapshot_members (
    project_id      text  NOT NULL,
    layer_tree_hash bytea NOT NULL,
    feature_id      text  NOT NULL,
    version_hash    bytea NOT NULL,
    PRIMARY KEY (project_id, layer_tree_hash, feature_id),
    FOREIGN KEY (project_id, layer_tree_hash)
        REFERENCES layer_snapshots (project_id, layer_tree_hash) ON DELETE CASCADE
);
CREATE INDEX layer_snapshot_members_version ON layer_snapshot_members (project_id, version_hash);

-- 5. Derived results: city builds, analysis numbers, evaluations ---------------

-- A derivation is a pure function of (tree_hash, recipe, params). The unique index
-- makes it a cache: the same state evaluated with the same code is computed once.
CREATE TABLE derivations (
    project_id  text  NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    id          uuid  NOT NULL,
    kind        text  NOT NULL CHECK (kind IN ('city_build', 'analysis', 'evaluation')),
    tree_hash   bytea NOT NULL,
    commit_hash bytea,                 -- the commit that asked for it (informational)
    recipe      text  NOT NULL,        -- module and code version, e.g. 'twin_api.plan.verify@<git sha>'
    params      jsonb NOT NULL DEFAULT '{}',  -- e.g. {"scenario": "worst_case_all"}
    params_hash bytea NOT NULL,
    state       text  NOT NULL CHECK (state IN ('queued', 'running', 'succeeded', 'failed')),
    job_id      text  REFERENCES project_jobs(id) ON DELETE SET NULL,
    message     text,
    created_at  timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    PRIMARY KEY (project_id, id),
    FOREIGN KEY (project_id, tree_hash) REFERENCES trees (project_id, hash)
);
CREATE UNIQUE INDEX derivations_cache ON derivations (project_id, kind, tree_hash, recipe, params_hash)
    WHERE state = 'succeeded';

-- Files a derivation produced: city parts ('buildings', 'ortho/x.jpg'), reports.
CREATE TABLE derivation_outputs (
    project_id    text  NOT NULL,
    derivation_id uuid  NOT NULL,
    name          text  NOT NULL,
    blob_hash     bytea NOT NULL,
    PRIMARY KEY (project_id, derivation_id, name),
    FOREIGN KEY (project_id, derivation_id) REFERENCES derivations (project_id, id) ON DELETE CASCADE,
    FOREIGN KEY (project_id, blob_hash) REFERENCES blobs (project_id, hash)
);

-- Numbers a derivation produced. entry is a NumberEntry (twin_api.sources);
-- call_ids lists every receipt the number rests on, inputs included.
CREATE TABLE derived_numbers (
    project_id    text   NOT NULL,
    derivation_id uuid   NOT NULL,
    id            text   NOT NULL,
    entry         jsonb  NOT NULL,
    call_ids      text[] NOT NULL CHECK (cardinality(call_ids) > 0),
    PRIMARY KEY (project_id, derivation_id, id),
    FOREIGN KEY (project_id, derivation_id) REFERENCES derivations (project_id, id) ON DELETE CASCADE
);

-- Geometry sent to PangeAI with save_shapes, keyed by the hash of what was sent,
-- so a proposal state is uploaded once and check_city / read_sites reuse its ref.
CREATE TABLE pangeai_shapes (
    project_id   text  NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    content_hash bytea NOT NULL,      -- sha256 of the canonical FeatureCollection sent
    shapes_ref   text  NOT NULL,
    call_id      text  NOT NULL,      -- the save_shapes receipt
    created_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (project_id, content_hash),
    FOREIGN KEY (project_id, call_id) REFERENCES receipts (project_id, call_id)
);

-- 6. Immutability ---------------------------------------------------------------

-- Objects, commits, patches and the reflog are insert-only. Only garbage collection
-- and project deletion may remove rows; they run with SET LOCAL twin.gc = 'on'.
CREATE FUNCTION twin_insert_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' AND current_setting('twin.gc', true) = 'on' THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION '% is insert-only (% refused)', TG_TABLE_NAME, TG_OP
        USING ERRCODE = 'insufficient_privilege';
END $$;

DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['blobs', 'feature_versions', 'trees', 'tree_entries', 'commits',
                             'commit_parents', 'commit_changes', 'commit_receipts', 'ref_log',
                             'derivation_outputs', 'derived_numbers', 'pangeai_shapes']
    LOOP
        EXECUTE format('CREATE TRIGGER %I BEFORE UPDATE OR DELETE ON %I
                        FOR EACH ROW EXECUTE FUNCTION twin_insert_only()', t || '_insert_only', t);
    END LOOP;
END $$;

-- Tags never move; branches move only forward through the API (checked in the app),
-- and every move is in ref_log.
CREATE FUNCTION twin_refs_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'UPDATE' AND OLD.kind = 'tag' THEN
        RAISE EXCEPTION 'tag % cannot move', OLD.name USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF TG_OP = 'UPDATE' AND NEW.kind <> OLD.kind THEN
        RAISE EXCEPTION 'ref % cannot change kind', OLD.name USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF TG_OP = 'DELETE' AND OLD.kind = 'tag' AND current_setting('twin.gc', true) IS DISTINCT FROM 'on' THEN
        RAISE EXCEPTION 'tag % cannot be deleted', OLD.name USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END $$;
CREATE TRIGGER refs_guard BEFORE UPDATE OR DELETE ON refs
    FOR EACH ROW EXECUTE FUNCTION twin_refs_guard();

-- A derivation's identity is fixed once written; only state, message and finished_at change,
-- and a finished one does not change at all.
CREATE FUNCTION twin_derivation_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF current_setting('twin.gc', true) = 'on' THEN RETURN OLD; END IF;
        RAISE EXCEPTION 'derivations are kept' USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF OLD.state IN ('succeeded', 'failed')
       OR (NEW.kind, NEW.tree_hash, NEW.recipe, NEW.params_hash, NEW.created_at)
          IS DISTINCT FROM (OLD.kind, OLD.tree_hash, OLD.recipe, OLD.params_hash, OLD.created_at) THEN
        RAISE EXCEPTION 'derivation % is fixed', OLD.id USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER derivations_guard BEFORE UPDATE OR DELETE ON derivations
    FOR EACH ROW EXECUTE FUNCTION twin_derivation_guard();
