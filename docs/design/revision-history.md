# Revision history of project data

Status: approved by Elias on 2026-12-06 (decisions in section 17). Phase 1 is built: schema
migration `0007_revision_history`, package `backend/twin_api/history/`, data migration
`d0005_record_revisions_in_history` and the history API (section 14). Section 18 lists where
phase 1 differs from the full design.
Draft DDL of the full design: [revision-history.sql](revision-history.sql) (not applied; the
migration is the source of truth for what exists).

## 1. Summary

Every change to a project's city data becomes a commit, as in git. A commit points at a
full state of the project (a tree) and at its parent commit, and it stores the patch
against that parent as feature-level rows (add, modify, delete). States share every
unchanged object with their parents because objects are stored under the SHA-256 of their
content. Branches name the states people work on: `baseline` holds what the worker
imported for the city ("Today"), and `proposals/<slug>` holds one utopia design on top of
it. Results that are computed from a state (the 3D twin's city parts, register numbers,
worst-case evaluations) are stored as derivations keyed by the tree hash and the code
version that computed them, each number with the call ids it rests on.

Recommendation: build this inside the existing PostGIS database as plain tables, modelled
on Kart (git for geodata) but without a git repository on disk. Section 16 compares it with
event sourcing, temporal tables, Dolt and Kart itself.

A spike on a local PostGIS with Valencia revision 1 (78,975 features) gave these numbers:

| | today (`features`) | proposed |
|---|---|---|
| Storage of the first full state | 37 MB | 79 MB (49 MB feature versions, 30 MB tree entries) |
| Storage of a commit that edits one building | 37 MB (a new revision copies everything) | about 440 rows, under 100 kB |
| Read all 43,969 buildings as GeoJSON | 187 ms | 330 ms walking the tree, about the same as today with a snapshot (section 8) |

## 2. Data model at a glance

```mermaid
erDiagram
    projects ||--o{ refs : has
    projects ||--o{ commits : has
    refs }o--|| commits : "points at"
    ref_log }o--|| refs : "records moves of"
    commits ||--o{ commit_parents : "has parent"
    commit_parents }o--|| commits : parent
    commits }o--|| trees : "root tree"
    commits ||--o{ commit_changes : "patch vs first parent"
    commits ||--o{ commit_receipts : cites
    commit_receipts }o--|| receipts : call
    trees ||--o{ tree_entries : contains
    tree_entries }o--o| trees : "child tree (layer, bucket)"
    tree_entries }o--o| feature_versions : "child feature"
    tree_entries }o--o| blobs : "child blob (grid, params)"
    trees ||--o| layer_snapshots : "cached as (layer trees)"
    layer_snapshots ||--o{ layer_snapshot_members : lists
    layer_snapshot_members }o--|| feature_versions : version
    derivations }o--|| trees : "computed from"
    derivations ||--o{ derivation_outputs : produces
    derivation_outputs }o--|| blobs : file
    derivations ||--o{ derived_numbers : produces
    derived_numbers }o--o{ receipts : "call_ids"
    pangeai_shapes }o--|| receipts : "save_shapes call"

    commits {
        bytea hash PK
        bytea tree_hash FK
        text author_kind "human | agent | pipeline"
        text author
        text message
        timestamptz created_at
    }
    refs {
        text name PK "baseline, proposals/x, baseline/r1"
        text kind "branch | tag"
        bytea commit_hash FK
    }
    trees {
        bytea hash PK
        text kind "root | layer | bucket"
        jsonb meta
    }
    tree_entries {
        bytea tree_hash PK
        text name PK "layers/osm.buildings, 3f, feature id"
        text child_kind "tree | blob | feature"
        bytea child_hash
    }
    feature_versions {
        bytea hash PK
        text feature_id
        geometry geom
        jsonb properties
    }
    commit_changes {
        bytea commit_hash PK
        text path PK "layers/osm.buildings/<feature_id>"
        text op "add | modify | delete"
        bytea old_hash
        bytea new_hash
    }
    derivations {
        uuid id PK
        text kind "city_build | analysis | evaluation"
        bytea tree_hash FK
        text recipe "module@git sha"
        jsonb params "scenario"
    }
```

All keys also start with `project_id`, left out above for readability.

## 3. Goals and non-goals

Goals:

- Every edit to project data is recorded: imports, re-imports, edits by people in the web
  app, edits by agents, and recomputed states. Nothing is overwritten or deleted.
- Any state can be read again exactly, by branch name, tag or commit hash, through the same
  API the viewer uses today.
- Two states can be compared at feature level (which buildings a proposal removes, which
  shelters it adds) and at number level (residents exposed before and after).
- Every evaluation is pinned to one state and lists its receipts, so a judge can rerun the
  PangeAI calls behind a number for exactly that proposal.
- The history is tamper-evident: a commit hash covers its tree and its parents.

Non-goals for now:

- Concurrent editing of one branch by several people with automatic merges. Branches are
  linear; a second writer gets a conflict and retries (section 11).
- Cell-level patches of rasters. A grid edit stores a new GeoTIFF blob (section 5.3).
- Versioning of the call log itself. `data/calllog.jsonl` and the `receipts` table are
  already append-only.

## 4. What exists today

Migrations 0001 to 0003 (PRs #77, #83) and 0004 from PR #96 (data migrations, open) define:

- `revisions (project_id, revision)`: one row per worker import. `projects.current_revision`
  points at the published one.
- `revision_layers`, `features (project_id, revision, layer, seq)`, `revision_numbers`,
  `revision_city_parts` (bytea), `revision_assets` (GeoTIFFs in content-addressed
  storage, `twin_api.storage`).
- `receipts (project_id, call_id)` for every PangeAI call a job made.

A revision is a full copy: a second import of Valencia writes all 78,975 features and 32 MB
of city parts again. There is no parent link, no author, no message and no way to express a
proposal as a change to the baseline. Proposal data lives in files under `plan/`,
`systems/` and `features/`, outside the database. Features carry no stable id column, but the
PangeAI exports do: every building and road has a UUID in `properties.id` (checked on
revision 1: 43,969 of 43,969 buildings, 34,221 of 34,221 roads); waterways, railways,
power lines, substations and protected areas have none.

## 5. Objects

All objects belong to one project (`project_id` is part of every key) so that deleting a
project and garbage collection stay local. Hashes are SHA-256, stored as 32-byte `bytea`.

### 5.1 Feature versions

`feature_versions (project_id, hash, feature_id, geom, properties)`: one version of one
feature. The hash covers the canonical form of `{id, geometry, properties}`:

- Geometry: GeoJSON coordinates rounded to 7 decimals (about 1 cm), rings oriented
  counter-clockwise outside and clockwise inside, as `ST_AsGeoJSON(geom, 7)` returns them
  after `ST_ForcePolygonCCW`.
- Properties: JSON with sorted keys and no whitespace (RFC 8785).
- The hash is computed in Python (`twin_api.history.hashing`) and the geometry is written
  from the same rounded coordinates, so reading a feature back gives the same hash.

The layer is not part of the hash; it is the path in the tree. An unchanged feature in a
re-import or in a proposal is the same row.

Stable feature ids:

1. The source id when the source has one (`properties.id` in PangeAI exports).
2. Otherwise `sha256(layer, canonical geometry)` at first import. A re-import that moves
   such a feature records a delete and an add instead of a modify. This is acceptable for
   the small layers that have no ids (waterways, railways, power lines).
3. Features created in the web app or by an agent get a UUIDv7.

### 5.2 Trees

A tree is a sorted list of named entries plus a small `meta` document, stored as
`trees (hash, kind, meta, entry_count)` and `tree_entries (tree_hash, name, child_kind,
child_hash)`. There are three kinds:

- Root tree, one per state: `layers/<key>` points to a layer tree, `grids/<key>` to a
  GeoTIFF blob, `params/<key>` to a JSON blob (worst-case scenario definitions, plan
  parameters).
- Layer tree: `meta` holds title, receipt ids, geometry type and feature count. Its entries
  are up to 256 buckets named `00` to `ff`.
- Bucket tree: one entry per feature, named by feature id, pointing to a feature version.
  A feature goes into the bucket named by the first byte of `sha256(feature_id)`, which
  spreads sequential ids evenly. Valencia's buildings layer has 256 buckets of about 172
  features each.

The buckets are what makes a small edit cheap. Changing one building writes one new bucket
(172 entries), one new layer tree (256 entries) and one new root (about 12 entries). A flat
list per layer would copy 43,969 entries for the same edit. If a layer grows past about
200,000 features, the layer tree gets a second level of buckets (`fanout` in its meta); the
reader follows the tree as written, so old states stay readable.

### 5.3 Blobs

`blobs (hash, media_type, bytes, body | storage_key)`: bodies up to 1 MiB inline in the
row, larger ones in `twin_api.storage` under the same SHA-256 (the GeoTIFFs already are).
Grids, parameter documents and the 3D twin's city parts are blobs. A proposal that edits a
grid (for example terrain for a levee) commits a new GeoTIFF. Tiling grids into 256 by 256
cell blobs is the follow-up if grid edits become frequent.

## 6. Commits and patches

`commits (hash, tree_hash, author_kind, author, job_id, message, created_at, change_count)`
with `commit_parents (commit_hash, ord, parent_hash)`.

- `author_kind` is `human` (author = GitHub login), `agent` (author = agent session id) or
  `pipeline` (author = worker name, `job_id` set).
- The commit hash covers tree hash, parent hashes in order, author, time and message.
- `commit_changes (commit_hash, path, op, old_hash, new_hash)` is the patch against the
  first parent, written in the same transaction. Paths are `layers/<key>/<feature_id>`,
  `layers/<key>` (meta changed), `grids/<key>` and `params/<key>`. It can be recomputed
  from the two trees; it is stored because the history view and "history of this building"
  (`commit_changes_path` index) read it constantly.
- `commit_receipts (commit_hash, call_id)` links a commit to the PangeAI calls or source
  fetches that produced its data. The worker's import commit lists every call of the job.

Write path (`twin_api.history.commit`), one transaction:

1. The caller sends a patch against a base commit: a list of `add`, `modify` or `delete`
   per feature id, with the old version hash for modify and delete.
2. Insert new feature versions and blobs (`ON CONFLICT DO NOTHING`, they are content
   addressed).
3. For each touched bucket, copy its entries with the changes applied, hash it and insert
   it if new. Then the same for each touched layer tree and the root.
4. Insert the commit, its parent, its change rows and receipts.
5. Move the branch with compare-and-swap (section 7).

An import is the same path with a computed patch: the worker builds the new layer contents,
diffs them against the current `baseline` head by feature id, and commits the difference.
A re-import that finds nothing new writes a commit with the same tree and zero changes, so
the history shows that the import ran (decision 3).

## 7. Refs

`refs (project_id, name, kind, commit_hash)` with a check on the name pattern.

- Branches: `baseline` (one per project, written by the import pipeline and by people who
  correct source data, decision 4), `proposals/<slug>` (utopia designs, written by people
  and agents).
- Tags: `baseline/r<n>` for each import, `submitted` for the state handed in to the jury.
  A trigger refuses to move or delete a tag.
- `projects.default_ref` (default `baseline`) replaces `projects.current_revision` as what the
  viewer opens.

A branch moves only with
`UPDATE refs SET commit_hash = :new WHERE project_id = :p AND name = :n AND commit_hash = :expected`.
Zero updated rows means someone else committed first; the API answers 409 with the current
head and the client rebases its patch (section 11). Every move appends a row to `ref_log`
(old, new, actor, reason), so even a reset of a branch is recorded.

## 8. Full states and snapshots

Every commit points at a complete tree, so every state is a full state; nothing has to be
replayed from patches to read it. That replaces the "recompute the total state every so
often" step of a delta-chain design.

What is materialized is a flat member list per layer tree:
`layer_snapshots (layer_tree_hash)` and `layer_snapshot_members (layer_tree_hash,
feature_id, version_hash)`. It turns the three-level walk into one join with
`feature_versions` and lets PostGIS use the GiST index for bbox queries on a state. It is a
cache:

- Keyed by layer tree hash, so it is never stale and is shared by every commit that has that
  layer unchanged (a proposal that only adds shelters reuses the baseline's buildings
  snapshot).
- Built after an import commit for every layer, and after any commit on a branch for the
  layers it changed, in the worker, not in the request.
- Readers fall back to the tree walk while a snapshot is missing (330 ms instead of about
  190 ms for all buildings in the spike).
- GC drops snapshots not read for 7 days that no branch head uses.

## 9. Compare

`GET /api/v1/projects/{id}/compare/{a}...{b}` compares two states:

1. Compare root entries; equal hashes mean equal subtrees, which are skipped.
2. For each differing layer, compare its 256 bucket hashes; descend only into differing
   buckets and compare entries by feature id.
3. The result is per layer: added, modified and deleted feature ids with both version
   hashes, plus counts; `?geometry=1` adds both geometries as GeoJSON for the twin to draw.

A proposal one commit ahead of baseline with 300 new houses touches about 250 buckets, so a
compare reads a few thousand rows instead of 79,000. For commits on one line, the same
answer comes from summing `commit_changes`. The number side of a compare puts the
evaluations of both tree hashes next to each other (section 10).

The "nobody moved out" lock becomes a query: a compare of `baseline...proposals/x` that
deletes or empties a residential building fails the check.

## 10. Derived results and evaluations

City parts, register numbers and worst-case evaluations are computed from a state; they are
not edits. They are stored as derivations:

`derivations (id, kind, tree_hash, commit_hash, recipe, params, params_hash, state, job_id)`

- `kind`: `city_build` (twin_api.city.build output), `analysis` (register numbers),
  `evaluation` (worst-case scores of a proposal).
- `recipe`: module and code version, for example `twin_api.plan.verify@8caa6f0`.
- A unique index on `(kind, tree_hash, recipe, params_hash)` for succeeded rows makes it a
  cache: two commits with the same tree, or the same proposal evaluated twice with the same
  code, compute once. `commit_hash` only records which commit asked first.
- Outputs: `derivation_outputs (name, blob_hash)` for files such as the city parts, and
  `derived_numbers (id, entry, call_ids)` for numbers. `call_ids` must not be empty: it lists
  every receipt the number rests on, including the inputs' receipts.

Evaluation of a proposal, end to end:

1. Export the proposal's changed geometry (new districts, flood parks, shelters, and any
   baseline buildings it alters) as one canonical FeatureCollection and hash it.
2. Look the hash up in `pangeai_shapes`. If it is missing, call `save_shapes`, store the
   returned `shapes_ref` with the call id.
3. Call `check_city` and `read_sites` on that `shapes_ref` with the worst-case hazards. The
   worker writes each call through `scripts/calllog.py`, so they get real call ids in
   `data/calllog.jsonl` and in `receipts`.
4. Compute residents exposed, protected and displaced, and the score parts the jury uses
   (hazard-proof, smart, sustainable), as `derived_numbers` of an `evaluation` derivation of
   the proposal's tree hash, each listing the `save_shapes`, `check_city` and `read_sites`
   call ids plus the baseline receipts it compares against.
5. Numbers from free sources (decision of 2026-12-06) carry receipts with `source_kind =
   'http'`, the URL, fetch time and SHA-256 of the response, in the same `receipts` table.

`twin_api.plan.check` already walks a `save_shapes` chain for the current plan files; it
becomes the check that every `derived_numbers` row resolves to receipts.

## 11. Merges and conflicts

Phase 1 is linear history only:

- Writes to a branch are fast-forward. A stale base commit gives 409.
- When `baseline` gets a new import, proposals stay on the baseline commit they started from
  until someone rebases them. Rebase replays a proposal's commits onto the new baseline head
  as new commits with a three-way comparison per feature id (base, baseline head, proposal).
  A feature changed on both sides is a conflict; the rebase stops and lists the feature ids.
  The bucket hashes make this cheap: only buckets that differ on both sides are compared.
- `commit_parents.ord` already allows merge commits, so true merges (two proposals combined)
  can come later without a schema change.

## 12. Immutability

- Insert-only trigger on `blobs`, `feature_versions`, `trees`, `tree_entries`, `commits`,
  `commit_parents`, `commit_changes`, `commit_receipts`, `ref_log`, `derivation_outputs`,
  `derived_numbers` and `pangeai_shapes`. UPDATE raises; DELETE raises unless the
  transaction set `SET LOCAL twin.gc = 'on'`, which only garbage collection and project
  deletion do.
- Tags cannot move or be deleted. Branch moves are compare-and-swap and logged.
- A finished derivation cannot change; a running one may only change state and message.
- Content addressing makes corruption visible: `twin_api.history.fsck` rehashes objects
  and commits and reports mismatches, like `git fsck`.
- Later: a database role for the API without UPDATE or DELETE on these tables, and a
  separate role for GC.

Garbage collection (`twin_api.history.gc`, manual for now) marks everything reachable from
refs, the reflog of the last 30 days and succeeded derivations, then deletes the rest.

## 13. Storage and indexes

Measured on Valencia revision 1 in the spike (PostGIS 3, PostgreSQL 16):

| relation | size |
|---|---|
| `feature_versions` table | 33 MB |
| its primary key, GiST and feature-id indexes | 16 MB |
| `tree_entries` table (79,915 rows) | 11 MB |
| its primary key and child index | 19 MB |

The first state costs about twice today's `features` table. Each further state costs only
what changed: about 440 tree entries for a one-building edit, and the new feature versions.
Ten imports of an unchanged city cost about 10 root trees, against ten full copies today.
City parts move from `revision_city_parts` into blobs and are shared the same way when the
city build output does not change.

Indexes in the draft DDL: primary keys on `(project_id, hash)` for objects and
`(project_id, tree_hash, name)` for entries; GiST on `feature_versions.geom`;
`(project_id, feature_id)` for the history of a feature; `(project_id, path)` on
`commit_changes`; `(project_id, parent_hash)` for walking children; `(project_id,
child_hash)` on entries for GC, which can be dropped if GC uses an anti-join instead
(saves 7 MB).

## 14. API, DataSource and the twin

Elias asked on 2026-12-06 for the history to be an API of its own, not only a `?ref=`
parameter on the existing reads. The endpoints live in `twin_api.history.api`, under
`/api/v1/projects/{id}/`, with Pydantic models in the same module and examples in
`contracts/examples/history-*.json`. Hashes are lowercase hex; wherever a commit is named,
a ref name or any unique hash prefix of at least 8 characters works. They need the
`postgis` data source (409 with the fixture source), like the project workflow endpoints.

| Method and path | What it does | Example |
|---|---|---|
| `GET /refs` | Branches and tags | `history-refs.json` |
| `POST /refs` | Start a branch (a proposal) or set a tag at a ref or commit; `baseline` and `baseline/...` are refused (422), an existing name is 409 | `history-ref-create.json` |
| `GET /refs/{name}` | One ref | |
| `GET /commits?ref=&limit=` | First-parent log, newest first | `history-log.json` |
| `GET /commits/{commit}` | One commit: tree, parents, author, `manual`, receipts, revision, refs pointing at it | `history-commit.json` |
| `GET /commits/{commit}/changes?layer=&geometry=&limit=&offset=` | The patch against the first parent; `geometry=true` adds both feature versions | `history-changes.json` |
| `POST /commits` | Commit feature changes (add, modify, delete) on a branch against its head | `history-commit-create.json`, `history-commit-created.json` |
| `GET /compare?base=&head=&layer=&geometry=&limit=` | Per-layer counts and feature changes between any two states | `history-compare.json` |
| `GET /state?ref=` | Layers (title, feature count, receipts) and grid files of a state | `history-state.json` |
| `GET /state/layers/{key}?ref=` | One layer of a state as GeoJSON; each feature's `id` is its stable id | |
| `GET /state/layers/{key}/features/{id}/history?ref=` | Every commit reachable from the ref that touched one feature | `history-feature-history.json` |

Writing rules of `POST /commits`:

- `base` must be the branch head. A stale base answers 409 with `head`, the current head,
  so the client re-applies its changes there (linear history, decision 2).
- A modify or delete names `base_version`, the version hash it replaces. Another version
  at the base answers 409.
- An add without `feature_id` gets a UUID; the response lists the new ids in order. An add
  to a layer that does not exist creates it (`layer_title` names it).
- Authors are `human` (GitHub login) or `agent` (session id); `pipeline` is reserved for the
  worker. Every commit by a person or agent has `manual: true`, which marks a correction on
  `baseline` as a manual edit without a source receipt (decision 4). Tags cannot be
  committed to.

Phase 2 and later:

- `POST /evaluations` (queue a worst-case evaluation of a ref), `GET /evaluations?ref=`,
  `GET /evaluations/{id}`, once derivations exist (phase 3).
- `POST /refs/{name}/rebase` onto a new baseline head (phase 4).
- The existing reads (`/layers`, `/layers/{key}`, `/numbers`, `/city/{part}`, `/assets`)
  take `?ref=` and default to `projects.default_ref`. The DataSource protocol gets a
  `resolve(project_id, ref)` step; `FixtureSource` exposes one state named `baseline`.
  Until then these reads keep serving `projects.current_revision`, which is the revision
  the `baseline` head records.
- The twin route takes `?ref=proposals/x`, with a branch switcher and a compare toggle
  that draws added, changed and removed features from `/compare?geometry=true`. When a
  ref's state has no city build yet, the twin shows the last built ancestor.

## 15. Migration from revisions

A data migration (convention of PR #96, `twin_api/data_migrations/`) runs after the schema
migration:

1. For each project, for each revision in order: build feature versions and trees from
   `features` and `revision_layers`, blobs from `revision_assets` and
   `revision_city_parts`, and write a commit by `pipeline` with the revision's `job_id`,
   parent = previous revision's commit, message `Import revision <n>`, receipts from
   `revisions.receipt_ids`.
2. Register the city parts as a `city_build` derivation and `revision_numbers` as an
   `analysis` derivation of that tree (recipe `legacy-revision-<n>`). Entries without a
   call id are kept and flagged, not invented.
3. Tag each commit `baseline/r<n>`, point `baseline` at the commit of
   `current_revision`.
4. Import the current plan files (`plan/`, `systems/`, `features/`) as one commit on
   `proposals/utopia` by `pipeline`, with the receipts the register already lists for
   them, so the existing proposal becomes the first branch.
5. Switch `PostGISSource` and `publish_revision` to the new tables. Keep the old tables for
   one deploy, then drop them in a later schema migration.

The spike behind section 13 ran steps 1 and 3 for Valencia revision 1 in plain SQL.

## 16. Alternatives considered

- Event sourcing (store only the edit events, rebuild state by replaying them). Gives the
  audit log, but every read either replays or needs a projection per branch and per point in
  time, and comparing two branches means replaying both. The commit and patch rows here
  are the event log; the trees are the projections, built once and shared.
- Temporal tables (`valid_from`, `valid_to` per feature row, as in `temporal_tables` or
  SQL:2011). Good for one linear timeline and "as of" queries, and cheap. Branches do not
  fit: a proposal would need its own copy of every row or a branch column in every key, and
  there is no hash to pin an evaluation to.
- Dolt (a MySQL-compatible database with git semantics). It has branches, diffs and merges
  built in, but it is MySQL, without PostGIS, so every spatial query and the existing
  migrations would move. Doltgres, the Postgres flavour, has been adding support for
  native Postgres extensions since 2025; whether PostGIS runs on it in production I could
  not confirm, and it would still replace the database engine under the worker and the API.
- Kart (git for geodata, with a PostGIS working copy). Closest in spirit and the model for
  this design. It keeps history in a git repository on disk and checks one state out into
  PostGIS at a time, so the API could not serve two branches side by side, and the worker
  and the API would share a repository on a volume next to the database. Bringing the
  same object model into PostGIS keeps one data source behind the API, as AGENTS.md
  requires.
- Delta chains (patches plus a full snapshot every N commits). Simpler to write than
  trees, but reading a state replays up to N patches, and two branches share nothing above
  their last common snapshot. With buckets, every commit is a full state at the cost of a
  few hundred rows.

## 17. Plan and open questions

Phases, each one PR:

1. Built: schema 0007, hashing, commit write path, every published revision recorded as a
   baseline commit, data migration of existing revisions, and the history API of section
   14 (refs, log, commits, patch commits, changes, compare, state, feature history). The
   viewer works unchanged.
2. `?ref=` on the existing reads and `projects.default_ref`, `proposals/utopia` from the
   plan files, layer snapshots, branch switcher and compare view in the twin.
3. Evaluations: `save_shapes` and `check_city` on proposal geometry, `derived_numbers` with
   receipts, register and jury check read from derivations.
4. Rebase onto a new baseline, GC, fsck, database roles.

Decisions of Elias, 2026-12-06:

1. The git-style tree model inside PostGIS (section 16) is approved over the alternatives.
2. Phase 1 keeps linear history with rebase (section 11); merge commits come later.
3. A re-import that changes nothing writes an empty commit (same tree, zero changes), so
   the history shows that the import ran.
4. `baseline` is written by the import pipeline and by people who correct source data. A
   manual commit on `baseline` names its author and is flagged as a manual edit without a
   source receipt; a number that rests on it lists that commit and is not shown as purely
   source-based.

## 18. Phase 1 as built

Where the code differs from sections 4 to 13, and why:

- `commits.revision` links an import commit to the published revision it records.
  Numbers, city parts and source comparisons stay in the revision tables until they move
  into derivations (phase 3); reads of those for a commit go through this link. Commits by
  people and agents have no revision.
- `record_revision` (in `twin_api.history.commits`) builds the commit from the revision's
  rows, so the import pipeline (`store.publish_revision`, same transaction) and the
  backfill (`d0005`) share one code path. A revision that a data migration changed after
  it was recorded (d0004 adds the Valencia fixture layers to revision 1) gets a second
  commit "Record revision 1 again"; its tag stays on the first one, so the history shows
  the change in place.
- Grid files are `asset` trees (meta: title, kind, media type, receipts) with one entry
  `data` pointing at the blob, so the same GeoTIFF under another title is still one blob.
- The insert-only trigger lets a DELETE through when the row's project is already gone,
  so deleting a project still cascades. Everything else needs `SET LOCAL twin.gc = 'on'`.
- Not built yet: `layer_snapshots` (reads walk the tree), `derivations`,
  `derivation_outputs`, `derived_numbers`, `pangeai_shapes`, `projects.default_ref`,
  `commit_receipts` (receipt ids are an array on the commit), GC and fsck.
- Valencia on a local PostGIS 16 with all data migrations: 2 commits (89,075 changes for
  the import, 14,832 for the fixture layers d0004 added), 102,433 feature versions, 2,795
  bucket trees; `init_db` from an empty database took 37 seconds.
