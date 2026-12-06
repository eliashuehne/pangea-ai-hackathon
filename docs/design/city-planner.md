# City planner: what is built and the target design

Status: proposal for Elias's approval, 2026-12-06. Nothing in part B is built yet.

This document describes how the twin's Plan and the Save the city run work today, and the design that replaces both with one planner model. It ignores the submission deadline.

## A. What is built today

There are two separate planning paths. They share some code but write their results to different places, and the twin's Plan toggle shows only the first.

### A1. Plan v0e (the Plan toggle)

v0e is a script that a person runs by hand: `uv run python -m twin_api.plan.build` in `backend/`. It works only for Valencia. Its input file paths are hard-coded to the call ids of three PangeAI `export_grid` calls. It writes files into `plan/` (`districts.geojson`, `freed_land.geojson`, `moves.json`, `plan_meta.json`, `cells.csv`). These files are loaded into the project as `plan.*` layers, and the twin's Plan toggle draws them. So the Plan never runs any computation when you open the twin, and it never needs Save the city.

v0e applies fixed rules. It does not optimize, search or call a model.

| Question | v0e's answer |
|---|---|
| What is a hazard? | A 100 m cell is unsafe when any of five PangeAI zone bands is above 0: river flood, coastal flood, liquefaction, landslide, wildfire. Heat and quake shaking are not counted. Floods are not simulated. The zones come precomputed from PangeAI. |
| Who moves? | Everyone in an unsafe cell, and everyone in a cell that lies partly outside the city boundary. |
| Where can people go? | Safe cells inside the boundary that are already built: GHSL built surface above 0, WorldCover built-up share of at least 0.5, and green share below 0.5. No new land is built on. |
| How many fit? | A density cap: the 90th percentile of today's residents per hectare (313.5/ha in Valencia). Cells already above the cap take nobody new. |
| Who is served first? | Origin cells sorted by the distance to their nearest receiving cell, farthest first. Each origin fills the nearest receiving cells with room. This is a greedy fill. |
| What happens to freed land? | A hand-written lookup table, `plan/freed_land_uses.json`, maps the hazard combination to a use (for example coast to dune and wetland). |
| Special cases | Team decisions, such as the liquefaction gap rule of 5 December, are written into the code. |

Other modules in `backend/twin_api/plan/` (`numbers`, `verify`, `check`, `green_balance`, `green_access`, `phases`, `long_moves`, `capacity`) compute numbers about v0e's output for the register and the README.

### A2. Save the city (the LangGraph run)

Save the city starts from the twin. `POST /api/v1/projects/{id}/save-city/runs` records a run and defers a Procrastinate job on the `projects` queue. The worker runs `save_city/workflow.py` against the project's current published revision.

The graph has four nodes:

1. **inspect** runs `readiness.inspect_city`. It reads the inventory of the revision and decides, for each of the 14 steps, whether its required data is present and usable. A step can be `ready`, `limited` (data present but with caveats), `missing` (data absent) or `unimplemented` (no evaluator).
2. **select** marks `missing` and `unimplemented` steps as skipped with their reason. It then picks the next step whose dependencies are done. When more than one step is eligible, it may ask an NVIDIA NIM model to choose, at most 3 times per run. Without `NVIDIA_API_KEY`, or on a model failure, it takes the registry order. The choice only changes the order, never the result.
3. **evaluate** runs the step's evaluator from `save_city/evaluate.py` and stores the result in the checkpoint.
4. **compare** reruns the affected steps under alternative strategies and keeps the best draft (A3).

The checkpoint is saved after every step, so a retried job resumes where it stopped.

The 14 steps, with what is built:

| Step | Evaluator | Needs | What it does | Objective it reports |
|---|---|---|---|---|
| housing | yes | boundary, `grid.hazards` (population, built surface, 5 zone bands), `grid.cover` (built-up and green shares) | v0e's rules, generalized to any city with these grids: greedy fill from unsafe to safe built cells under the 90th percentile cap | residents moved, unplaced, unknown coverage, mean and max move |
| roads | yes | drivable OSM roads, population, river flood zone | Builds the road graph that stays dry in the flood, after the housing moves. Finds the single flooded road that joins the two most populated dry components. | residents in the largest connected component, crossing length exposed |
| transmission | yes | OSM power lines, 50 m river flood grid | Flags the power line with the longest flooded length for hardening. | exposed length |
| parks | yes | boundary, OSM parks, walkable roads, population, land cover | Tests freed housing cells as park sites. Measures who gains a park within 300 m on walkable routes, also during the flood. | residents with park access, with access in the flood |
| heat | yes (PR #280) | hot days, tree height, population | Picks up to 20 populated cells in the hottest quarter without trees of 3 m, ranked by residents times hot days. | residents hot without shade, residents in planting sites |
| shelters | yes (PR #280) | OSM shelters, population, river flood zone | Counts flood-zone residents within 1 km of a dry shelter, then greedily adds up to 5 dry sites that reach the most. | residents near a dry shelter today and after |
| services | yes (PR #280) | OSM amenities, river flood zone | Lists mapped services in the flood zone, critical types first. | services exposed, critical services exposed |
| stress_test | yes | `grid.hazards` | Replays every stored hazard on the population after the moves and compares with the baseline. | exposure before and after per hazard |
| buildings | no | footprints, heights, flood, land cover, protected areas | | |
| active_travel | no | walkable roads, slope, population, services | | |
| transit | no | roads, rail, stops, routes, population | | |
| clean_power | no | solar, wind, land cover, cooling degree days | | |
| wetlands | no | flood, elevation, waterways, land cover | | |
| habitat | no | protected areas, land cover, greenness, biomass | | |

Every evaluator is deterministic: numpy and geometry over the stored grids and OSM layers. Each records the receipt ids of the inputs it read.

### A3. How drafts are combined and compared

`save_city/compare.py` tests up to three whole-city drafts:

- `balanced`: housing serves the farthest origins first, and roads picks the crossing that connects the most residents.
- `near_first`: housing serves the nearest origins first. Roads, parks and the stress test rerun on the new moves.
- `short_crossing`: roads picks the crossing with the least flooded length among those that connect at least 90% of the best. Parks and the stress test rerun.

A draft is rejected if it has no verified change or if any hazard's exposure goes up. Among the others, the ranking is lexicographic over fixed priorities: all moves placed and covered, then fewer unplaced residents, fewer unknown, more connected, more park access in the flood, more park access, shorter moves, less exposed crossing. The first metric that differs decides.

### A4. Where results go

When the run finishes, `store.publish` turns every step's `changes` (receiving areas, crossings, parks and so on) into features on layers `save-city.<step>`. It commits them as a patch on a new branch `proposals/save-city-<uuid>` from the baseline commit, using the revision history (`twin_api/history`). It also stores a manifest of scenes in `save_city_runs`. The twin plays these scenes as a tour.

So Save the city already writes a proposal branch, but the Plan toggle does not read proposal branches. It reads the `plan.*` layers from v0e.

### A5. Progress

The run reports its steps through `GET .../save-city/runs/latest`: check data, one entry per step with status, and compare drafts. Since PR #280 the twin shows "Step N of M: <what it checks>".

## B. Target design

### B1. One model: baseline, proposals, evaluation

This follows the approved revision-history design (`docs/design/revision-history.md`).

- **Baseline:** the published import revision of a city (Today).
- **Proposal:** a branch `proposals/<name>` from a baseline commit. Every planner writes one, and so can a person editing by hand. A proposal holds feature changes on plan layers (moves, receiving districts, freed-land uses, crossings, parks, shelters, plantings, hardened lines), each with receipts.
- **Evaluation:** one shared set of evaluators scores any proposal against its baseline and stores a scorecard with the proposal commit.
- **Plan toggle:** shows the selected proposal of the project. Selecting one is a project setting, and the twin reads `plan.*` layers from that proposal's commit through the API. Without a selection it shows the newest completed quick plan.
- **v0e:** imported once as the proposal `proposals/v0e` on Valencia's baseline, by a data migration that reads the existing `plan/` files. After that, `plan/build.py` is no longer the source of the Plan.

### B2. The quick planner (deterministic, no LLM)

**Purpose:** a good whole-city plan for any city in about a minute, using every data type the city has.

**Data map.** A table `planner/datasets.py` maps each of the 123 dataset ids in `city_datasets.py` to the objectives and constraints it feeds. The readiness check uses it to say, for each objective, which datasets are present, which are missing, and how that limits the result. Examples:

| Datasets | Feeds |
|---|---|
| river-flood-depth, coastal-flood-depth, wildfire-zones, landslides, liquefaction, seismic-shaking | hazard exposure of every cell, the main objective |
| population, residential-density, households, housing-footprints, building-heights, floor-area, building-use, vacancy | who lives where, and receiving capacity (floor area and vacancy give a better cap than the density percentile) |
| land-cover, impervious-surface, zoning, brownfields, industrial-areas, protected-areas, heritage-sites, land-parcels | where people may go (brownfields and vacancy first; never protected, heritage or green land) |
| road-centerlines, road-class, bridges, tunnels, sidewalks, cycleways, pedestrian-crossings, emergency-routes | connectivity in the flood, walking access, evacuation |
| transit-stops, rail, tram and metro lines, stations, service-frequency | access of receiving areas to transit |
| hospitals, clinics, schools, shelters, fire and police stations, cooling-centers | service access and services at risk |
| power-lines, substations, power-plants, water and sewer networks, pumping and treatment plants | infrastructure at risk, hardening candidates |
| solar-potential, wind-potential, energy-demand, storage-sites | clean power siting on freed land |
| heat-projections, tree-canopy, tree-height, street-trees, greenness | heat exposure and planting |
| wetlands, flood-storage, catchments, elevation, slope, streams | which freed land becomes flood storage |
| habitat-areas, green-corridors, biomass, soil-carbon | which freed land becomes habitat |
| park-boundaries, playgrounds, sports-facilities | park access |
| employment-centers, ports, airports, freight-terminals | job access of receiving areas, land that must stay |

A dataset the city lacks removes its term from the objective or falls back to a coarser source, and the scorecard says so.

**Decision variables:**

1. How many residents of each unsafe cell move to each receiving cell.
2. The new use of each freed cell: flood storage, habitat, park, clean power or left open.
3. A small set of interventions chosen from candidates: crossings kept open, lines hardened, shelters added, planting sites.

**Constraints:**

- Nobody stays in a counted hazard zone if room exists. Anyone left over is reported as unplaced.
- A receiving cell takes no more than its capacity. The capacity comes from floor area and vacancy where the city has them, otherwise the 90th percentile density cap.
- No new building on green, protected, heritage or flood land.
- A freed-land use must fit the cell (wetland where elevation and catchment allow, solar where yield is high and the land is open).
- Every number must come from inputs with receipts.

**Objective:** a weighted sum, with weights shown in the scorecard and editable per project:

- residents in hazard zones (the dominant term)
- total person-metres moved, and how far communities split (keep neighbours together)
- residents connected to the main road network during the flood
- residents within walking distance of a park, a shelter, a school and a clinic
- residents exposed to heat without shade
- infrastructure length and services in hazard zones
- green area, habitat and carbon compared with today (must not fall)

**Method:**

1. **Relocation as a min-cost flow.** Origins supply residents, receiving cells have capacities, and edge costs are distance plus penalties for poor transit, service or job access. A min-cost flow solver (OR-Tools, which runs locally and free) gives the optimal assignment for the transport part in seconds, even for 100,000 cells after coarsening to 200 to 500 m blocks. This replaces the greedy fill, which depends on serving order.
2. **Freed-land use as an assignment.** Each freed cell gets the use with the highest score under its constraints, with area targets per use (for example enough storage for the flood volume where catchment data exists). This is a small integer program or a greedy choice with a fixed priority, depending on the data available.
3. **Interventions by marginal gain.** For crossings, shelters, plantings and hardening, each candidate is scored by how much it improves the objective given steps 1 and 2. The best are added greedily up to a budget. The existing evaluators already compute these gains for one candidate. They need to return a ranked list.
4. **Joint loop.** Steps 1 to 3 repeat two or three times, because access costs depend on which crossings and parks exist. The loop stops when the objective no longer improves.
5. **Evaluation:** the shared evaluators score the result, including the stress test, and the scorecard is stored with the proposal.

**Scale to any city:** cells are coarsened to keep the flow problem under about 50,000 nodes. Large cities are split into districts that are solved separately and joined at the borders. The planner reads only what the import stored, so it runs offline on the worker.

**Output:** `proposals/quick-<run id>` with the plan layers and a scorecard. It runs automatically after every import, so every city has a Plan without anyone pressing a button.

### B3. The smart planner (LLM-driven)

**Purpose:** explore truly different plans that the quick planner's fixed weights cannot find, and explain the trade-offs.

**Loop:**

1. The model reads the readiness report, the quick plan's scorecard and the city's profile: size, hazards, data present.
2. It writes three to five strategy specs. A spec is structured data, never code: objective weights, where growth is allowed (for example a new district on a brownfield, or densifying around transit), which interventions to favour (managed retreat, protect in place, flood storage first), and limits such as the maximum move distance.
3. The quick planner's solver runs each spec. So every number still comes from the deterministic solver and the stored data. The model never produces a number.
4. The shared evaluators score each draft. The model reads the scorecards, explains the trade-offs in plain language, and may refine one spec once.
5. Each draft becomes its own proposal branch `proposals/smart-<run>-<n>`, with the model's explanation and the spec in the commit message. The person picks one for the Plan toggle.

**Progress:** each phase reports as a step: read the city, write strategies (N), solve strategy k of N, evaluate k of N, compare, explain. The twin shows "Step k of M" and the current strategy's name. The existing checkpoint makes a long run resumable.

### B4. Gaps between A and B

1. The Plan toggle reads v0e's `plan.*` layers, not a selected proposal.
2. There is no project setting for the selected proposal, and no proposal list in the twin.
3. v0e is not imported as a proposal.
4. Relocation is a greedy fill that depends on serving order, not an optimum.
5. Six steps have no evaluator: buildings, active travel, transit, clean power, wetlands, habitat.
6. Evaluators return one candidate each, not a ranked list with marginal gains.
7. Only about 30 of the 123 dataset types feed any step. There is no table mapping all of them.
8. Freed-land uses come from a hand-written table, not from the cell's data.
9. Capacity uses only the density percentile, not floor area, vacancy or zoning.
10. The LLM only orders steps. It does not write strategies or explanations.
11. Evaluation runs inside each planner. It is not a separate service that can score any proposal, including a hand-edited one.
12. The live Save the city run stays queued: the worker does not pick it up (under investigation).

### B5. Phased build plan

1. **Fix the queued-run hang** on the live worker.
2. **Plan reads proposals:** add the selected-proposal setting and the API that serves `plan.*` layers from a proposal commit. Import v0e as `proposals/v0e`, and switch the Plan toggle to the selected proposal. Valencia looks the same afterwards.
3. **Shared evaluation:** move the evaluators behind one `evaluate(proposal)` that writes a scorecard, used by both planners and by hand edits.
4. **Dataset map:** the 123-type table and its readiness report.
5. **Quick planner v1:** min-cost flow relocation, data-driven capacity, freed-land assignment and the existing interventions as ranked candidates. Run it after every import.
6. **Remaining evaluators:** wetlands, habitat, clean power, transit, active travel, buildings.
7. **Joint loop** across relocation, land use and interventions.
8. **Smart planner:** strategy specs, solver runs, comparison, explanations and per-strategy proposals with progress.
9. **Proposal picker** in the twin: list proposals with scorecards, choose one for the Plan, compare two.
