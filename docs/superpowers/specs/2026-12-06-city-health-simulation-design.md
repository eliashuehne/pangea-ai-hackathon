# Universal Multi-City Health Simulation and Revision Evaluation

Status: draft for Elias's approval, 2026-12-06.

## 1. Intent

Every city imported into the platform should be evaluated and simulated with the same physical rigor currently available only for Valencia. A user or judge should be able to pick any city on Earth, inspect its baseline City Health on `baseline`, branch from `baseline` or from any edited revision (`proposals/<slug>`), simulate real interventions (auto-generated or manual), and inspect concrete outcomes on a City Health Dashboard: how many people were saved from worst-case hazards, how much of the road and power network survives, whether cooling demand is met by local renewables, and how each metric traces back to PangeAI `call_id`s and open-data receipts.

## 2. Goals, non-goals, anti-goals

Goals:

- Generalize the 100 m cell state, relocation solver, road-cut connectivity, and systems evaluation (`energy`, `shelters`, `heat`, `green`, `services`) so they run on any imported city from its stored revision tree and assets, without Valencia-specific files.
- Implement `derivations` and `derived_numbers` (Phase 3 of `docs/design/revision-history.md`) so every evaluated revision (`baseline`, `proposals/<slug>`, or commit hash) has a cached, immutable City Health evaluation keyed by `(tree_hash, recipe, params_hash)`.
- Store each saved proposal commit with both its intervention geometries and its resulting frozen city occupancy snapshot, so any revision can be branched from, started from, compared against `baseline`, and audited later without numbers drifting.
- Compute a physically grounded `0-100` City Health Index across five pillars using weakest-link penalized scoring alongside hard hackathon lock gates.
- Build a City Health Dashboard in `web/` (shadcn/ui inside the `/projects/:id/twin` workspace) showing `Today -> Revision` comparisons, people saved, lock status, pillar scores, data coverage, and receipt chips.

Non-goals:

- Physical hydrodynamic, fire-spread, or seismic-wave CFD simulations. Per the hackathon brief, PangeAI's worst-case hazard zones remain the fixed yardstick so our numbers match what judges re-run with PangeAI tools.
- Live multi-user concurrent branch merges. Branches remain linear with optimistic compare-and-swap (`409` on stale base), as decided in `docs/design/revision-history.md`.
- Replacing Valencia's checked-in `data/numbers.json` submission register. Valencia continues to pass `twin_api.register check` and `twin_api.plan.check`.

Anti-goals (failures even if the code compiles):

- Fabricating or guessing missing layers. If a city lacks `railways`, `num_floors`, or `cooling_degree_days` calibration data, the affected sub-metric must report `available: false` with a reason and exclude itself from the re-normalized pillar score rather than filling in `0` or `100`.
- Letting a high solar or park score hide a collapsed lifeline or flooded population in the headline City Health score.
- Breaking `TWIN_DATA_SOURCE=fixture` mode or bypassing `DataSource` in the API or viewer.

## 3. Constraints

- **Architecture (`AGENTS.md`):** Analysis code lives in `backend/twin_api/` (Python 3.12, standard library for core grid/graph math; `numpy` only where already permitted). The viewer in `web/` (React 19, TypeScript, shadcn/ui, Tailwind v4, TanStack Query) talks only to `/api/v1/...`.
- **Contracts and receipts:** Every API payload has a Pydantic model in `backend/twin_api/` and an example JSON in `contracts/examples/`. Every derived metric lists the `call_id`s (`data/calllog.jsonl` / `receipts` table) and `src_` open-data receipts it depends on.
- **Database changes:** Schema changes go through a new Alembic revision (`0008_revision_derivations`) on top of `0007_revision_history`. Existing projects (including Valencia) are backfilled idempotently via a data migration in `backend/twin_api/data_migrations/`.
- **Repo coordination:** Several active branches edit `web/src/` (`o2-three`, `twin-flight`, `twin-trackpad-orbit`, `film-night`, `twin-city-layer`, `twin-record`). Frontend City Health Dashboard work should live in isolated new files under `web/src/twin/health/` (plus minimal wiring in `Twin.tsx` or `ProjectDataPanel.tsx` coordinated at merge time).
- **Writing style:** No em dash (U+2014), no slogans, factual claims with units and sources in all UI and generated text.

## 4. Decisions and Approaches

Two design choices were settled with Elias on 2026-12-06:

1. **Revision state model (Option A picked over re-simulating from edits on read):**
   Every proposal commit stores both the user/solver interventions (`proposal.interventions` feature layer) and the resulting cell-level occupancy and land-use state (`proposal.state` blob in the commit tree). Starting a branch from `baseline` or from any edited revision starts directly from that commit's saved city state and health. Dragging objects in the 3D Planner still runs fast in-memory delta evaluation for live preview before committing a new state.
   *Alternative rejected:* Storing only edit instructions and re-running the relocation solver on every read, because later solver improvements would silently alter old commits' population maps.

2. **Composite City Health scoring (Option A "Weakest link matters" picked over plain weighted average):**
   The hackathon brief enforces zero-tolerance locks (breaking a lock zeroes the project; one fabricated number zeroes a category). Consistent with that philosophy, the `0-100` City Health Index combines the five physical sub-indices using a bottleneck-penalized formula so a collapse in life safety or road connectivity pulls the overall rating down and cannot be masked by surpluses in solar or green area.
   *Alternative rejected:* A linear weighted average, where `100` in solar and parks could still give a city an `80/100` while hospitals are flooded or roads are cut.

## 5. Design

### 5.1 Universal City State (`backend/twin_api/impact/state.py` + `city_state.py`)

Generalize `CityState` so it builds from two adapters behind one interface:

1. **Revision Tree Adapter (any city in PostGIS):** Reads directly from a commit's `tree_hash`:
   - `grids/grid.hazards` (100 m GeoTIFF: `population`, `built_surface`, `flood_river`, `flood_coast`, `liquefaction`, `landslide`, `wildfire`, `quake_pga`, `hot_days`)
   - `grids/grid.cover` (100 m GeoTIFF: `land_cover:*`, `elevation`, `slope`, `solar_pvout`, `wind_power_100m`, `cooling_degree_days`, `greenness`, `tree_height`, `biomass`, `water_occurrence`)
   - `grids/grid.flood` (50 m GeoTIFF: `flood_river`, `flood_coast`, `elevation`, optional)
   - `grids/grid.building_height` (100 m GeoTIFF, optional)
   - Feature layers in the tree: `osm.buildings` (or `features.buildings`), `features.roads` (or `osm.roads`), `features.railways`, `features.substations`, `features.power_lines`, `osm.amenities` / `services`, `osm.parks`, `osm.trees`
   - Open-Meteo ERA5 and CAMS receipts/numbers (`climate.tmax.p99_c`, `climate.tmax.record_c`, `climate.heatwave_days.per_year`, `air.pm25_exceedance_days`) attached to the revision
   - Optional `blobs/proposal.state` (JSON/compressed per-cell arrays of `res`, `built`, `floor_kept`, `floor_new`, `green`, `biomass`, `use`, `moves`) when evaluating a proposal commit; absent on `baseline`, where state equals Today's grids.
2. **Fixture Adapter (`TWIN_DATA_SOURCE=fixture`):** Preserves Valencia's `plan/cells.csv` and checked-in files so all existing tests, `register check`, and `impact` scenarios remain identical.

Empirical city parameters (no hardcoded Valencia constants):
- **Inside-boundary mask:** Cells where `population` is finite (`not math.isnan`). Edge cells (`inside_share < 0.995`) are detected from boundary geometry overlap when available or raster neighbor boundary checks when no bbox-only grid exists.
- **Density cap:** Computed dynamically per city as the 90th percentile of residents per hectare over today's populated safe interior cells (fallback `250.0` residents/ha only if fewer than 20 safe built interior cells exist, flagged in metadata).
- **Floor area per cell:** Uses `energy.floor_area()` calibrated per city from `building_height_100m` and Overture `num_floors` where present; falls back to `built_surface * max(1.0, height / 3.2)` with explicit fallback note if `num_floors` coverage is below threshold.
- **Design peak cooling temperature:** Uses Open-Meteo ERA5 `climate.tmax.p99_c` (or `record_c` if present) from the revision's open-data numbers, replacing the hardcoded `46.8 C`.

### 5.2 Auto-Utopia Baseline Solver (`backend/twin_api/simulate/utopia.py`)

Any newly imported city can generate a real, reproducible initial utopia branch (`proposals/utopia`) from `baseline` (or from any existing commit) via an asynchronous worker job:

1. **Relocate exposed residents:** Uses `plan.build.serve_order` and `fill_nearest` (farthest exposed cell first) to move residents out of counted worst-case zones (`flood_river`, `flood_coast`, `wildfire`, `landslide`, `liquefaction` where `quake_pga >= 0.1g`) onto safe, already-built, non-green interior cells up to the city's 90th-percentile density cap. If safe built capacity is exhausted, reports exact `unplaced_residents` and the `everyone_stays` / `density_cap` lock status honestly instead of inventing capacity.
2. **Convert freed hazard land:** Exposed residential cells whose residents moved become green/retention uses (`floodable_park`, `tidal_park`, `slope_forest`, `firebreak_orchard`) matching the city's dominant hazard, gaining analog biomass per hectare calibrated from that same city's safe green cells.
3. **Site smart systems:** Places safe ground solar on eligible low-population non-green cells ranked by `solar_pvout`, sites shelters on safe large buildings via greedy safe-street cover (`systems/shelters.py` generalized), and identifies cooling parks on priority heat cells.
4. **Commit frozen state:** Writes `layers/proposal.interventions` (relocation districts, freed-land parks, shelters, solar fields) and `blobs/proposal.state` as a real commit on `proposals/utopia` with full input `receipt_ids`.

### 5.3 Sophisticated City Health Model (`backend/twin_api/health/`)

Evaluates any `tree_hash` against the project's `baseline` `tree_hash` and produces both **Hard Locks** and **Five Physical Sub-Indices (`0-100`)**.

#### Hard Locks (Gate)
1. `everyone_stays`: `round(residents_total) == round(baseline_residents_total)`
2. `no_resident_in_zone`: `0` residents in cells intersecting any counted worst-case zone
3. `built_not_more_exposed`: exposed `built_surface` per counted zone `<= baseline`
4. `density_cap`: `0` receiving cells above the city's empirical density cap
5. `greener_than_today`: `green_area_ha >= baseline_green_area_ha` and `biomass_t >= baseline_biomass_t`

#### Five Sub-Indices (`0-100` each)

1. **Life Safety & Severity-Weighted Exposure (`life_safety`):**
   - Computes severity-weighted exposed population and building floor area:
     - `flood_river`: depth severity factor `min(1.0, 0.25 + 0.5 * depth_m)` (so `>= 1.5 m` carries weight `1.0`, shallow `< 0.5 m` carries `<= 0.5`; defaults to `0.7` if only binary `in_zone` is present).
     - `flood_coast`: depth/zone factor (`1.0` when flooded).
     - `wildfire`, `landslide`, `liquefaction` (`quake_pga >= 0.1g`): class-weighted factor (`0.5` moderate, `1.0` high/interface).
   - Score combines the safe share of severity-weighted population (`70%`) and safe share of severity-weighted building floor area (`30%`), scaled to `0-100`.
   - Key headline deltas vs. `baseline`: `people_saved` (`exposed_baseline - exposed_rev`), `people_saved_pct`, `buildings_protected`, `mean_move_m`, and `unplaced_residents`.

2. **Lifelines & Safe-Street Connectivity (`lifelines`):**
   - Builds the city's walkable/drivable street graph from `features.roads` and cuts edges entering any counted worst-case zone (`25 m` step, `250 m` bridge exception with safe ends, reusing `twin_api.network`).
   - Three components (averaged over available inputs):
     - **Network survival (`40%`):** Share of safe residents belonging to the Largest Connected Component of the surviving road graph (penalizes cities split into disconnected islands).
     - **Critical facilities safe (`30%`):** Share of hospitals, schools, and fire stations (`osm.amenities`) outside every counted worst-case zone.
     - **Safe-street emergency reach (`30%`):** Share of residents within a `500 m` shortest path on surviving safe streets to an unflooded shelter (from `proposal.interventions` or safe public facilities).

3. **Thermodynamic Energy & Grid Resilience (`energy_grid`):**
   - Cooling demand (`kWh/yr` and peak `MW`) from PangeAI `cooling_degree_days` (2041-2060), calibrated `floor_area`, and ERA5 `p99_c` peak temperature (`H * (T_peak - 18) / EER`).
   - Clean supply (`kWh/yr`) from safe rooftop PV (`0.294 * roof_m2 * 0.2 kWp/m2 * solar_pvout * 365.25`) plus safe ground solar fields (`solar_pvout`) and eligible `wind_power_100m`.
   - Components: **Cooling & solar self-sufficiency ratio** (`min(1.0, local_clean_gwh / cooling_demand_gwh)` weighted `60%`, or peak-coverage ratio if annual base is unavailable) and **Grid survival** (`40%`: share of substations and power-line km outside worst-case zones).

4. **Microclimate, Heat Stress & Air Quality (`climate_heat`):**
   - Identifies cooling-priority cells (residents on cells above city median `hot_days` with `greenness` below city median and `tree_height` / tree cover `< 10%`).
   - Components: **Heat-stress immunity** (`50%`: `1 - heat_priority_residents / total_residents`), **Large-park cooling coverage** (`30%`: share of residents within `350 m` of green spaces `>= 10 ha`, Aram et al. 2019), and **Canopy & greenness retention** (`20%`: mean population-weighted NDVI and tree cover vs. baseline). Carries Open-Meteo ERA5 `heatwave_days` and CAMS `pm25_exceedance_days` as contextual indicators.

5. **Livability, Service Equity & Carbon Balance (`livability_carbon`):**
   - Components: **WHO 300 m green-space access** (`30%`), **School (300 m) & primary-care (600 m) safe-street / proximity access** (`30%`), **400 m transit access** (`15%`, skipped cleanly if `railways` is absent), and **Net ecological & construction carbon score** (`25%`: `biomass` Mg C ratio vs. baseline penalized proportionally when new housing floor area adds high embodied CO2 at `335 kg CO2e/m2` per Röck et al. 2020).

#### Weakest-Link Composite Score (`0-100`)

Let $S = \{s_i\}$ be the set of available sub-indices (each in $[0, 100]$, computed only from available metrics; metrics with missing layers are excluded and counted in `data_coverage`). With default domain weights $w_i$ (`life_safety: 0.30`, `lifelines: 0.25`, `energy_grid: 0.15`, `climate_heat: 0.15`, `livability_carbon: 0.15`, re-normalized over available pillars):

$$\bar{s}_w = \sum_i \tilde{w}_i s_i, \qquad s_{\min} = \min_i s_i$$

$$\text{CityHealth} = 0.65 \cdot \bar{s}_w + 0.35 \cdot s_{\min}$$

Why this formula:
- Monotonic and continuous in every improvement (`0-100`).
- A collapsed pillar ($s_{\min} = 10$) with `100` in all other pillars gives `51.0` when it is life_safety, `53.9` when it is lifelines and `59.7` when it is a 0.15 pillar, so surpluses elsewhere cannot hide an unsafe city.
- When all five pillars are healthy (`>= 85`), the city scores cleanly in the `85-100` utopia band.
- If any hackathon hard lock fails, the API also returns `locks_passed: false` and `compliant_score: 0` alongside `raw_health_score` so both compliance and diagnostic progress are visible.

### 5.4 Database & Derivations API (`0008_revision_derivations`)

Add the derivation tables from `docs/design/revision-history.md` Section 10:
- `derivations (project_id, id, kind, tree_hash, commit_hash, recipe, params, params_hash, state, error, created_at, finished_at)` with unique constraint on `(project_id, kind, tree_hash, recipe, params_hash)` for succeeded runs.
- `derived_numbers (project_id, derivation_id, id, entry, call_ids)` where `call_ids` is non-empty for every sourced figure.
- `derivation_outputs (project_id, derivation_id, name, blob_hash)` storing cached JSON health summaries, per-cell suitability surfaces, and city parts.

Endpoints under `/api/v1/projects/{project_id}/`:
- `POST /evaluations` (`{ "ref": "proposals/utopia", "compare_to": "baseline" }`): returns cached derivation immediately if `tree_hash` is already evaluated with the current `recipe`, or enqueues a Procrastinate worker job (`202` with `job_id`).
- `GET /evaluations?ref=...`: returns the latest `CityHealthEvaluation` for a ref/commit, including `overall_score`, `locks`, `headline_impact` (`people_saved`, `buildings_protected`, `roads_connected_pct`, `clean_energy_ratio`, `green_delta_ha`), `pillars` (each with sub-metrics, `baseline` vs `current` values, `data_coverage`, `unavailable_reasons`, and `receipt_ids`), and `compare_to_commit`.
- `POST /proposals/auto`: worker job that runs the universal Auto-Utopia solver on `baseline` (or any source ref) and commits `proposals/utopia` + triggers `evaluate`.
- Extend existing `impact/` endpoints (`/api/v1/projects/{id}/impact/...`) to load `CityState` from `baseline` or `?ref=` via PostGIS so interactive dragging and optimization in the 3D Planner work for every imported city, with an explicit **"Commit to branch"** action (`POST /commits`) that saves `proposal.interventions` + `proposal.state`.

### 5.5 Frontend City Health Dashboard (`web/src/twin/health/`)

Inside `/projects/:id/twin` (as a dedicated `Health` drawer/tab alongside `Data` and `Planner`, plus a compact live HUD chip):
- **Revision & Branch Header:** Dropdown to pick which revision/ref is active (`baseline (Today)` vs `proposals/utopia` vs any user commit), a **"Simulate Utopia"** button if only `baseline` exists, and a **"Branch from here"** button to fork the selected revision's state.
- **City Health Score Card:** Large `0-100` score ring (`raw_health_score`), **Hackathon Locks** pill row (`Everyone stays`, `0 in zones`, `Built <= Today`, `Density cap`, `Greener`), and a prominent **"People Saved"** hero counter (`baseline_exposed -> current_exposed`, `% saved`, `mean relocation distance`).
- **5-Pillar Accordion / Breakdown:** Each pillar (`Life Safety`, `Lifelines`, `Energy & Grid`, `Climate & Heat`, `Livability & Carbon`) shows its `0-100` score bar, weight, data-coverage badge, and expandable real metrics with `Today -> Revision` delta, units, `unavailable` explanation if a source layer is missing, and clickable `call_id` / `src_` receipt chips.
- **3D Scene Integration:** Toggling a pillar or lock highlights affected features/cells (exposed buildings, cut road segments, rescued areas, cooling priority cells) using real evaluation layers rather than decorative overlays.

## 6. Left to the implementation plan

- Exact Alembic migration `0008_revision_derivations` DDL and data migration `d0006` backfilling `baseline` evaluations for already-imported projects (Valencia and any existing test cities).
- Performance benchmarking on large cities (target `< 5 s` for baseline/proposal full road-network + shelter Dijkstra evaluation on worker; `< 300 ms` for Planner drag delta-eval).
- Exact `contracts/examples/health-evaluation.json` and `contracts/examples/auto-utopia-request.json` schemas.
