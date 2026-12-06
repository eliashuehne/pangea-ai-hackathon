# Source agreement on the Data sources page

Status: draft for Elias's approval, 2026-12-05.

## 1. Intent

The team has heard that some PangeAI data may be wrong. Where the twin holds two or more
sources for the same quantity, the Data sources page of a project should show how far they
agree. The method is general: a comparison is defined once per quantity and source pair,
and PangeAI is one source among the compared ones, not a special case.

Decision of Elias, 2026-12-05: agreement is shown only. The twin and the register numbers
keep using the source they use today. The data shape leaves room for a later step in which
low agreement marks the numbers built on that data or switches the source, but that step is
not part of this design.

## 2. Goals, non-goals, anti-goals

Goals:

- An import computes, for every defined source pair present in the revision, one
  comparison result and stores it with the revision.
- The result has one shape for every kind of data: which sources, which method, the
  agreement figure, the tolerance it is judged against, a verdict, the places of largest
  disagreement and the receipts of both inputs.
- The Data sources page shows the comparisons under the inventory item they belong to.
- The first pair is ground elevation: the PangeAI `elevation` band against the PNOA
  LiDAR terrain grid.

Non-goals:

- No change to which source the twin or the numbers use.
- No change to the open-data registry rule "PangeAI goes first" (`opendata/registry.py`).
  The first pair needs none, because the LiDAR import is not a registry adapter
  (section 5.4).
- No comparison on request: results are computed in the import and only read by the API.

Anti-goals (failures even if the code works):

- Comparing two numbers that measure different things and calling the gap disagreement.
  Hot days is the case in the repo: PangeAI `hot_days` is a 2041 to 2060 projection at
  27.8 km cells (`valencia.limits.hot_days.grain_km`), Open-Meteo
  `climate.days_over_35c.per_year` counts past ERA5 days. A pair is defined only when
  both sources state the same quantity, unit and period.
- A verdict without its receipts, or a figure that cannot be traced to the two inputs.
- A page that says "disagree" without saying by how much and where.

## 3. Constraints

- Architecture in AGENTS.md: analysis code in a module under `backend/twin_api/`; the API
  reads through the `DataSource` interface with a fixture and a PostGIS implementation;
  every payload has a Pydantic model and an example in `contracts/examples/`; the viewer
  gets everything from `/api/v1/...`.
- Every number shown carries the call ids of all its inputs. PangeAI inputs have call ids
  from `data/calllog.jsonl`; open-data and LiDAR inputs have `src_` receipt ids from the
  `receipts` table (`opendata/fetch.py`, `lidar/manual.py`).
- Every import stage is optional (`workflow/pipeline.py`): a failed comparison is a line in
  `Extras.skipped` and never fails the import.
- The LiDAR inbox exists only for Valencia (`_manual_lidar` in `workflow/pipeline.py`).
  A project without LiDAR gets no elevation comparison, and the page shows nothing for it.
- Writing style of AGENTS.md for all texts the page shows.

## 4. Approaches

Three ways were considered (conversation of 2026-12-05):

- **A. A comparison stage in the import, results stored with the revision.** General
  through a table of pair definitions; receipts and history per revision; both data
  sources can serve it. Cost: one stage, one table, one model, one contract example.
- **B. Compute on each page load.** Nothing new stored, but cell-by-cell grid work on
  every request, no receipt for the result, no history, and the fixture source lacks the
  raw grids.
- **C. Compute the Valencia comparisons once into a fixture file.** Quickest to show, not
  general, and it is the kind of one-off analysis script AGENTS.md rules out.

Elias picked A.

## 5. Design

### 5.1 Module

`backend/twin_api/agreement/`:

- `pairs.py`: the pair definitions (section 5.2).
- `methods.py`: one function per method (section 5.3). Pure functions over numpy arrays
  and dicts, no I/O, so the tests run without a database.
- `stage.py`: `compare_revision(inputs) -> (list[Comparison], skipped)`, called by the
  pipeline.
- `models.py`: the Pydantic models of section 5.5.
- `__main__.py`: `uv run --project backend python -m twin_api.agreement --project <id>
  --revision <n> --out <file>` recomputes the comparisons of a stored revision and writes
  them as JSON. It is the way the fixture file of section 5.7 is made. It reads only what
  the revision stores: the `grid.flood` GeoTIFF from `revision_assets` and the LiDAR
  terrain entry of the `grids` city part. It never needs the LAZ inbox. (Builder check,
  my call.)

When the revision-history model of `docs/design/revision-history.md` lands, a comparison
becomes a derivation of kind `agreement` (section 10 of that design) with its figures as
`derived_numbers`. Until then it lives in a `revision_*` table like the other derived
outputs.

### 5.2 Pair definitions

```python
@dataclass(frozen=True)
class Pair:
    key: str             # "elevation.pangeai_lidar", unique per project revision
    item: str            # inventory item key in inventory.CATALOGUE, e.g. "elevation"
    quantity: str        # "Ground elevation in metres above sea level"
    method: str          # "grid_gap", later "count_ratio", "feature_match"
    sources: tuple[SourceRef, SourceRef]
    tolerance: float     # agreement threshold in the quantity's unit
    tolerance_note: str  # why this tolerance
    agree_share: float = 0.9    # share within tolerance for "agree"
    partial_share: float = 0.7  # share within tolerance for "partial"
```

`SourceRef` names where the stage finds a source's data in the import (an export result
band, a city grid, an asset, a layer) and its display label. The first definition:

| Field | Value |
|-------|-------|
| key | `elevation.pangeai_lidar` |
| item | `elevation` |
| quantity | Ground elevation in metres above sea level |
| method | `grid_gap` |
| source 1 | PangeAI `elevation` band of the `grid.flood` export (50 m cells, `workflow/recipe.py`) |
| source 2 | PNOA LiDAR terrain grid from `lidar.manual.import_tiles` (ground points, class 2) |
| tolerance | 2 m |
| tolerance note | PNOA LiDAR heights are accurate to about 0.15 m; a 50 m global elevation model is expected within a few metres on flat ground, so a gap over 2 m in a 50 m cell is more than model noise. |

Adding a pair later is one new `Pair` line, plus a method function only if the kind of data
is new.

### 5.3 Method `grid_gap`

1. Compare on the cells of the coarser grid. The PangeAI band stays in its own EPSG:4326
   pixels (read with `city.build.read_bands`); the LiDAR terrain grid is in the twin's
   local frame (`lidar/dtm.py`). Each LiDAR cell centre is turned into lon/lat with the
   inverse of `city.build.Frame` and binned into the PangeAI pixel that contains it. A
   PangeAI pixel takes the mean of its LiDAR cells, and counts only when at least half of
   the LiDAR cells that fall in it have data. LiDAR cells without ground points (value 0,
   `fill_missing=False`) are no data. When both grids have the same cell size, source 2 is
   binned into source 1 the same way. (Builder check, my call: binning avoids
   reprojecting the PangeAI raster.)
   The stage reads the LiDAR grid in the same encoded form the `grids` city part stores
   (uint16, 0.1 m steps), so the import and the CLI share one decode path; the 0.05 m
   rounding is far below the 2 m tolerance.
2. Over the cells where both have data, compute the difference source 2 minus source 1 and:
   - `cells_compared` and `coverage` (compared cells over cells of the coarser grid in the
     city extent);
   - `share_within` (share of compared cells with an absolute gap at or under the
     tolerance);
   - `median_abs_gap`, `p95_abs_gap`;
   - `bias` (mean signed gap). A large bias with a small spread points to a datum or
     offset difference rather than wrong data, and the page says so (section 5.6).
3. `worst`: the 10 cells with the largest absolute gap, each with its centre in lon/lat,
   both values and the gap. Cells closer than 500 m to an already listed cell are skipped,
   so the list shows ten places, not one sink.
4. Verdict: `agree` when `share_within >= agree_share`, `partial` when
   `>= partial_share`, else `disagree`. `not_comparable` when fewer than 1,000 cells or
   under 20 % coverage are compared, with the reason in `note`.

### 5.4 Pipeline

`workflow/pipeline.py` gets a comparison stage after `_city` and before `_analysis`:

- It needs the PangeAI elevation band and the LiDAR terrain grid at the same time. The
  PangeAI band comes from `results["grid.flood"]`. `city.build.build_grids` emits no
  elevation grid; `_manual_lidar` appends the LiDAR terrain as the city's only `elevation`
  grid, so the stage takes it from the built `grids` part. How the two reach the stage is
  the builder's call.
- A pair whose sources are not both present is skipped silently. A pair whose method
  raises adds `Agreement <key>: <error>` to `Extras.skipped`.
- `STAGES` grows by one and the stage reports progress as "Source agreement".
- `Extras` gets `comparisons: list[dict]`, which `store.publish_revision` writes.

Which source the twin shows does not change: for Valencia with the LiDAR inbox the twin's
terrain is the LiDAR grid, as today, and the comparison records each source's role
(`used` or `compared`). The PangeAI elevation stays `used` for the flood levels the
analysis and the features derive from `read_sites` and the export grids.

The PangeAI source is the 50 m `grid.flood` export, not the 100 m `grid.cover` export
that also has an `elevation` band, because it is the finer of the two and the grid the
flood depths come with. The inventory item lists both exports; the comparison names its
own call id. (Builder check, my call.)

A pair defined but missing a source in a revision (no LiDAR inbox, or a failed LiDAR
import) gets no entry; the failure itself is already a line on the job. (Builder check,
my call: no `not_computed` state.)

### 5.5 Data shape

```python
class ComparedSource(BaseModel):
    label: str              # "PangeAI export_grid elevation (50 m)"
    kind: str               # pangeai, lidar, open_data, osm
    role: str               # used (what the twin shows) or compared
    resolution: str | None  # "50 m cells"
    call_ids: list[str]

class Spot(BaseModel):
    lon: float
    lat: float
    values: list[float]     # in the order of sources
    gap: float              # source 2 minus source 1

class Comparison(BaseModel):
    key: str
    item: str
    quantity: str
    unit: str
    method: str
    sources: list[ComparedSource]
    tolerance: float
    tolerance_note: str
    verdict: str            # agree, partial, disagree, not_comparable
    metrics: dict[str, float | int]  # cells_compared, coverage, share_within, median_abs_gap, p95_abs_gap, bias
    worst: list[Spot]
    note: str | None
    receipt_ids: list[str]  # union of all sources' call ids
```

Storage: Alembic migration `0006_revision_comparisons.py` adds

```
revision_comparisons (project_id text, revision int, key text, entry jsonb,
                      primary key (project_id, revision, key))
```

the same layout as `revision_numbers`, with a foreign key to `revisions` like the other
`revision_*` tables. The number is the next free one at build time (0006 while `0005` is
the head).

`DataSource` gets `comparisons(project_id: str) -> list[Comparison]` for the published
revision. `PostGISSource` reads the table; `FixtureSource` reads the file of section 5.7;
`UnconfiguredSource` raises `SourceUnavailable` like its other methods.

API: `InventoryItem` in `inventory.py` gets `comparisons: list[Comparison] = []`, filled by
`item` key. No new endpoint. `contracts/examples/project-inventory.json` gains the
elevation comparison on the `elevation` item, and a new
`contracts/examples/comparison.json` holds one full `Comparison`.

### 5.6 Data sources page

`web/src/app/routes/project/DataOverview.tsx`, under the sources of an item:

```
Elevation and slope
  PangeAI export_grid · 6b95...
  PNOA LiDAR (CNIG) · CC BY 4.0 · src_...
  ┌ Agreement: partial ──────────────────────────────────────────────
  │ 81 % of 41,212 cells within 2 m (93 % of the city compared)
  │ Median gap 0.7 m, 95 % of gaps under 3.4 m
  │ LiDAR is 0.4 m higher on average
  │ ▸ 10 places with the largest gap
  │     39.4794, -0.3897   PangeAI 18.2 m   LiDAR 7.9 m   gap -10.3 m
  │     ...
  │ Receipts: 6b95..., src_...
  └──────────────────────────────────────────────────────────────────
```

- The verdict is a `StatusBadge`-style badge: agree, partial, disagree, not comparable.
- The bias line appears when the absolute bias is over half the tolerance, worded with the
  higher source named.
- The summary line of a topic shows a badge with the number of comparisons in it that are
  `partial` or `disagree`, so a closed topic still shows that something needs a look.
- The figures in the sketch are placeholders, not results.

### 5.7 Fixture source

`data/fixtures.json` gets an optional `comparisons` path per project, for Valencia
`data/agreement/valencia.json`, written by the CLI of section 5.1 from a PostGIS revision
that had the LiDAR inbox. Without the file the fixture source returns no comparisons.

## 6. Tests

- `methods.grid_gap` on synthetic arrays: identical grids give `agree` with zero gaps; a
  constant offset of 3 m gives `disagree` and a bias of 3 m; a grid with half no-data
  cells gives the matching coverage; a fine grid aggregated onto a coarse one gives the
  expected means; fewer than 1,000 cells give `not_comparable`; `worst` respects the
  500 m spacing.
- The stage skips a pair with a missing source without a skip note, and turns a method
  error into one skip note.
- `inventory` attaches comparisons to their item and leaves other items empty.
- Fixture and PostGIS sources return the same `Comparison` for the same stored entry.
- The contract examples validate against the models, as the existing contract tests do.
- Checks before push: `uv run --project backend --locked pytest backend/tests` and
  `npm --prefix web run build`.

## 7. Left to the builder

- How the LiDAR grid and the PangeAI band reach the stage (section 5.4).
- Component structure and styling on the page, within section 5.6.
- Names of helper functions and test files.

## 8. Follow-ups, not in this work

- A "compared only" mode for registry adapters, so an adapter whose layer PangeAI already
  has still runs for comparison (air quality: PangeAI `air_quality` against Open-Meteo
  CAMS). Needs Elias's agreement because it touches the "PangeAI goes first" rule.
- Building heights: PangeAI `building_height_100m` against LiDAR surface minus terrain and
  OSM `building:levels`.
- Named check points per pair, such as the bridge anchors X2 and X3 whose 1-in-500-year
  depths `features/README.md` marks as suspect.
- Using agreement to mark numbers or switch sources (option 2 of 2026-12-05).
