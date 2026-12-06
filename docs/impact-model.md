# City impact model: what a move does to the city

Status: design, 2026-12-05 21:00 PT (Peter, orchestrator session). The brief calls the challenge "SimCity, only with a veto for the planet". This model is the SimCity part: a player in the twin picks an object (a park, a housing block, a shelter, a solar field, a wetland), places or moves it, and sees at once what changes in every parameter the repo measures, with the receipts of the inputs. An optimizer proposes the best places for an object under the locks of the brief and the priorities the player sets.

The model adds no new hazard math. It reads the plan's 100 m cell table and the outputs of the existing modules, applies the player's actions to a copy of that state, and recomputes each parameter with the rule the owning module already uses. Where a module's rule cannot run fast enough for dragging, the impact model uses a 100 m approximation of it and reports the approximation next to the module's own value for the unchanged plan (calibration line in each parameter).

## 1. State

`CityState` is one record per 100 m cell of `plan/cells.csv` (19,219 cells). Baseline is the housing plan v0e. Today's city is carried as a second reference, so every parameter shows today, plan and scenario, and the jury's comparison (scenario against today) stays visible.

| Field per cell | Source | Call id or file |
|---|---|---|
| `residents` (plan), `population_today` | `plan/cells.csv` | grid `6b9539797ece4388` |
| `built_m2`, `builtup_share`, `green_share` | `plan/cells.csv` | grid `6b9539797ece4388`, land cover `28b471bd4bc88dc6` |
| hazard flags for the five counted zones | `plan/cells.csv` | grid `6b9539797ece4388`, `list_layers` `e4ed8844b6adfe00` |
| river flood depth (mean of the 50 m cells) | city grid `flood_river` | `b208de52e1b9ee72` |
| storeys, floor area | building height grid; floor area per resident as in `systems/energy.py` | `e54371a0c1e50938` |
| tree crown share | `data/city/valencia/trees.json`, as used by `systems/shade.py` | see `systems/shade_meta.json` |
| `use` | derived: `residential`, `park`, `floodable_park`, `wetland`, `huerta`, `solar`, `facility`, `bare`, `water`, `other` | `plan/freed_land_uses.json`, `features/`, `systems/` |
| distance to metro or tram | railways export, as in `systems/transit.py` | `b7d392255c5ea965`, `7d0b6efca888a575` |
| shelter catchment, safe street walk | `systems/shelters.geojson`, `safe_network.py` | see `systems/shelters_meta.json` |
| services (schools, health, fire stations) | new, `data/impact/services.geojson` (section 6) | OpenStreetMap, dated download |

## 2. Objects and actions

| Object | Size unit | May stand in a counted zone | What it does to its cells |
|---|---|---|---|
| `park` | ha | yes | use `park` (or `floodable_park` in the river zone), green share 1, residents 0, built area 0. A park of at least 1 ha counts for the 300 m green access rule. |
| `housing` | residents | no | use `residential`, residents up to the density cap of 313.5 per ha, built area and floor area at the plan's floor area per resident |
| `shelter` | places | no | marks a facility cell; capacity at 3.5 m² per person (`shelters_config.json`) |
| `solar_field` | MWp | no (as the energy system) | an overlay on the cells that `ground_solar_cells(..., inhabited=True)` in `systems/energy.py` allows: the energy system's ground solar rule without its step "at most 1 resident per cell" (Peter, 2026-12-05), so Planner fields may also stand on bare land and paved yards in inhabited cells; moves nobody; yield from `solar_pvout` as in `systems/energy.py` |
| `wetland` | ha | yes | use `wetland`, green share 1, biomass analog for Albufera marsh |

Actions, each with a GeoJSON polygon in longitude and latitude, rasterized to cells whose centre lies in the polygon:

- `place`: the object takes the target cells.
- `move`: the object leaves its origin cells and takes the target cells. By default the move is a swap: what stood on the target goes to the origin. If that is not allowed (residents into a counted zone, for example), the displaced residents are relocated by the plan's rule and the origin becomes `bare` unless the action names `fill_origin`. No action gives a cell that touches a counted zone new buildings or residents: such origin cells take the target's green but none of its buildings, and residents sent to a zone cell (a housing block placed or moved into a zone) move by the plan's rule or, for a new block, are not placed.
- `convert`: the cells get another use.
- `remove`: the object goes; its cells become `bare` or the use named in `fill_origin`.

**Relocation rule.** Residents displaced by an action move to the nearest safe, built, not green cells with room below the density cap, nearest first, exactly the rule of `plan/plan_meta.json` and `plan/capacity.py`. The impact model calls that code, it does not copy it. Every scenario reports how many residents moved, the mean and the longest move, and the flows.

## 3. Parameters

Phase 1 parameters ship first; phase 2 follows when phase 1 runs in the twin. "Better" says which direction counts as an improvement in the score. "Reuse" names the module whose rule the parameter follows.

| Group | Key | What it is | Better | Lock | Reuse | Phase |
|---|---|---|---|---|---|---|
| safety | `zone_residents.<hazard>` (5 keys) | residents in each counted zone | lower | at most the plan value (0) | `grid.py`, `plan/check.py` | 1 |
| safety | `zone_built_m2.<hazard>` (5 keys) | built area in each counted zone | lower | at most today | `grid.py` | 1 |
| population | `residents.total` | residents in the city | equal | exactly 860,025 (`check_city` `9924905561477caa`) | `plan/verify.py` | 1 |
| population | `relocation.residents` | residents the action makes move | lower | none | `plan/capacity.py` | 1 |
| population | `relocation.mean_m` | mean move distance of those residents | lower | none | `plan/long_moves.py` | 1 |
| population | `density.cells_over_cap` | receiving cells above 313.5 per ha | lower | no new cell above the cap | `plan/capacity.py` | 1 |
| green | `green.area_ha` | green land | higher | at least today, 6,282.9 ha | `plan/green_balance.py` | 1 |
| green | `green.biomass_t` | carbon in above-ground biomass, analog values per use | higher | at least today, 29,228 t | `plan/green_balance.py` | 1 |
| green | `green_access.share` | residents within 300 m of a green space of at least 1 ha | higher | none | `plan/green_access.py` | 1 |
| heat | `heat.residents_in_heat_cells` | residents in heat cells (rule of `shade_config.json`) | lower | none | `systems/shade.py` | 1 |
| heat | `heat.residents_near_park_cooling` | residents within 350 m of a park of at least 10 ha (Aram et al. 2019, `data/impact/assumptions.json`) | higher | none | new | 2 |
| energy | `energy.cooling_peak_mw` | peak cooling demand at 46.8 °C | lower | none | `systems/energy.py` | 1 |
| energy | `energy.solar_yield_gwh` | yearly solar yield of rooftops and ground fields, `solar_pvout` per cell; replaces the planned `energy.rooftop_pv_gwh` | higher | none | `systems/energy.py` | 2 |
| mobility | `transit.share_400m` | residents within 400 m of a metro or tram line | higher | none | `systems/transit.py` | 1 |
| mobility | `transit.north_south` | residents north and south of the river cut | none (shown) | none | `systems/transit.py` | 2 |
| emergency | `shelter.share_500m` | residents within a 500 m safe street walk of a shelter | higher | none | `systems/shelters.py` | 1 |
| emergency | `shelter.capacity_gap` | residents in catchments without covered space | lower | none | `systems/shelters.py` | 2 |
| emergency | `park_exit.longest_m` | longest walk out of a park in the river zone | lower | none | `systems/shelters.py` | 2 |
| services | `services.school_share` | residents within 300 m of a school (all 214 OpenStreetMap schools, so it overstates primary school access) | higher | none | new, data from section 6 | 2 |
| services | `services.health_share` | residents within 600 m of one of the 36 public primary care centres | higher | none | new | 2 |
| services | `services.fire_share` | residents within the response radius of a fire station; unavailable, because no source gives the radius (`data/impact/README.md`) | higher | none | new | 2 |
| construction | `build.new_floor_m2` | floor area to build for relocated residents | lower | none | `systems/energy.py` (floor area per resident) | 1 |
| construction | `build.embodied_co2_t` | embodied carbon of that floor area at 335 kg CO2e per m² (Röck et al. 2020); shown, not scored, because it follows `build.new_floor_m2` | lower | none | new | 2 |

Each parameter in the API carries `receipt_ids` (the call ids of every input) and `assumption_keys`. A parameter whose inputs are missing is returned with `available: false` and a reason; it never gets a made-up value.

## 4. Locks

The brief's locks become hard constraints. A scenario that breaks one is shown in red with the reason; the optimizer never proposes it.

| Lock | Rule |
|---|---|
| `everyone_stays` | residents in the city add up to 860,025 |
| `no_resident_in_zone` | no resident in any counted zone (the plan's value is 0 for each) |
| `built_not_more_exposed` | built area in each counted zone at most today's |
| `exposure_not_above_plan` | residents and built area in the cells that touch each counted zone at most as in the housing plan in `plan/`, named by `plan/plan_meta.json` (v0e has 0 in each zone) |
| `density_cap` | no receiving cell above 313.5 residents per ha |
| `greener_than_today` | green land at least 6,282.9 ha and biomass carbon at least 29,228 t |

## 5. Score and optimizer

**Score.** For each scored parameter k, `d_k = sign_k * (scenario_k - plan_k) / scale_k`. One point is 1 % of the city: `scale_k` is 1 % of the population (8,600 residents) for resident counts, 0.01 for shares, and 1 % of the city's total after the plan for areas, loads and floor area (green land, biomass carbon, cooling peak, and for `build.new_floor_m2` the whole floor area after the plan, 86.63 km², register `valencia.energy.floor_area.cooled_km2`, not the plan's new floor area). The group score is the mean of its scored `d_k`; the total is the weighted sum of group scores with the player's weights (sliders per group in the twin, default 1 each).

Not scored, but shown: the safety parameters and the other locks with a fixed value (`residents.total`, `density.cells_over_cap`), because a lock decides on its own and a value that is almost always 0 would only dilute its group's mean; and `relocation.mean_m`, because the move is already counted by `relocation.residents` and `build.new_floor_m2`. `GET model` states `scored` for each parameter.

Peter decided these rules on 2026-12-05 after the first engine run: with 1 % of the plan's new floor area as the scale, moving flood park stage 1 into the city scored -80.7, of which -67.7 came from new floor area alone. With the rules above the same move scores about -29.7 (population -16.2, construction -13.9, mobility -4.8, energy +3.0, green +1.2, heat +1.0). The score is a ranking aid; the twin shows the parameters, not only the score.

**Optimizer.** Given an object type and size, optionally an object to move, and the weights:

1. Candidate anchors: every cell where the object may stand (section 2), minus cells excluded by the player.
2. Suitability surface: the score of placing the object at each anchor, computed with delta evaluation. Sums change only on the footprint and the relocation targets; the distance-based parameters (green access, transit, shelters, services) are kept as per-cell coverage counts, so a placement changes them only within the radius around the footprint. Delta evaluation must equal full evaluation; tests check that on random scenarios.
3. Footprint: from each of the best anchors, grow the footprint cell by cell, always adding the neighbour with the best marginal score, until the size is reached.
4. Top k with a minimum separation (default 500 m), then a swap search that tries moving each footprint cell to a neighbour while the score improves. A second swap search then tries every neighbouring cell for each footprint cell, on the footprints in order of their score, until no swap improves or its budget is used; a footprint it improves is added next to the one it started from.
5. Several objects: place them one after another, then repeat the swap search over all of them. This step is not built: the API takes one object per call and scores it against the unchanged plan.

The surface is returned as a grid in the encoding of `city-grids` (uint8, 0 means not allowed), so the twin draws it like any other grid layer. Top candidates get a `read_sites` receipt through the worker when the PangeAI connection is available; until then they carry `verified: false`, as the systems do.

Performance targets: evaluate under 300 ms so that dragging feels live; optimize for one object under 10 s. The analysis stays in the standard library, as the rest of `backend/twin_api/`.

Reproducibility: the optimizer reads no clock and draws no random number. Its budgets count cell evaluations (`SURFACE_WORK` for the surface lattice, `GROW_WORK` for greedy growth and the first swap search, `POLISH_WORK` for the second swap search, in `backend/twin_api/impact/optimize.py`), and ties go to the lower cell index, so the same request on the same data returns the same surface and candidates on any machine. On 2026-12-05, on a laptop under load from other sessions (load average 16), one call took 0.1 to 3.3 s for the requests in the tests and for moving wetland SH-W-07-10, and 4.4 s for moving flood park FP-S1 (1,077 cells).

Limits of the search, from the check of 2026-12-06 (`backend/tests/test_impact_optimize.py`):

- A candidate shows the score, the locks and the parameter changes that `evaluate` gives when the planner applies it. For 320 candidates of 71 requests (new objects of all five types, moves of all 4 parks, 8 wetlands and 12 solar fields, of 8 districts and 4 shelters, 13 sets of weights, 7 variants of top_k, separation and exclusion) the scenario was also computed by a full pass over all cells: the values equal those of the delta evaluation to 14 digits, every lock holds, all residents stay and nobody lives in a counted zone.
- A new object needs a size above 0 and covers at most 375 cells (`MAX_NEW_CELLS`, 288 ha for a park or a wetland); a larger one gets no candidates and a note. Before this limit a new park of 400 ha took 6 s, one of 800 ha 44 s, one of 3,000 ha more than 6 minutes with the state lock held, and a size of 10 million ha took the server's memory until the system killed the process. The planner's size field has no upper bound.
- The search is a heuristic with a fixed budget, not a proof of the best place. A search without budget (every allowed anchor, growth and swaps over the whole frontier until no swap improves) found a higher score for a new park: 0.5497 against 0.5286 for 1 ha, 1.7921 against 1.6818 for 5 ha and 3.3047 against 3.0719 for 10 ha. It took 3 s, 22 s and 119 s; the optimizer 0.7 s, 3.3 s and 3.2 s. Before the second swap search (`POLISH_WORK`, added on 2026-12-06) the optimizer's best scores for 5 ha and 10 ha were 1.3072 and 1.9174. The second search runs for footprints of up to 16 cells (`GROW_MAX`); for 29 of the 60 movable objects of that size it found a better place than before, for none a worse one, and no object got fewer candidates.
- Each place is scored against the unchanged plan. Actions the player has already made are not part of the search, so a candidate applied on top of them can score differently in `evaluate`.
- A candidate with a score below 0 is worse than the unchanged plan, and the notes say so. For 65 of the 128 districts every place found scores below 0.
- Time: on 2026-12-06, with the second swap search, each of the 152 movable parks, wetlands, solar fields and districts was searched in under 5 s (slowest: wetland SH-W-03-10b, 4.5 s), and the slowest of the 71 requests of the check took 5.9 s (a new 5 ha park with only the mobility weight). Before the fixes, 8 of the 128 districts took more than 10 s, the slowest 45 s.
- In the plan the 500 m reach of the shelter sites already covers the residents (all but 0.3 of 860,025 in the model's straight-line count), so no place for another shelter changes a parameter that shows after rounding. The answer still lists places, with score 0.0000 and a note.
- The drawn surface gives a cell without a scored lattice cell of its own the value of the nearest scored one at most two lattice steps away; at most 3 % of the allowed cells stay 0 (181 of 6,541 for a moved district of 100 cells). Before, 7 % of the allowed cells of a new 5 ha park and up to 44 % for a moved flood park were drawn as 0, the value for not allowed.

## 6. Data: what we have, what we add

We have everything for phase 1 in the repo: the plan grid with people, built area, hazards and land cover, the flood depth grids, buildings with heights, roads and the safe street network, railways, substations and power lines, the systems' sites and the green balance analogs.

To add (phase 2), in `data/impact/`, each entry with a dated source:

- **Services** from OpenStreetMap through the Overpass API inside the city boundary: schools (`amenity=school`), primary care and hospitals (`amenity=clinic|doctors|hospital`, `healthcare=*`), fire stations (`amenity=fire_station`), police (`amenity=police`). Raw answer in `data/raw/` named with the download date, an entry in `data/catalog.json`, licence ODbL with attribution.
- **Assumptions** in `data/impact/assumptions.json`, one entry per value with key, value, unit, one sentence, source, URL and access date: park cooling distance and the park size it needs (meta-analysis, for example Bowler et al. 2010), embodied carbon per m² of new residential floor area, walk radius to a primary school, walk radius to primary care, fire service response radius. A value without a source is not added.
- **Toolkit layers** that would sharpen the model: a `solar_pvout` grid by `export_grid` for per-cell solar yield, and `street_heat` once the toolkit offers it. Calls go through the call log as always.

`assumptions.json` schema:

```json
{
  "schema": 1,
  "assumptions": [
    {
      "key": "park_cooling_distance_m",
      "value": 0,
      "unit": "m",
      "sentence": "Distance from the edge of a park of at least the minimum size up to which the park lowers the air temperature, as reported by the source.",
      "source": "author, year, journal",
      "url": "https://doi.org/...",
      "accessed": "2026-12-05"
    }
  ]
}
```

## 7. API

All under `/api/v1/projects/{id}/impact/`. Examples in `contracts/examples/`; Pydantic models in `backend/twin_api/impact/models.py`.

| Method and path | Request example | Response example |
|---|---|---|
| `GET model` | none | `impact-model.json`: object types, groups with default weights, parameters with units, direction, locks and receipts, assumptions |
| `GET objects` | none | `impact-objects.json`: movable objects of the plan (parks on freed land, housing districts, shelters, solar sites) with id, type, size and polygon |
| `POST evaluate` | `impact-evaluate-request.json` | `impact-evaluation.json`: today, plan and scenario per parameter, locks, score, relocations, changed cells, plain-language explanations |
| `POST optimize` | `impact-optimize-request.json` | `impact-optimization.json`: suitability grid, ranked candidates with their parameter changes |

The examples on this branch are the agreed interface between the backend and the web sessions. A change to one of them goes into the PR description and is announced to the other session.

The response examples and the two request examples are written by `cd backend && python3 -m twin_api.impact.cli run` from real engine calls on named scenarios (`data/impact/scenarios.json`); the key `_generated` in each says which command and scenario made it. The same command writes every number of those scenarios to the register (`data/numbers.d/impact.json`), and `python3 -m twin_api.impact.cli check` runs them again and compares. A number from this model goes into the film or the twin only through such a scenario; `data/impact/README.md` says how to add one.

## 8. Twin

A Planner mode in the twin route (`/projects/:id/twin`), in shadcn panels floating over the canvas:

- a toolbar with the object types; click an existing object (from `objects`) or draw a rectangle of the chosen size; drag it to the new place;
- while dragging, a debounced `evaluate`; the panel lists the parameters by group with today, plan and scenario and a coloured change, the locks as badges, the score, and the explanations;
- the changed cells and the relocation flows drawn in the scene;
- "Find the best place" calls `optimize`, draws the suitability surface as a heat map and the top candidates as outlines the player can click to apply;
- sliders for the group weights.

## 9. Limits

- The model works on 100 m cells. Green access and transit use straight-line distances on cell centres; the owning modules use 20 m cells (green access) and line geometry (transit). The calibration line of each parameter states the difference on the unchanged plan.
- It does not simulate traffic, land prices or water flow. A park moved into the river zone keeps the zone as the toolkit maps it; how a park would change the flood is a separate model.
- Phase 2 parameters that rest on assumptions are labelled as such in the twin, with the source of each assumption.

## 10. Work split

| Session | Branch (target: this branch) | Owns | Delivers |
|---|---|---|---|
| Orchestrator (Peter) | `claude/distracted-mayer-4336ca` | `docs/impact-model.md`, `contracts/examples/impact-*.json` (draft) | design, integration, PR to `main` |
| Impact engine | own worktree | `backend/twin_api/impact/`, one router line in `backend/twin_api/main.py`, `backend/tests/test_impact*.py`, `data/numbers.d/impact.json` | state, actions, phase 1 parameters, locks, score, `model`, `objects`, `evaluate`, then `optimize` |
| Impact data | own worktree | `data/impact/`, new files in `data/raw/`, catalog entries | services from OpenStreetMap, `assumptions.json`, toolkit export plan |
| Planner UI | own worktree | `web/src/twin/planner/`, small hooks in `web/src/twin/Twin.tsx` and `web/src/twin/api.ts` | Planner mode against the examples, then against the running API |
