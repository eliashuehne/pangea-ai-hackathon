# Toolkit requests: read_sites receipts for the city systems

From Peter's systems (issue #52, PR #56, branch `claude/system-receipts-9692f5`). All toolkit calls run on Johannes' account, so the call log stays in one place. Peter's session made no toolkit call.

## What it proves

Every site in `systems/sites.geojson` gets `receipt` (the call_id of a `read_sites` answer in `data/calllog.jsonl`) and `verified: true` only if that answer confirms the site. On `main` 1ca4636, 478 of 1,528 sites are verified. These calls cover 933 of the remaining 1,050:

| System | Kind | Sites | Read as | Calls (estimate) |
|---|---|---|---|---|
| energy | `ground_pv` | 12 | the site polygon | 2 |
| energy | `wind_cell` | 1 (`WC-02`) | the site point | 1 |
| shelters | `existing_building` | 52 (moved after a rebuild) | 6 MultiPoint groups, existing flow `twin_api.systems.shelter_receipts` | 1 |
| transit | `demand_point` | 641 | 65 MultiPoint groups of up to 10 points | 6 |
| transit | `crossing` | 227 | each line as points 25 m apart (9,354 points in all), in order of rank | 23 |
| | | **933** | | **33** |

Shade is complete (106 of 106; each tree row carries the receipt of the heat spot it lies in). Not planned: the 117 `power_line_today` lines. `twin_api.systems.energy` keeps them at `verified: false` on purpose, as existing assets measured on the export grid (`9da4aea3e52ec445`, `6b9539797ece4388`); reading their 62 km inside the city would need about 2,550 more points (see the open question at the end).

## Before the calls

Work in a checkout of `claude/system-receipts-9692f5` (or of `main` once #56 is merged), with the Claude Code call-log hook active. From `backend/`:

```sh
uv run python -m twin_api.systems.receipts batch    # rewrites systems/receipt_batches.json if a site file changed
uv run python -m twin_api.systems.receipts limits   # must print OK
```

`batch` printed on 5 December, 19:02 PT: `32 requests, about 32 read_sites calls`. If it prints other numbers, a system file changed on `main`; use the new numbers, they replace the table below.

## Calls, in this order

For every request: `uv run python -m twin_api.systems.receipts show <N>` prints one line of JSON with `sites`, `layers` and `boundary_ref`. Call `read_sites` with exactly these arguments. Do not round coordinates, rename ids or reorder sites: the check matches each answer to its site by id and exact geometry.

**Paging.** Each request is sized to fit one answer page (sizes seen in the call log). If an answer still has `next_offset`, call again with the same arguments plus `offset` = `next_offset` until it is null. Every page has its own call_id; the check reads all of them.

### A. Energy, requests 1 to 3 (3 calls)

| N | Kind | Sites | Layers |
|---|---|---|---|
| 1 | `ground_pv` | 9, GS-01 to GS-09 | solar_pvout, solar_ghi, land_cover, population |
| 2 | `ground_pv` | 3, GS-10 to GS-12 | same |
| 3 | `wind_cell` | 1, WC-02 | wind_power_100m, wind_speed_100m, land_cover, population |

The counted zone layers are left out: every answer carries the exposure block for all hazards whatever the layers (call `80c57338d4b30dcc`).

`requests/energy.md` (written by `twin_api.systems.energy`) asks for the same reads: its section 1 is request 3 with the zone layers added, its section 2 is requests 1 and 2. Run each read once. An answer from `requests/energy.md` counts for these requests too, and `batch` leaves out any energy site whose answer is already logged.

### B. Shelters, existing flow (1 call)

```sh
uv run python -m twin_api.systems.shelter_receipts batch > /tmp/shelter_sites.json
```

It writes `systems/shelter_receipts_pending.json` and prints the `sites` argument: 6 MultiPoint groups (G-2-01 to G-2-06) with 52 points. Call `read_sites` with `sites` = that JSON, `layers` = `["elevation"]`, `boundary_ref` = `e39384d8b7900f24`, as in the earlier shelter calls `29d29ff71207e326`, `50d71410cd3322b8` and `98fef52cfe91d9c6`. Skip this part if `schutzraeume` has already read these 52 sites.

### C. Transit demand points, requests 4 to 9 (6 calls)

Each site is a MultiPoint group `DPG-<hash>` of up to 10 demand points, with the member ids in `properties.members`; layer `population`. Requests 4 to 8 hold 12 groups (120 points) each, request 9 holds 5 groups (41 points).

### D. Transit crossings, requests 10 to 32 (23 calls)

Each site has the crossing's id and a MultiPoint with one point in the middle of every piece of at most 25 m along the line; layers `flood_river`, `flood_river_rp100`, `flood_river_rp10`. Requests hold 10 crossings each (request 32 holds 7) and go down the rank, so request 10 holds ranks 1 to 10. The largest request has 796 points; no request is longer than 19 KB of JSON.

## After the calls (from `backend/`)

1. If the hook did not run: `python3 -I scripts/calllog.py sync <session transcript .jsonl>` from the repo root.
2. Shelters: `uv run python -m twin_api.systems.shelter_receipts ingest <call_id>`, then `uv run python -m twin_api.systems.shelters`.
3. Energy: `uv run python -m twin_api.systems.energy`. It attaches every logged answer that matches a site's id and geometry.
4. **The check:**

   ```sh
   uv run python -m twin_api.systems.receipts verify --write
   ```

   It matches every answer to its request and site, applies the pass rules below, records each transit site in `systems/receipts.json`, writes `receipt`, `verified` and `receipt_check` into `systems/demand_points.geojson` and `systems/crossings.geojson`, and rebuilds `systems/sites.geojson`. It prints a `PROBLEM` line for each site that fails and exits with code 1 if any site fails, is stale (changed since the batch) or has no answer yet. Run it without `--write` to only look.
5. `uv run python -m twin_api.systems.receipts audit`: every verified site has a finished `read_sites` call in the log (must print OK), with the count per system and kind.
6. `uv run python -m twin_api.register build`, then `uv run python -m twin_api.register check`.
7. Commit `data/calllog.jsonl` and the files steps 2 to 6 wrote, and push them to `claude/system-receipts-9692f5`, or tell Peter which branch has them. Send Peter the `PROBLEM` lines.

## Pass rules (`verify`)

- The sent geometry equals the geometry built from the current site file. Otherwise the read is stale and nothing is written for that site.
- A hazard that `read_sites` does not model under a site is listed as a data gap, not as a failure.
- Energy and demand points: `zone_share` 0 for flood_river, flood_coast, liquefaction, landslide and wildfire, and `outside_boundary` false. Energy also: solar yield, irradiation, wind power and wind speed within 2 % of the site's numbers.
- Demand point group: if a group fails, all its members stay unverified; the next `batch` reads each of them alone.
- Crossing: per hazard, `zone_share` x line length within 100 m or 25 % (the larger) of `length_in_<hazard>_m`; `length_in_zone_m` between the largest single-hazard length and their sum; each of `max_depth_rp500_m`, `max_depth_rp100_m`, `max_depth_rp10_m` within 0.5 m or 25 % of the largest value `read_sites` reports on the line.

## What to expect

A trial run against the team's own exported grids (`6b9539797ece4388`, `b208de52e1b9ee72`, `9c59901d217b616d`) instead of the toolkit gave:

- Crossings, if `read_sites` counts a point as in a zone wherever its 50 m cell has any zone share (the rule transit uses): 225 of 227 pass. The 2 others differ in depth by up to 0.73 m: the trial takes the deepest cell among all points of a line, transit only among its river-zone samples.
- Crossings, if `read_sites` counts a point only where at least half of its 50 m cell lies in the zone: 68 of 227 fail, and in every length disagreement the toolkit length is below the site's. Transit counts a whole 50 m cell as zone when any part of it is. If the real answers show this, Peter decides between recomputing transit's lengths with the toolkit's rule and showing the read length next to the site's. The calls do not have to be repeated: `verify` reads the logged answers again.

## What the toolkit cannot verify

- Heat: `hot_days` and `cooling_degree_days` have about 28 km cells and cover Valencia as one area (`zone_share` 1 for `hot_days` on every site). No site-level check exists. The cooling demand cites the city-wide read `e53002a64899f76c`.
- Plan residents per demand point and the catchments of the crossings (`residents_catchment_*`, `residents_linked`) come from the plan, not from a layer. `population` in the answer is today's GHSL count.
- The distance from each demand point to the nearest line (`metro_tram_distance_m`, `rail_any_distance_m`): a group read gives no distance per point. These numbers rest on the railway export `b7d392255c5ea965`.
- Tree rows: the street lines are not read themselves. They lie inside their heat spot, whose read confirms zone share 0.
- Today's substations: their receipt confirms the zone status that places a replacement, not zone share 0 (rule in `twin_api.systems.energy`).

## Open question for Peter

The 117 `power_line_today` lines claim their length in each zone (`length_in_zone_m_by_hazard`). They could be read like the crossings, as points 25 m apart, but only for the part inside the city. `twin_api.systems.receipts` would need a line reader for energy, and the energy module would have to accept the receipt. Until then they stay unverified, with the export receipts in `call_ids`.
