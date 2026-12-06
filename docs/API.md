# API & Data-Source Reference

[Back to README](../README.md) · [Documentation Hub](README.md) · [Architecture](../ARCHITECTURE.md)

The web app communicates exclusively with the FastAPI service under `/api/v1` (and `/healthz`, `/readyz` for probes). Behind FastAPI, [`backend/twin_api/sources.py`](../backend/twin_api/sources.py) enforces one `DataSource` interface selected by `TWIN_DATA_SOURCE`:

- `postgis` (default in [`compose.yaml`](../compose.yaml)): reads versioned projects, revisions, layers, city parts, assets, receipts, and history commits from PostgreSQL/PostGIS (`twin_api.storage` for blobs).
- `fixture`: reads checked-in files listed in [`data/fixtures.json`](../data/fixtures.json) with zero database dependency. Write endpoints for project creation, imports, and PostGIS history return `409` or require `postgis`.

Interactive OpenAPI docs are available when the API is running at `/docs` (Swagger UI) and `/redoc`. Every payload has a typed Pydantic model in `backend/twin_api/` and a matching JSON example in [`contracts/examples/`](../contracts/AGENTS.md).

## Health & readiness

| Method & Path | Purpose |
|---|---|
| `GET /healthz` | Liveness check (`{"status": "ok"}`) |
| `GET /readyz` | Readiness check against the configured `DataSource` (`503` if unavailable) |

## Places & projects

Implemented in [`backend/twin_api/places.py`](../backend/twin_api/places.py) and [`backend/twin_api/projects_api.py`](../backend/twin_api/projects_api.py).

| Method & Path | Purpose | Contract Example |
|---|---|---|
| `GET /api/v1/places/suggest` | Autocomplete city/place names before creating a project | `place-suggestions.json` |
| `GET /api/v1/projects` | List all projects | `project.json` |
| `POST /api/v1/projects` | Create a project and enqueue `locate` job (`201`) | `project-create.json` |
| `GET /api/v1/projects/{project_id}` | Fetch project metadata and status | `project-detail.json` |
| `PATCH /api/v1/projects/{project_id}` | Update project fields | `project-update.json` |
| `DELETE /api/v1/projects/{project_id}` | Delete a project (`204`, team listener / `require_admin` only) | none |
| `POST /api/v1/projects/{project_id}/locate` | Re-run `find_place` and `check_city` job (`202`) | `project-job.json` |
| `POST /api/v1/projects/{project_id}/imports` | Start an ingestion and city-build job (`202`) | `project-job.json` |
| `GET /api/v1/projects/{project_id}/jobs` | List jobs for a project | `project-jobs.json` |
| `GET /api/v1/projects/{project_id}/jobs/{job_id}` | Poll a single job's progress and step message | `job.json` |
| `GET /api/v1/projects/{project_id}/revisions` | List published import revisions | `project-revisions.json` |
| `GET /api/v1/projects/{project_id}/inventory` | Inspect per-project layers, grids, parts, and sources | `project-inventory.json` |
| `GET /api/v1/projects/{project_id}/receipts` | List PangeAI and open-data receipts for the project | `receipt-list.json` |

## Layers, numbers, 3D city & assets

Implemented in [`backend/twin_api/main.py`](../backend/twin_api/main.py) and [`backend/twin_api/assets_api.py`](../backend/twin_api/assets_api.py).

| Method & Path | Purpose | Contract Example |
|---|---|---|
| `GET /api/v1/projects/{project_id}/layers` | List available vector/grid layers with metadata | `layer-list.json` |
| `GET /api/v1/projects/{project_id}/layers/{key}` | Fetch a GeoJSON layer (e.g., `systems.sites`, `features.utopia`, `plan.districts`) | `systems-sites.json` |
| `GET /api/v1/projects/{project_id}/numbers` | Fetch project register numbers (`?verified_only=true` supported) | `number-list.json` |
| `GET /api/v1/projects/{project_id}/city/{part}` | Fetch 3D twin part (`meta`, `buildings`, `roads`, `trees`, `grids`, `ortho`) | `city-meta.json`, `city-buildings.json`, `city-roads.json`, `city-trees.json`, `city-grids.json`, `city-ortho.json` |
| `GET /api/v1/projects/{project_id}/city/ortho/{name}` | Fetch PNOA or Sentinel-2 orthophoto image bytes | none |
| `GET /api/v1/projects/{project_id}/city/tiles/{name}/{path}` | Serve 3D Tiles tilesets (e.g., `tiles/lidar/tileset.json`) | none |
| `GET /api/v1/projects/{project_id}/assets` | List stored binary/raster assets | `asset-list.json` |
| `GET /api/v1/projects/{project_id}/assets/{key}` | Download a stored asset (e.g., GeoTIFF) | none |

## Git-style revision history

Implemented in [`backend/twin_api/history/api.py`](../backend/twin_api/history/api.py) (requires `postgis`). See [Revision History Design](design/revision-history.md).

| Method & Path | Purpose | Contract Example |
|---|---|---|
| `GET /api/v1/projects/{project_id}/refs` | List branches (`baseline`, `proposals/<slug>`) and tags | `history-refs.json` |
| `POST /api/v1/projects/{project_id}/refs` | Create a proposal branch or immutable tag (`201`) | `history-ref-create.json` |
| `GET /api/v1/projects/{project_id}/refs/{name}` | Inspect one ref | none |
| `GET /api/v1/projects/{project_id}/commits` | First-parent commit log (`?ref=&limit=`) | `history-log.json` |
| `POST /api/v1/projects/{project_id}/commits` | Commit feature add/modify/delete patch on a branch (`201`) | `history-commit-create.json`, `history-commit-created.json` |
| `GET /api/v1/projects/{project_id}/commits/{commit}` | Inspect one commit (tree hash, parents, author, receipts) | `history-commit.json` |
| `GET /api/v1/projects/{project_id}/commits/{commit}/changes` | Diff a commit against its first parent (`?geometry=true` optional) | `history-changes.json` |
| `GET /api/v1/projects/{project_id}/compare` | Compare any two refs/commits (`?base=&head=&geometry=true`) | `history-compare.json` |
| `GET /api/v1/projects/{project_id}/state` | List layers and grid blobs at `?ref=` | `history-state.json` |
| `GET /api/v1/projects/{project_id}/state/layers/{key}` | Read one GeoJSON layer at `?ref=` | none |
| `GET /api/v1/projects/{project_id}/state/layers/{key}/features/{feature_id}/history` | Commit history for a single feature | `history-feature-history.json` |

## City impact model & optimizer

Implemented in [`backend/twin_api/impact/api.py`](../backend/twin_api/impact/api.py). See [City Impact Model](impact-model.md).

| Method & Path | Purpose | Contract Example |
|---|---|---|
| `GET /api/v1/projects/{project_id}/impact/model` | Return object types, parameter groups, weights, locks, and assumptions | `impact-model.json` |
| `GET /api/v1/projects/{project_id}/impact/objects` | List movable plan objects (parks, housing districts, shelters, solar sites) | `impact-objects.json` |
| `POST /api/v1/projects/{project_id}/impact/evaluate` | Evaluate place/move/convert/remove actions against locks and baseline | `impact-evaluate-request.json`, `impact-evaluation.json` |
| `POST /api/v1/projects/{project_id}/impact/optimize` | Compute spatial suitability grid and ranked candidate placements | `impact-optimize-request.json`, `impact-optimization.json` |

## Save the City orchestration

Implemented in [`backend/twin_api/save_city/api.py`](../backend/twin_api/save_city/api.py) and [`backend/twin_api/save_city/view.py`](../backend/twin_api/save_city/view.py), mounted under `/api/v1/projects/{project_id}/save-city`.

| Method & Path | Purpose |
|---|---|
| `GET /api/v1/projects/{project_id}/save-city/readiness` | Check pinned baseline readiness for automated city planning |
| `POST /api/v1/projects/{project_id}/save-city/runs` | Launch a `save_city` planning workflow (`202`, `require_admin` only) |
| `GET /api/v1/projects/{project_id}/save-city/runs/latest` | Fetch the latest planning run for the project |
| `GET /api/v1/projects/{project_id}/save-city/runs/{run_id}` | Inspect a specific run and its candidate drafts |
| `GET /api/v1/projects/{project_id}/save-city/baseline/{revision}/city/{part}` | Read pinned baseline 3D city parts for the run |
| `GET /api/v1/projects/{project_id}/save-city/baseline/{revision}/city/ortho/{name}` | Read pinned baseline orthophoto |
| `GET /api/v1/projects/{project_id}/save-city/baseline/{revision}/layers/{key}` | Read pinned baseline GeoJSON layer |
| `GET /api/v1/projects/{project_id}/save-city/baseline/{revision}/numbers` | Read pinned baseline register numbers |

## Team administration

Implemented in [`backend/twin_api/admin/api.py`](../backend/twin_api/admin/api.py) under `/api/v1/admin` (`require_admin`, blocked on Tailscale Funnel judge traffic).

| Method & Path | Purpose |
|---|---|
| `GET /api/v1/admin/status` | Service and database health summary |
| `GET /api/v1/admin/overview` | Project, storage, and asset inventory overview |
| `DELETE /api/v1/admin/projects/{project_id}` | Delete a project and clean up associated state |
| `POST /api/v1/admin/storage/cleanup` | Reclaim unreferenced asset storage |
