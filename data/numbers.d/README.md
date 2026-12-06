# Number register: fragments and ID schema

Every number shown in the README, the twin or the film has an entry in `data/numbers.json`, with its value, unit, a sentence saying what it is, and its receipt. That file is built from the fragments in this folder and is never edited by hand.

```
cd backend
uv run python -m twin_api.register build    # writes data/numbers.json
uv run python -m twin_api.register check    # exit code 1 on errors
uv run python -m twin_api.register show valencia.today.flood_river.residents_in_zone
uv run python -m twin_api.register readme   # rewrites the today-versus-plan table in README.md
```

The module uses only the Python standard library, so `python3 -m twin_api.register build` from `backend/` works without uv.

## Fragments

- One file per area: `data/numbers.d/<area>.json`. The file name is the area.
- Format: `{"area": "<area>", "numbers": [ ... ]}`. A bare list of entries works too.
- A city other than Valencia that appears only in the pitch or the film gets one fragment named after the city, for example `data/numbers.d/karachi.json` with ids `karachi.<area>.<subject>.<measure>`. Its numbers need toolkit receipts in `data/calllog.jsonl` like all others.
- A fragment holds only ids of its own area. Write it from the script that computes the numbers, so a new run updates it.
- Areas so far: `city`, `today`, `limits`, `bonus`, `context` (register and README), `plan` (housing plan), `venue` (the event venue in San Francisco, for the pitch), `network`, `energy`, `green`, `shade`, `shelters`, `transit`, `impact` (scenarios of the city impact model, written by `python3 -m twin_api.impact.cli run` from `backend/`; see `data/impact/README.md`). A new area is a new file.

## IDs

Format: `<city>.<area>.<subject>.<measure>`.

- Lower-case letters, digits and `_`; 4 to 6 segments separated by dots.
- City: `valencia`; `karachi` for the second city in the film; `san_francisco` only for numbers about the event venue, in the area `venue` (for example `san_francisco.venue.liquefaction.zone_share`).
- Hazard subjects use the toolkit layer names: `flood_river`, `flood_coast`, `wildfire`, `liquefaction`, `landslide`, `hot_days`. `any_zone` means at least one counted zone.
- Put the unit at the end of the measure where it is not obvious: `_m`, `_m2`, `_km2`, `_ha`, `_pct`, `_per_ha`, `_mw`, `_gwh`.
- Numbers of one feature use the feature id in lower case as subject: `valencia.network.crossing_x1.depth_max_m`, `valencia.shade.sh_h_06_10.residents_after`. The feature id in the GeoJSON can stay as it is (`X1`, `SH-H-06-10`).
- An id keeps its meaning. If the value changes, the value changes; if the meaning changes, use a new id.

Examples:

| id | value | unit |
|---|---|---|
| `valencia.city.population.residents` | from check_city | residents |
| `valencia.today.flood_river.residents_in_zone` | from check_city | residents |
| `valencia.plan.flood_river.residents_in_zone` | from read_sites over all plan polygons | residents |
| `valencia.today.network_split.north_pct` | calculated from two other entries | % |
| `valencia.limits.quake_pga.max_g` | from a module output | g |

## Entry

Required: `id`, `unit`, `text`, `source`.

- `text`: one English sentence saying what the number is, without the number itself (otherwise text and value drift apart).
- `value`: optional. `build` reads it from the source; if you give it, it must equal the source at the stated precision.
- Optional: `used_in` (`readme`, `twin`, `film`), `display`, `note`.
- Set by `build`: `value` (if missing), `raw` (the unrounded value), `data_version`, `verified`, `call_id` (the receipt the twin shows; `null` while the entry is not verified) and `problems`.

## Sources

Every source has a `kind`. Rounding: `round` is the number of decimals (negative rounds to tens, hundreds and so on); `scale` multiplies the raw value first (100 for a percentage, 0.001 for metres to kilometres). Without `round`, the decimals of the given `value` count.

**toolkit**: a value straight from a logged toolkit answer.

```json
{"kind": "toolkit", "tool": "check_city", "call_id": "9924905561477caa",
 "path": "payload.hazards[layer=flood_river].residents_in_zone", "round": 0}
```

With `"call_ids": [...]` instead of `call_id`, the path is read in every call and the results are summed, for example `read_sites` in batches of 50 sites. `"across": "max"` or `"min"` replaces the sum. A path that starts with `args.` reads the logged arguments of the call.

**script**: a value computed by our code from toolkit data.

```json
{"kind": "script", "script": "backend/twin_api/limits.py",
 "command": "uv run python -m twin_api.limits (from backend/)",
 "inputs": ["data/raw/6b9539797ece4388_export-grid-population-built-surface-flo.tif"],
 "call_ids": ["6b9539797ece4388"],
 "step": "Maximum of the quake_pga band over cells with population.",
 "output": "data/derived/valencia_limits.json", "path": "quake_pga_max_g", "round": 3}
```

`call_ids` lists the toolkit calls of all inputs; `inputs` lists files only. `output` and `path` are required: `build` reads the value from the output file (JSON, GeoJSON, or CSV as a list of rows) and compares it. Without them the entry is not verified.

**calc**: a value calculated from other entries.

```json
{"kind": "calc", "expr": "100 * part / safe", "round": 0,
 "inputs": {"part": "valencia.today.network_split.north_residents",
            "safe": "valencia.today.network_split.safe_residents"}}
```

Allowed in `expr`: numbers, the names in `inputs`, `+ - * /`, `min`, `max`, `abs`.

**external**: a figure from a published source; `value` is required.

```json
{"kind": "external", "url": "https://...", "title": "Publisher, date: title"}
```

## Field paths

The root is the logged `response` for toolkit sources and the output file for script sources.

| Path | Reads |
|---|---|
| `payload.population_2025` | a key |
| `payload.sites[0].values.flood_river.value` | an index |
| `payload.hazards[layer=flood_river].residents_in_zone` | the one list element whose `layer` is `flood_river` |
| `features[id=X1].properties.depth_max_m` | a GeoJSON feature by id |
| `networks["without_paths_bridge_at_0.5"].safe_residents` | a key that contains dots |
| `payload.sites\|len` | the number of elements |
| `payload.sites\|sum:exposure.flood_river.residents_in_zone` | the sum over the elements (also `max:` and `min:`) |
| `payload.sites\|sumprod:residents*exposure.flood_river.zone_share` | declared residents times zone share, summed over the sites |

## What check reports

- **Rejected entries**: an id that breaks the format, an id of another area, an id defined twice, or a source without `kind`. They do not enter the register; `data/numbers.json` lists them under `rejected`.
- **Not verified**: the call is not in `data/calllog.jsonl`, the path does not resolve, a file is missing, or the value differs from the source. A differing value is an error.
- **README**: every number in the prose of `README.md` must equal a verified register value at the precision written. Skipped: years, dates, clock times, return periods such as 1-in-500, climate scenarios, code, links, and the block between `<!-- numbers:ignore:begin -->` and `<!-- numbers:ignore:end -->`.
- **Ids in use**: every id quoted in `web/src` or in a JSON or GeoJSON file outside `data/raw/` must exist.
- **Call log**: call ids that appear twice and downloads that are missing.
