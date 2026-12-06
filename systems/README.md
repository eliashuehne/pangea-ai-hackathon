# City systems

The plan sites four city systems that the hackathon brief asks for: power, transit, shade and shelters. Each system has a module in `backend/twin_api/systems/` that writes a GeoJSON file to this folder. `(cd backend && uv run python -m twin_api.systems.sites)` merges the files below into `systems/sites.geojson` and checks them against the contract in this README. The twin gets the merged file from the API as layer `systems.sites` (`/api/v1/projects/valencia/layers/systems.sites`), never from this folder.

## Files

| File | `system` | Written by |
|---|---|---|
| `energy.geojson` | `energy` | `twin_api.systems.energy` |
| `demand_points.geojson` | `transit` | `twin_api.systems.transit` |
| `crossings.geojson` | `transit` | `twin_api.systems.transit` |
| `shade.geojson` | `shade` | `twin_api.systems.shade` |
| `shelters.geojson` | `shelters` | `twin_api.systems.shelters` |
| `cool_refuges.geojson` | `shelters` | `twin_api.systems.cool_refuges` (shelters and proposed buildings that serve the heat spots in summer, see `cool_refuges.md`) |
| `sites.geojson` | all four | `twin_api.systems.sites`, never edited by hand |

Each system script documents the `kind` values it writes and its method in a short Markdown file next to its output.

## Feature contract

- Every file is a GeoJSON FeatureCollection with WGS84 longitude and latitude.
- Every feature has the properties `id` (a string, unique across all files) and `kind` (the type of site within the system, for example `substation_today` or `crossing`). `system` should carry the value from the table; when it is missing, `twin_api.systems.sites` takes it from the file the feature comes from.
- Measures use snake_case names with the unit in the name, for example `residents`, `capacity_people`, `length_in_zone_m`, `max_depth_m` or `peak_mw`.
- `call_ids` lists the toolkit receipts of the data the site was computed from (see `data/calllog.jsonl`).
- `receipt` holds the call id of the `read_sites` check that confirms the site, or `null` before the check. `verified` is `false` until that check exists.
- Numbers that the twin, the README or the film show come from `data/numbers.json`, which is built from `data/numbers.d/<area>.json`. The GeoJSON files carry the per-site values; the registry carries the totals.

`twin_api.systems.sites` stops with exit code 1 and writes nothing if a feature has no string `id`, a duplicate `id`, a `system` value that differs from its file's system, no `kind`, a geometry type outside Point, LineString and Polygon (including their Multi forms), or a coordinate outside the WGS84 range. A missing input file is not an error: the output lists it in `inputs` with `present: false`.
