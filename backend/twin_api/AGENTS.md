# backend/twin_api: rules for agents

The root [AGENTS.md](../../AGENTS.md) and [docs/decisions.md](../../docs/decisions.md) apply first. This file says where code goes in this package and which shared pieces to reuse.

## What lives where

| Part | Folder or module | What it does |
|---|---|---|
| API | `main.py`, `projects_api.py`, `assets_api.py`, `sources.py` | FastAPI routes. They read through the `DataSource` in `sources.py` (fixture files or PostGIS), never from repo paths directly. |
| Admin | `admin/` | Settings page API under `/api/v1/admin`: storage per project, project deletion with its files, clean-up of unused files, server status. `admin/access.py` refuses Tailscale Funnel traffic; use `require_admin` on any new destructive route. |
| Schema | `db.py`, `../alembic/versions/` | SQLAlchemy Core tables and Alembic revisions. |
| Data migrations | `data_migrations/d<NNNN>_<what>.py` | Data that every database needs. Idempotent, never edited once on `main`. |
| Worker | `worker.py`, `jobs.py`, `workflow/` | Procrastinate jobs: locate, import (`workflow/recipe.py`), store and publish one revision (`workflow/store.py`). |
| PangeAI client | `pangeai/` | Toolkit calls from backend code. Every call is logged through `scripts/calllog.py`. |
| Open data | `opendata/` | Free sources that fill gaps PangeAI does not cover, each with its own receipt. |
| Per-revision analysis | `analyze/` | Numbers and layers for any city, run by the import pipeline on a revision's files. |
| 3D city | `city/`, `lidar/` | Buildings, roads, trees, water and terrain for the R3F twin. |
| Valencia analysis | `plan/`, `systems/`, `features/`, `network.py`, `safe_network.py`, `network_growth.py`, `boundary.py`, `limits.py` | Command-line modules for the submission. Run from `backend/` with `uv run python -m twin_api.<module>`. They write files in the repo and register fragments in `data/numbers.d/`. |
| Register and jury | `register.py`, `register_entries.py`, `jury.py` | Build and check `data/numbers.json`; re-run the commands behind each number. |
| City health | `health/` | City Health engine (locks and pillars), auto-utopia proposal generator and derivation cache behind `/api/v1/projects/{id}/evaluations` and `proposals/auto`. |
| Unified city planner | `planner/` | Proposal resolution for `plan.*` layers, 126-dataset map, shared proposal evaluation (`derivations` cache), min-cost flow quick planner, and LLM strategy smart planner under `/api/v1/projects/{id}/planner`. |
| Utopia flight | `utopia/` | The most livable version of any city from its stored revision (moves out of the counted zones through the Save the city allocator, parks on freed land and pocket parks), a livability and a resilience score today and after, and the scenes of its flight, behind `/api/v1/projects/{id}/utopia`. The twin plays it with the Save the city player (`?utopia=1`). |

## Reuse these, do not copy them

- **Grids:** `grid.py` reads PangeAI GeoTIFFs (`read_grid`) and holds the one `Grid` class (bands by name, `cell_of`, `centre`, `cells`). Subclass it for extra attributes, as `systems/common.py` does.
- **Call log:** `calllog.py` reads `data/calllog.jsonl` (`iter_calls`, `calls_by_id`, `find_call`). Only `scripts/calllog.py` writes the log.
- **Road graph:** `network.py` samples roads against hazard zones (`sample_road`, `is_cut`, `connect`, `UnionFind`). `safe_network.py` walks grid cells exactly; use it when you need exact zone lengths.
- **Paths:** `paths.REPO_ROOT`, never a path built from `__file__` in a new module.
- **Exposure:** `grid.exposure` is the one implementation of residents and built area in zones.

## Do not

- Do not add analysis code to `scripts/` or a new top-level folder; add a module here.
- Do not write a second reader for the call log, grids or roads. Extend the shared one and keep its old behaviour behind a parameter.
- Do not change an API payload without its example in `contracts/examples/` in the same PR.
- Do not show a number without a `call_id`; a derived number lists the call ids of all its inputs.

## Checks before you push

From the repo root: `uv run --project backend --locked pytest backend/tests`. The tests include the layout and docs checks in `backend/tests/test_repo_layout.py` and the register and plan checks in `backend/tests/test_register_checks.py`.
