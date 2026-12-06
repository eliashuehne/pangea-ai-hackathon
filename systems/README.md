# City systems

The plan sites four city systems that the hackathon brief asks for: power, transit, shade and shelters. Each system has a script in `scripts/systems/` that writes a GeoJSON file to this folder. The twin reads one merged file, `systems/sites.geojson`, which `python3 -I scripts/systems/build_sites.py` builds from the files below and checks against the contract in this README.

## Files

| File | `system` | Written by |
|---|---|---|
| `energy.geojson` | `energy` | `scripts/systems/energy.py` |
| `demand_points.geojson` | `transit` | `scripts/systems/transit.py` |
| `crossings.geojson` | `transit` | `scripts/systems/transit.py` |
| `shade.geojson` | `shade` | `scripts/systems/shade.py` |
| `shelters.geojson` | `shelters` | `scripts/systems/shelters.py` |
| `sites.geojson` | all four | `scripts/systems/build_sites.py`, never edited by hand |

Each system script documents the `kind` values it writes and its method in a short Markdown file next to its output.

## Feature contract

- Every file is a GeoJSON FeatureCollection with WGS84 longitude and latitude.
- Every feature has the properties `id` (a string, unique across all files) and `kind` (the type of site within the system, for example `substation_today` or `crossing`). `system` should carry the value from the table; when it is missing, `build_sites.py` takes it from the file the feature comes from.
- Measures use snake_case names with the unit in the name, for example `residents`, `capacity_people`, `length_in_zone_m`, `max_depth_m` or `peak_mw`.
- `call_ids` lists the toolkit receipts of the data the site was computed from (see `data/calllog.jsonl`).
- `receipt` holds the call id of the `read_sites` check that confirms the site, or `null` before the check. `verified` is `false` until that check exists.
- Numbers that the twin, the README or the film show come from `data/numbers.json`, which is built from `data/numbers.d/<area>.json`. The GeoJSON files carry the per-site values; the registry carries the totals.

`build_sites.py` stops with exit code 1 and writes nothing if a feature has no string `id`, a duplicate `id`, a `system` value that differs from its file's system, no `kind`, a geometry type outside Point, LineString and Polygon (including their Multi forms), or a coordinate outside the WGS84 range. A missing input file is not an error: the output lists it in `inputs` with `present: false`.
