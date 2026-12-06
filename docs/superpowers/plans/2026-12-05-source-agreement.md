# Source agreement Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The import compares sources of the same quantity (first: PangeAI elevation against PNOA LiDAR terrain), stores one `Comparison` per pair with the revision, and the Data sources page shows it under its inventory item.

**Architecture:** A new package `backend/twin_api/agreement/` holds pair definitions, a pure `grid_gap` method, the stage the import pipeline calls and a CLI. Results go to a new `revision_comparisons` table (PostGIS) or `data/agreement/<project>.json` (fixture), are read through `DataSource.comparisons()` and attached to `InventoryItem.comparisons`. `DataOverview.tsx` renders them.

**Tech Stack:** Python 3.12, numpy, Pydantic, SQLAlchemy, Alembic, FastAPI, pytest; React 19, TypeScript, TanStack Query, shadcn/ui.

**Spec:** `docs/superpowers/specs/2026-12-05-source-agreement-design.md`

## Global Constraints

- Show only: no change to which source the twin or the numbers use; no change to `opendata/registry.py`.
- Every stage failure becomes one `Extras.skipped` line `Agreement <key>: <ExcType>: <msg>`; never fails the import.
- Tolerance 2 m; `agree_share` 0.9; `partial_share` 0.7; `not_comparable` under 1,000 compared cells or under 20 % coverage; `worst` holds 10 spots at least 500 m apart; a coarse cell counts when at least half of its fine cells have data.
- Every `Comparison.receipt_ids` is the union of its sources' call ids and is never empty.
- Writing style (AGENTS.md): no em dash (U+2014) in code, copy or docs.
- Checks before every push: `uv run --project backend --locked pytest backend/tests` and `npm --prefix web run build`.
- Contract example changes ship in the same commit as the model change.

## Review Focus

- LiDAR grid that only partly overlaps the PangeAI grid (LiDAR covers a few tiles of the city): coverage below 20 % must give `not_comparable`, not `disagree`. Test in Task 1.
- PangeAI cells that are NaN (outside the boundary): excluded, never counted as a gap. Test in Task 1.
- A revision imported before this feature has no `revision_comparisons` rows: inventory returns `comparisons: []` and the page renders unchanged. Test in Task 3.
- Fixture project without `comparisons` in `data/fixtures.json`: `[]`, no error. Test in Task 3.
- A project without LiDAR: the stage writes nothing and adds no skip line. Test in Task 2.

---

### Task 1: Models, pair definition and the `grid_gap` method

**Files:**
- Create: `backend/twin_api/agreement/__init__.py`, `models.py`, `pairs.py`, `methods.py`
- Create: `contracts/examples/comparison.json`
- Test: `backend/tests/test_agreement.py`

**Interfaces:**
- Produces: `ComparedSource`, `Spot`, `Comparison` (fields exactly as spec section 5.5) in `agreement/models.py`.
- Produces: `Pair` and `SourceRef` dataclasses and `PAIRS: list[Pair]` in `agreement/pairs.py`, with the one `elevation.pangeai_lidar` pair of spec 5.2 (item `elevation`, unit `m`).
- Produces in `agreement/methods.py`:
  - `@dataclass Grid: values: np.ndarray (float64, NaN = no data, row 0 = north), west: float, north: float, step_x: float, step_y: float, crs: str ("EPSG:4326" in degrees, or "local" in metres)`.
  - `grid_gap(a: Grid, b: Grid, *, frame_origin: dict | None, tolerance: float, agree_share: float, partial_share: float) -> tuple[str, dict[str, float | int], list[tuple[float, float, float, float, float]], str | None]` returning `(verdict, metrics, worst, note)`; `worst` items are `(lon, lat, value_a, value_b, gap)`; gap is `b - a`. `frame_origin` is the city meta `frame.origin` dict (`lon`, `lat`, `m_per_deg_lon`, `m_per_deg_lat`) and is required when one grid is `local`.
  - `lidar_grid(entry: dict) -> Grid` decodes a `grids` city part entry (uint16 base64, `value = raw * scale + offset`, raw 0 = NaN; extent `[x0, y0, x1, y1]` in local metres, north row first).
  - `geotiff_band(path: Path, band: str) -> Grid` reads a band with `city.build.read_bands`.

- [ ] **Step 1: Write the failing tests** in `backend/tests/test_agreement.py`:
  - `test_identical_grids_agree`: same 40x40 grid (> 1,000 cells) as a and b: verdict `agree`, `share_within == 1.0`, `median_abs_gap == 0`, `bias == 0`.
  - `test_constant_offset_disagrees_with_bias`: b = a + 3.0: verdict `disagree`, `bias == pytest.approx(3.0)`, `share_within == 0`.
  - `test_nan_cells_are_excluded`: half of a's cells NaN: `cells_compared == 800`, `coverage == pytest.approx(1.0)` (coverage counts only cells where the coarser grid has data), no NaN in metrics.
  - `test_fine_local_grid_is_binned_into_coarse_degree_grid`: a 4326 grid of 50 m pixels, b a local 10 m grid built so each coarse cell's mean is known: binned means match; a coarse cell with fewer than half its fine cells known is not compared.
  - `test_low_coverage_is_not_comparable`: b covers 10 % of a: verdict `not_comparable`, `note` names the coverage.
  - `test_too_few_cells_is_not_comparable`: 20x20 grids: `not_comparable`.
  - `test_worst_spots_are_spaced`: two large gaps in adjacent cells and one far away: `worst` lists the larger adjacent one and the far one, not both adjacent; at most 10.
  - `test_lidar_grid_decodes_city_part_entry`: an entry made by `lidar.dtm` encoding rules decodes to the original heights within 0.05 m and raw 0 to NaN.
  - `test_comparison_contract_example`: `Comparison.model_validate_json(contracts/examples/comparison.json)`.
- [ ] **Step 2:** `uv run --project backend --locked pytest backend/tests/test_agreement.py -q`, expect import errors.
- [ ] **Step 3:** Implement models, pairs and methods. Binning: inverse frame `lon = lon0 + x / m_per_deg_lon`, `lat = lat0 + y / m_per_deg_lat` for each fine cell centre, then `col = floor((lon - west) / step)`, `row = floor((north - lat) / step)` in the coarse grid; use `np.bincount` for sums and counts. The coarser grid is the one with the larger cell size in metres (degrees converted with the frame); on equal size, b is binned into a. Metrics keys: `cells_compared`, `coverage`, `share_within`, `median_abs_gap`, `p95_abs_gap`, `bias`, rounded to 3 decimals. Write `comparison.json` with the elevation pair and plausible placeholder values that validate.
- [ ] **Step 4:** Run the tests, expect PASS.
- [ ] **Step 5:** Commit `Agreement: models, elevation pair and grid_gap method`.

### Task 2: Pipeline stage, storage and CLI

**Files:**
- Create: `backend/twin_api/agreement/stage.py`, `backend/twin_api/agreement/__main__.py`
- Create: `backend/alembic/versions/0006_revision_comparisons.py` (next free number; `down_revision` = current head)
- Modify: `backend/twin_api/db.py` (table `revision_comparisons`), `backend/twin_api/workflow/pipeline.py` (`Extras.comparisons`, `STAGES` + 1, stage call after `_city`), `backend/twin_api/workflow/store.py` (`publish_revision(..., comparisons: list[dict] | None = None)`), `backend/twin_api/workflow/run.py` (pass `extras.comparisons`)
- Test: `backend/tests/test_agreement.py`, `backend/tests/test_workflow.py`

**Interfaces:**
- Consumes: Task 1.
- Produces: `compare_revision(*, pangeai_grids: dict[str, tuple[Path, list[str]]], city_grids: list[dict], frame_origin: dict | None, pairs: list[Pair] = PAIRS) -> tuple[list[Comparison], list[str]]`. `pangeai_grids` maps export step keys (`"grid.flood"`) to `(GeoTIFF path, call_ids)`; `city_grids` is `parts["grids"]["grids"]`. Returns comparisons and skip lines.
- Produces: `revision_comparisons (project_id, revision, key, entry jsonb)`, PK `(project_id, revision, key)`, FK `(project_id, revision)` to `revisions` with `ondelete="CASCADE"` like `revision_numbers`.
- Sources: source 1 role `compared`, kind `pangeai`, label `PangeAI export_grid elevation (50 m)`; source 2 role `used`, kind `lidar`, label `PNOA LiDAR terrain (CNIG)`, resolution from the entry's cell size. The LiDAR source is the `elevation` entry of `city_grids` only when its receipt ids start with `src_`.

- [ ] **Step 1: Write the failing tests:**
  - `test_stage_skips_pair_without_lidar_silently`: no `elevation` city grid: `([], [])`.
  - `test_stage_turns_method_error_into_skip_line`: monkeypatch `methods.grid_gap` to raise `ValueError("x")`: `([], ["Agreement elevation.pangeai_lidar: ValueError: x"])`.
  - `test_stage_builds_comparison_with_union_receipts`: a small GeoTIFF written with the repo's existing test helpers (see `test_city.py` / `test_assets.py`) and a LiDAR entry: one `Comparison`, `receipt_ids` contains both call ids, roles `compared`/`used`.
  - In `test_workflow.py`, following its existing publish tests: `publish_revision(..., comparisons=[entry])` writes one `revision_comparisons` row (skip when the test DB is unavailable, as the neighbouring tests do).
- [ ] **Step 2:** Run, expect FAIL.
- [ ] **Step 3:** Implement. In `pipeline.run_stages`, after `_city`, call a `_agreement(results, extras, progress)` helper that decodes `extras.city_parts["grids"]` and `["meta"]` (they are JSON bytes at that point) and collects `.tif` files from `results` like `_analysis` does; progress text `Source agreement`. CLI: `python -m twin_api.agreement --project <id> --revision <n> --out <file>` reads the `grid.flood` asset path from `revision_assets` (via `storage`) and the `grids`/`meta` parts from `revision_city_parts`, writes `{"comparisons": [...]}`.
- [ ] **Step 4:** Run the tests and the full backend suite, expect PASS.
- [ ] **Step 5:** Commit `Agreement: import stage, revision_comparisons table and CLI`.

### Task 3: Data source and inventory

**Files:**
- Modify: `backend/twin_api/sources.py` (`DataSource.comparisons`, `FixtureSource`, `PostGISSource`, `UnconfiguredSource`), `backend/twin_api/inventory.py` (`InventoryItem.comparisons`), `contracts/examples/project-inventory.json`
- Test: `backend/tests/test_sources.py`, `backend/tests/test_inventory.py`

**Interfaces:**
- Produces: `DataSource.comparisons(project_id: str) -> list[Comparison] | None` (None for an unknown project, like `list_numbers`). Fixture: optional `"comparisons": "data/agreement/<id>.json"` in the project's `data/fixtures.json` entry; missing key or file gives `[]`. PostGIS: rows of the project's `current_revision`. Unconfigured: raises `SourceUnavailable`.
- Produces: `InventoryItem.comparisons: list[Comparison] = []`, filled where `comparison.item == entry.key`.

- [ ] **Step 1: Write the failing tests:** fixture source with a temp `fixtures.json` pointing at a comparisons file returns it; without the key returns `[]`; `UnconfiguredSource().comparisons("x")` raises; inventory from a fake source with one elevation comparison puts it on item `elevation` only; inventory from the real fixture source (no comparisons file) has every item's `comparisons == []`; the updated `project-inventory.json` validates.
- [ ] **Step 2:** Run, expect FAIL.
- [ ] **Step 3:** Implement; add the elevation comparison from `comparison.json` to the `elevation` item of `project-inventory.json`.
- [ ] **Step 4:** Full backend suite, expect PASS.
- [ ] **Step 5:** Commit `Agreement: comparisons through the data source and the inventory`.

### Task 4: Data sources page

**Files:**
- Modify: `web/src/app/api/types.ts`, `web/src/app/routes/project/DataOverview.tsx`
- Create: `web/src/app/routes/project/AgreementBox.tsx`

**Interfaces:**
- Consumes: the `Comparison` JSON of Task 1 under `InventoryItem.comparisons`.

- [ ] **Step 1:** Add `ComparedSource`, `Spot`, `Comparison` types and `comparisons: Comparison[]` on the inventory item type.
- [ ] **Step 2:** `AgreementBox({ comparison })` renders, per spec 5.6: a header `Agreement: <verdict>` with a `Badge` (agree, partial, disagree, not comparable); `<share_within %> of <cells_compared> cells within <tolerance> <unit> (<coverage %> of the city compared)`; `Median gap <x> <unit>, 95 % of gaps under <y> <unit>`; when `|bias| > tolerance / 2`, `<label of the higher source> is <|bias|> <unit> higher on average`; a collapsible `10 places with the largest gap` list with lat, lon, both values and the gap; receipts with `ReceiptChip` if it fits, else monospace ids; `note` when present. Labels: the short source names (`PangeAI`, `LiDAR`) are derived from `kind`.
- [ ] **Step 3:** `DataOverview.tsx` renders an `AgreementBox` per comparison under an item's sources, and the topic `summary` shows a badge `<n> to check` when any comparison in the topic is `partial` or `disagree`.
- [ ] **Step 4:** `npm --prefix web run build`, expect success.
- [ ] **Step 5:** Commit `Agreement: show comparisons on the Data sources page`.

### Task 5: Valencia fixture file

- [ ] If a PostGIS database with a Valencia revision that has the LiDAR grid is reachable (`docker compose` locally), run the CLI to write `data/agreement/valencia.json` and add `"comparisons"` to the Valencia entry of `data/fixtures.json`. If not, leave both out and note in the PR that the fixture file follows once the server revision is available.
- [ ] Commit `Agreement: Valencia comparison fixture` when the file exists.
