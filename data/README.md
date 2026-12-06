# Data: start here

Every file under `data/` and `plan/` is listed in [`catalog.json`](catalog.json) with its source (toolkit call or script), format, content (bands, columns, property keys) and checksum. Rebuild it after adding or changing data: `python3 -I scripts/catalog.py`.

## Where things are

| Path | What it holds | Made by |
|---|---|---|
| `data/calllog.jsonl` | One JSON line per call of the eight brief tools: arguments, full response, `call_id`, `data_version`, downloaded files | `scripts/calllog.py` (hook) |
| `data/raw/` | Toolkit exports exactly as downloaded, named `<call_id>_<kind>`; never edited | the hook |
| `data/layers.json` | `list_layers` (`e4ed8844b6adfe00`): unit, in-zone rule, grain and licence of every layer | toolkit |
| `data/derived/` | Values computed from the raw exports (exposure per zone, network check) | `twin_api.grid`, `twin_api.network` |
| `data/screening/` | City screening with `check_city` | `scripts/screening_table.py` |
| `data/bonus/` | Bonus model: satellite finds in the hazard zones | `scripts/bonus/` |
| `data/numbers.d/` | Fragments of the number register, one per area; ID schema, source kinds and field paths in [`numbers.d/README.md`](numbers.d/README.md) | each owning session |
| `data/numbers.json` | The register: every number of the README, twin and film with value, unit, source and receipt | `backend/twin_api/register.py build` |
| `plan/` | Housing plan for Valencia: districts with receipts, freed land, moves, rules, per-cell table | `backend/twin_api/plan/build.py`, `backend/twin_api/plan/verify.py` |

## Rules for using the data

- Cite a toolkit result by its `call_id` (16 hex characters), not by a line number of the call log; merges can reorder lines.
- All calls so far use data version `2026-12-02b`.
- Key refs: Valencia boundary `e39384d8b7900f24`; housing plan shapes `44e956830d55e268`.
- Numbers for the README, twin and film come from the register, not from memory or from these files directly.

## Reading the grids

GeoTIFFs from `export_grid` are lon/lat (EPSG:4326), float32, `NaN` outside the boundary. `backend/twin_api/grid.py` reads them without numpy: `names, bands, meta = read_grid(path)` gives the band names, one flat row-major list per band, and `width`, `height`, `pixel_deg`, `west`, `north`. Bands named `<layer>:in_zone` give each cell's share inside the zone; population times that share, summed, reproduces `check_city`. Cells on the boundary hold only their inside part, measured on a 10 x 10 sub-grid.

## Point and grid readings can differ at zone edges

`read_sites` on a point reads a hazard layer at that point (the coastal flood model at the 30 m grain of GLO-30). `export_grid`, `check_city` and `read_sites` on polygons use the share of each grid cell inside the zone. At the edge of a zone the two can disagree. At 39.4607 N, 0.3211 W the 100 m grid and the 50 m grid (`b208de52e1b9ee72`) both give coastal share 0, while the point reading `909dc0ec972b04b0` puts the point in the coastal zone; on the 50 m grid the nearest cells with a coastal share lie about 100 m north. For the plan's scoring the polygon reading counts, because it is the measure of `check_city`. In plan v0e no housing cell contains a 50 m cell with coastal share above 0, and 123 of 5,762 housing cells (27,042 residents with the plan, 19 districts) border a 100 m cell with coastal share above 0.

## Before using a raw export

- `data/raw/` holds exports for several cities side by side. Check the city in `catalog.json` before use: the 50 m flood export `b208de52e1b9ee72` is Valencia, `4dd14d3758fdf6d6` is Venice.
- The call log hook does not run in every session. If a toolkit call is missing from `data/calllog.jsonl`, run `python3 -I scripts/calllog.py sync --transcript <session transcript .jsonl>` before committing.

## The plan in one table

`plan/cells.csv` has one row per 100 m cell inside the boundary: position, residents and built area today, a 0/1 flag per counted zone, built-up and green share, the cell's role in the plan (`stay`, `stay_receive`, `receive`, `move_zone`, `move_edge`, `zone`, `edge`, `eligible_unused`, `other`), residents moved in, residents with the plan and the district id. The rules behind the roles are in `plan/plan_meta.json` under `rules`.

## Adding data

Toolkit exports land in `data/raw/` through the call log hook. Run `python3 -I scripts/catalog.py`, check that its `checks` block is empty, and commit the data with the catalog.
