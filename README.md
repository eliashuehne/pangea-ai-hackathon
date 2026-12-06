<div align="center">

# The Living City

**A plug-and-play urban planning platform for any city, from crisis simulation to a Utopia plan for a safer, more livable city.**

[![Check and deploy](https://github.com/eliashuehne/pangea-ai-hackathon/actions/workflows/deploy.yml/badge.svg)](https://github.com/eliashuehne/pangea-ai-hackathon/actions/workflows/deploy.yml)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-API-009688?logo=fastapi&logoColor=white)
![React & Three.js](https://img.shields.io/badge/React_19-Three.js_R3F-111827?logo=react&logoColor=61DAFB)
![PostGIS](https://img.shields.io/badge/PostgreSQL-PostGIS_17-4169E1?logo=postgresql&logoColor=white)

[Watch Utopia by PangeAI](pangeai-video/out/utopia.mp4) · [Explore the city gallery](https://oracle-arm-vm.tailf637f4.ts.net/) · [Live Valencia twin](https://oracle-arm-vm.tailf637f4.ts.net/projects/valencia/twin) · [Play the jury flight](https://oracle-arm-vm.tailf637f4.ts.net/projects/valencia/twin?autoplay=1&jury=1) · [Local quickstart](#quickstart) · [Exposure by hazard](#today-and-with-the-plan) · [Verify five numbers](#five-numbers-to-check) · [Satellite finds](scripts/bonus/VERIFY.md)

</div>

---

Submission of **Elias Hühne**, **Peter Rohlfs**, and **Johannes Schwab** to PangeAI's *"Utopia vs the Earth"* challenge at the TUM.ai Summit Hackathon in San Francisco (December 2026). [Hackathon brief](https://show.pangeai.com/hackathon-brief/_v6-d8eb67d3/)

## From crisis simulation to a more livable city

The same pipeline builds a digital twin for a city selected by name and country. It imports the city boundary, hazard maps, population and buildings, then uses the available local data to compare planning choices inside that boundary. Valencia is the worked submission. The city gallery lets judges explore other imported cities.

1. **Choose a city.** Open a ready city from the gallery. In a configured team workspace, choose **New project**, select a city and create the project to import its data.
2. **Simulate a crisis.** In the 3D twin, switch on the available worst cases and compare **Today** with **Plan**. Click a verified figure to see the toolkit call behind it.
3. **Explore Utopia.** In the twin menu, choose **Play utopia**. The planner uses the city’s stored revision to find safer housing with spare capacity, turn freed land into parks and identify sites for pocket parks. Its flight compares modeled livability and resilience before and after, including access to parks and services where data is available. The results list missing inputs and residents the draft could not rehouse.

[City gallery](https://oracle-arm-vm.tailf637f4.ts.net/) · [Brussels Utopia flight](https://oracle-arm-vm.tailf637f4.ts.net/projects/brussels/twin?utopia=1) · [Saved Brussels scores, scenes and data limitations](contracts/examples/utopia.json) · [Utopia planner and scoring method](backend/twin_api/utopia/build.py)

## Valencia submission

The primary city is **Valencia, Spain** (boundary ref `e39384d8b7900f24`, 860,025 residents inside the boundary per `check_city` call `9924905561477caa`). Under the plan (v0f, `c473cfccb002d4f1`), 169,936 residents relocate within Valencia. The receiving cells are already built and clear of the counted worst-case zones. The plan houses all 860,025 residents inside the city. The cleared land becomes green space, flood retention parks, and wetlands, with a safe road network using existing safe segments and hardened crossings, all explorable in a multi-city 3D digital twin.

> [!NOTE]
> **How to check the proposal.** The [number register](data/numbers.json) records inputs and computation steps. A site's `verified` flag means a matching toolkit call checked that location. The [system comparison](#city-systems) identifies proposed sites that currently have grid evidence only.
>
> The jury link plays Valencia in three minutes and finishes with all worst cases switched on. The **Flight** button plays the standard tour. The [fixture quickstart](#quickstart) runs the submitted city locally.

## Headline Outcomes

| Dimension | Today | With the Plan | Key Evidence / Scope |
|---|---:|---:|---|
| **Residents in counted hazard zones** | 110,419 to 111,526 | **0** | All 127 housing districts verified by `read_sites` (`c473cfccb002d4f1`) |
| **Built footprint in counted zones** | See the [hazard table](#today-and-with-the-plan) for each footprint | **0 m² in the submitted housing districts** | Flood and wildfire zones overlap. The plan clears 40.35 km² of cells containing 6,428,291 m² of existing footprint. |
| **Green land & biomass carbon** | 6,282.9 ha · 29,228 t | **7,859.9 ha · 31,215 t** | +1,577.0 ha (+25.1 %) · +1,987 t (+6.8 %) · 300 m green access 64.0 % to 71.0 % |
| **Safe road network (*Physarum*)** | Split north/south (51 % / 45 %) | **128.00 km · 99.55 % reached** | 16 crossings, cost ratio 1.245 vs MST, 99.82 % fault-tolerant resident link |
| **Flood infrastructure & early warning** | Unbuffered old Turia bed | **12.95 km² park · 12 bridges** | 18,807,000 m³ modeled floodwater over the park, safe metro control centre, 10 gates, 16 sirens |
| **Clean energy & cooling storage** | Grid supply | **1,246.0 GWh/yr modeled local generation · 5,659 MWh storage** | Solar and one proposed wind turbine cover 30.2 % of modeled annual demand. |
| **Shelters, shade & cool refuges** | Current canopy and walkable streets | **353 planned shelters · 169,573 m of tree rows** | All residents are within a modeled 500 m walk. Opening the proposed cool refuges would put 97.1 % of heat-cell residents within 300 m. |
| **Sentinel-2 bonus model** | Manual survey | **15 aerial-checked finds** | 94.7 % building & 99.1 % liveable precision at confidence >= 0.9 |

<!-- numbers:ignore:begin -->

## Quickstart

Run the full platform (PostgreSQL/PostGIS 17, Alembic + data migrations, FastAPI, Procrastinate worker, and the React + Three.js web app) with Docker Compose:

```sh
docker compose up --build -d --wait
```

Open **[http://localhost:5173](http://localhost:5173)** (the Vite server proxies `/api` to FastAPI).

- **Change port or enable Google Photorealistic 3D Tiles:** Copy [`.env.example`](.env.example) to `.env`. Set `WEB_PORT` if `5173` is busy, and optionally add a free Cesium ion token to `VITE_CESIUM_ION_TOKEN` to unlock the Photoreal 3D Tiles switch (without it, the switch stays hidden and the generated model city runs free with zero API keys).
- **Fixture data source:** Use the checked-in fixtures to replay the submitted Valencia plan and its evidence. City import and Utopia generation use the full PostGIS setup above with a completed city revision. Open the fixture twin at [localhost Valencia twin](http://localhost:5173/projects/valencia/twin):
  ```sh
  TWIN_DATA_SOURCE=fixture docker compose up --build -d --wait
  ```
  Or run FastAPI directly on fixtures:
  ```sh
  TWIN_DATA_SOURCE=fixture uv run --project backend uvicorn twin_api.main:app --app-dir backend
  ```
- **Inspect or stop:** `docker compose ps -a`, `docker compose logs migrate api worker`, or `docker compose down` (preserves volumes).
- **Production deployment:** Pushes to `main` run CI and deploy via [`.github/workflows/deploy.yml`](.github/workflows/deploy.yml). See [docs/DEPLOY.md](docs/DEPLOY.md).

<!-- numbers:ignore:end -->

## What we found in the toolkit data for Valencia, and what we do about it

We checked the toolkit layers against the map of Valencia before building on them, and found three places where they do not match the city. The code is in `backend/twin_api/datacheck/`, the results are in `data/datacheck/valencia.json`, and every number below is in the register under `valencia.datacheck.` or `valencia.plan.`.

![Toolkit river zone, today's Turia channel, port land and the cells where plan v0e put people south of the channel and on port land](docs/datacheck/valencia-data-check.jpg)

Map: `python -m twin_api.datacheck.map` (from `backend/`). Aerial photo PNOA CC BY 4.0 scne.es.

1. **The river model runs the Turia through its old bed.** The river flood zone of the toolkit comes from the JRC global river flood hazard map v2.1 with 90 m cells (`list_layers`, call `e4ed8844b6adfe00`). Since the Plan Sur, completed in 1969, the Turia runs in a man-made channel south of the city, and its old bed is the Jardí del Túria park ([Wikipedia, Turia](https://en.wikipedia.org/wiki/Turia_(river)); [Wikipedia, Turia Garden](https://en.wikipedia.org/wiki/Turia_Garden)). The model floods the old bed already in its 1-in-10-year event: on the Pont de les Arts the water reaches 8.41 m, at the Pont de l'Exposició 9.46 m (`read_sites`, calls `2e67f4daf1d2c9e0` and `fdf69a52b75964bb`). Of the 83,230 residents in the river zone, 56,149 (67.5 %) live in the old bed and its mouth, more than 700 m from today's channel, and 36,910 of them on cells that the model floods in the 1-in-10-year event. A further 5,554 live in the port area at the old mouth and 5,115 on the beach strip of Cabanyal and Malva-rosa, where no river runs. Of the 169,936 residents who move in the plan, 91,266 move only because their cell in the old bed touches the river zone.
2. **The river model leaves out small catchments.** The layer computes catchments of 500 km² and more (`rule_source` of `flood_river` in `list_layers`). The Rambla del Poyo drains 422.3 km² into the Albufera, south of today's Turia channel; the figure is attributed to CEDEX, and the text of the same page gives 479 km², which is also below the threshold ([Hispanopedia, Rambla del Poyo](https://es.hispanopedia.com/wiki/Rambla_del_Poyo)). In the flood of October 2024 the Poyo overflowed and flooded La Torre, a district of Valencia south of the channel, and the Policía Local closed the access to it ([Última Hora, October 2024](https://www.ultimahora.es/sucesos/ultimas/2024/10/30/2267343/valencia-todas-noticias-sobre-dana.html)). Maldita lists La Torre among the places the Poyo flood reached ([Maldita, November 2024](https://maldita.es/malditateexplica/20241108/cronologia-avisos-rio-magro-rambla-poyo/)). The toolkit puts La Torre in no zone. The previous version of the plan, v0e, moved 6,964 residents into La Torre and Sociópolis, onto cells where 1,781 live today, and 546 near Faitanar and 962 into Pinedo, all south of the channel.
3. **The receiving rule took port land.** Plan v0e moved residents onto every safe cell that GHSL and WorldCover show as built, and that includes the port. On the PNOA aerial photo these cells are container terminals, a car terminal, a tank farm and quays. Our first rule for the port, east of `0.329° W` and south of `39.452° N`, finds 20,651 v0e residents there. On the photo that rule misses terminal and rail-yard land west of it and quays north of it, so we traced the port polygon by hand on the photo (`data/city/valencia/ortho/city.jpg`) along the landward edge of the terminals, the tank farm, the rail yard and the quays, leaving out the housing of Natzaret; its corners are in `plan/plan_meta.json`. Inside the polygon, plan v0e placed 26,185 residents on 128 cells. The toolkit's building export carries no use class for the buildings in the port (`export_features`, call `874da00d7ff2cea7`), so the polygon cannot be derived from it.

**What we do about it.** The scored numbers keep the toolkit's zones, because the judging recomputes them with the toolkit layers: the table below, `plan/verification.json` and the register count the zones as the toolkit draws them. The plan goes further with two rules of its own (plan v0f, rules in `plan/plan_meta.json`):

- Nobody moves onto a cell south of today's Turia channel (OSM way Riu Túria, `export_features` call `9800863458d2fb85`), where the Poyo flood came in 2024.
- Nobody moves onto port land, a polygon traced on the aerial photo (`backend/twin_api/datacheck/geo.py`).

Plan v0f places the 34,657 residents that v0e put there on other safe built cells; 0 move south of the channel or onto port land. The density cap stays at 313.5 residents per hectare, because the remaining receiving cells have room for 304,280 residents under it, more than the 169,936 who move. The freed cells in the old bed become green land joined to the Jardí del Túria (new use "floodable river park" in `plan/freed_land.geojson`). The two rules lengthen the moves, because the villages in the south can no longer move to cells south of the channel: the mean move grows from 1,798 m in v0e to 2,359 m in v0f, the longest from 16,479 m to 19,420 m, and 9,316 residents move 10 km or more (`plan/limits.json`).

## Today and with the plan

The plan (v0f) is saved as one shapes ref, `c473cfccb002d4f1` (`plan/verification.json`). The declared `residents` of all 127 housing polygons add up to 860,025, matching the city's population today so everyone stays in Valencia.

The table below reports residents and built footprint (as GHSL measures it) in each counted zone of the brief. Today's values come from `check_city` for the worst cases of the brief (call `9924905561477caa`). For the plan, residents in a zone equal the declared residents of each housing polygon multiplied by that polygon's zone share from `read_sites`, summed across all 127 polygons (`plan/verification.json`), with built area counted the same way. The toolkit counts heat citywide, so all 860,025 residents remain exposed in both scenarios. The shade and cooling results below measure the response. For the 475-year earthquake, the toolkit compares cities through liquefaction. Valencia's modeled peak shaking reaches 0.0853 g, below the 0.1 g threshold used with ground susceptibility. [Toolkit layer definitions](data/layers.json) · [Plan checks](plan/limits.json)

<!-- numbers:table:begin -->
| Hazard (worst case of the brief) | Residents in the zone today | Residents in the zone with the plan | Built area in the zone today (m²) | Built area in the zone with the plan (m²) |
|---|---:|---:|---:|---:|
| River flood, 1-in-500-year flood | 83,230 | 0 | 2,892,620 | 0 |
| Coastal flood, 1-in-1000-year storm tide on the sea level of 2100 | 13,808 | 0 | 1,223,483 | 0 |
| Wildfire, wildland-urban interface or burnt 2017 to 2024 | 33,610 | 0 | 2,638,523 | 0 |
| Liquefaction | 0 | 0 | 0 | 0 |
| Landslide | 0 | 0 | 0 | 0 |
<!-- numbers:table:end -->

*Generated from [`data/numbers.json`](data/numbers.json) via `uv run python -m twin_api.register readme` (from `backend/`).*

Between 110,419 and 111,526 residents live in at least one counted zone of the brief today, about 111,000 (`twin_api.grid` on the 100 m grid of call `6b9539797ece4388`; bounds differ because hazard zones overlap within cells). Valencia holds 18,329,360 m² of built surface on that same grid.

## Plan submission

The whole housing plan is saved with `save_shapes` as one shapes ref, `c473cfccb002d4f1`, built by calls `ea8614806adf4c12`, `5200f1631c041a38`, and `84855dc07cd99dcc` (`plan/verification.json`). Every housing polygon carries `residents` and `built_m2` (footprint, as GHSL measures it). The GeoJSON of those shapes is [`plan/districts.geojson`](plan/districts.geojson) (`plan/districts_saved.geojson` holds them exactly as sent with `save_shapes`); [`backend/twin_api/plan/verify.py`](backend/twin_api/plan/verify.py) confirms that the saved features match it, with declared `residents` totaling 860,025.

A second check needs no toolkit: `uv run python -m twin_api.plan.check` (from `backend/`) recomputes the plan from the district polygons back to the 100 m grid exports in `data/raw/` (`6b9539797ece4388` for population, built surface, and zone bands; `b208de52e1b9ee72` for the finer flood and elevation grid). It confirms the total population, that no housing cell lies in a counted zone of the brief or on the city edge, and that no cell belongs to two districts.

## Five numbers to check

Each command prints the logged toolkit call, its arguments, and the value at the field path (`uv run python -m twin_api.register show <id>` from `backend/`):

| Number | Register id | Receipt | Field path |
|---|---|---|---|
| 860,025 residents | `valencia.city.population.residents` | `check_city` `9924905561477caa` | `payload.population_2025` |
| 83,230 residents in the river flood zone today | `valencia.today.flood_river.residents_in_zone` | `check_city` `9924905561477caa` | `payload.hazards[layer=flood_river].residents_in_zone` |
| 0 residents in the river flood zone with the plan | `valencia.plan.flood_river.residents_in_zone` | `read_sites` on shapes `c473cfccb002d4f1`, calls in `plan/verification.json` | `payload.sites\|sumprod:residents*exposure.flood_river.zone_share` |
| 3.01 m flood depth in the old Turia bed | `valencia.today.ciutat_arts.flood_river_depth_m` | `read_sites` `ef05635ff47b6ea2` | `payload.sites[id=old_turia_ciutat_arts].values.flood_river.value` |
| 139.5 km² inside the boundary | `valencia.city.boundary.area_km2` | `find_place` `6d3ee25abd3381f0` | `payload.candidates[ref=e39384d8b7900f24].area_km2` |

### The city today

- **Old Turia riverbed in the flood zone:** Beside the Ciutat de les Arts i les Ciències, the 1-in-500-year river flood stands 3.01 m deep (`read_sites`, call `ef05635ff47b6ea2`).
- **Severed street network:** Closing every street segment that crosses a 100 m cell mostly inside a counted zone of the brief splits today's network along the old riverbed. The north half holds 355,624 of 696,433 residents on safe cells (51 %); the south half holds 312,692 (45 %), keeping short bridge links across zones and omitting footpaths (`twin_api.network`).
- **Existing safe density:** Built cells outside every counted zone hold 145 residents per hectare today, rising to 179 per hectare once all residents live on them (`twin_api.network`).
- **Recent flood reality:** In October 2024, flooding destroyed Metrovalencia's València Sud control room ([Valencia Plaza, November 2024](https://valenciaplaza.com/valenciaplaza/fgv-trabaja-en-replicar-un-puesto-de-mando-mientras-reconstruye-el-arrasado-por-la-dana)). Rebuilding the València Sud site (control room, workshops, offices) costs 34 million euros ([Valencia Plaza, March 2025](https://valenciaplaza.com/valenciaplaza/comarca-y-empresa/la-generalitat-destina-34-millones-de-euros-a-reconstruir-el-puesto-de-mando-y-talleres-de-valencia-sud)).
- **Baseline green stock:** Today the city holds 6,283 ha of green land, and its above-ground biomass stores 29,228 t of carbon (`check_city`, call `9924905561477caa`; also confirmed via `read_sites` call `f6678848560ef8f5` as `valencia.today.biomass.total_mgc`).

## Housing plan

[`plan/`](plan/) stores the complete housing plan (v0f) in GeoJSON and CSV: 127 housing districts with declared residents, built area, `read_sites` receipts, freed land, inter-block moves, and three implementation phases. The allocation rules live in [`plan/plan_meta.json`](plan/plan_meta.json): every resident in a cell touching a counted zone of the brief moves; residents relocate only onto safe, already-built, non-green cells; and plan v0f adds no receiving cell south of today's Turia channel or on port land (1,920 of the 3,731 remaining eligible cells receive residents).

- **Zero hazard exposure:** All 127 housing districts hold 860,025 declared residents with 0 residents inside any counted zone of the brief.
- **Relocation distances:** 169,936 residents move (163,279 from hazard-touching cells and 6,657 from safe cells straddling the city boundary, so no housing polygon extends outside Valencia). The mean move is 2,359 m and the longest is 19,420 m, from the south of the city. For 1,696 residents the nearest safe built cell inside the boundary is `10` to `15 km` away, and for 7,098 residents it exceeds `15 km` (because plan v0f takes no cell south of the Turia channel).
- **Density cap:** Receiving cells are capped at 313.5 residents per hectare (the 90th percentile of Valencia's populated interior cells today), with room for 304,280 residents under it. No receiving cell exceeds this cap; 924 safe cells that already exceed it today keep their residents and take nobody new.
- **Freed land:** The cleared footprint covers 40.35 km² (counting whole freed 100 m cells, compared with 3,768.1 ha clipped to the boundary in the green balance) and currently holds 6,428,291 m² of built footprint.
- **Phased rollout (`twin_api.plan.phases`):** Phase 1 clears 1-in-10-year river flood cells (82,881 residents, mean move 2,130 m); Phase 2 clears 1-in-100-year cells (24,564 residents, mean move 1,860 m); Phase 3 clears remaining 1-in-500-year, coastal, wildfire, and boundary cells (62,491 residents, mean move 2,850 m).

All plan numbers sit under `valencia.plan.` and `valencia.plan_phases.` in the register (`twin_api.plan.numbers`).

## Adaptive street network (*Physarum*)

The project takes its name from the 2010 experiment in which *Physarum polycephalum* connected oat flakes arranged like Tokyo's rail towns into a fault-tolerant network (Tero et al., [Science, 2010](https://doi.org/10.1126/science.1177894)). [`backend/twin_api/network_growth.py`](backend/twin_api/network_growth.py) applies that adaptive Hagen-Poiseuille flow rule to Valencia's street graph, treating plan districts as food sources and penalizing crossings of counted hazard zones. Full model, receipts, and reproduction commands: [`network/growth/README.md`](network/growth/README.md).

![Four stages of the Physarum adaptive road network growth on Valencia](network/growth/panels.svg)

- **Network geometry & efficiency:** The grown network spans 128.00 km, only 39.8 % of the length of the Stage 1 all-shortest-paths graph (88.5 % of its length runs along Stage 1 links) and a cost ratio of 1.245 against the minimum spanning tree connecting all districts (`valencia.growth.grown.*`).
- **Reach & crossings:** It connects 99.55 % of the plan's residents across 16 zone crossings (6 across the old Turia riverbed, 3 river channel, 2 shallow river, 3 coast, 2 wildfire) plus 2 safe regional links leaving the boundary, with a mean resident-weighted trip length of 5,325 m.
- **Fault tolerance:** Under any single tube failure, 73.0 % of failures leave all districts connected, and on average 99.82 % of connected residents stay linked.
- **Worst-case strike simulation (`network/growth/strike/`):** Growing first on all roads and then cutting every road inside counted zones (except Stage 1 crossings) tests post-disaster adaptation.

![Earlier housing plan: cost, transport efficiency and fault tolerance across Physarum flow parameters](network/growth/sweep.svg)

## Utopia flood infrastructure

Beyond relocating homes out of harm's way, [`features/`](features/) (`backend/twin_api/features/build.py`, served as `features.utopia`, full spec in [`features/README.md`](features/README.md)) places four resilience systems directly from toolkit depths and elevations:

- **Three-stage Turia Flood Park:** Uses freed river-zone land across 1-in-10, 1-in-100, and 1-in-500 flood stages (`9b37dae76d588e01`), covering 12.95 km² with 18,807,000 m³ of modeled water over its footprint in a 1-in-500-year flood (including 1.08 km² and 4,856,000 m³ in the old Turia bed at 4.49 m mean depth).
- **12 pier-free elevated bridges:** Each river crossing from the network model (including 6 over the old riverbed) receives a bridge soffit 0.6 m above the higher of the 1-in-500 river water surface and coastal storm tide level, spanning the flow without piers per Spanish hydraulic code.
- **Resilient Metro Control Centre & tunnel gates:** Places backup control centre `MC-01` on safe built ground 1,678 m from river/coastal zones, 144 m from rail, and 370 m from substation `ST Parque Central` (`155a288d6e32dd58`), paired with 10 flood gates at rail tunnel portals near the river zone.
- **Early warning network:** Places 2 river gauges (Turia and Barranc de Carraixet) and 16 sirens across the bridges and flood-park sectors.

## City systems

The [energy, transport, shade and shelter modules](backend/twin_api/systems/) publish their sites in [systems/sites.geojson](systems/sites.geojson). Each feature identifies its source calls and whether its site has a matching toolkit check. The coverage figures include proposed sites. Inspect the checks with `python -m twin_api.systems.receipts audit` from `backend/`.

| System | Sites that passed | Other sites | Rebuild module |
|---|---|---|---|
| **Power** | 58 new sites with matching location checks, including rooftop solar, ground solar and replacement substations | The proposed wind turbine passed the grid siting rules and awaits a site receipt. | `twin_api.systems.energy` |
| **Transit** | 573 demand points and 132 crossing candidates (`valencia.transit.demand_points.verified_count`, `.crossings.verified_count`) | Passing checks and discrepancies in [`systems/receipts.json`](systems/receipts.json) | `twin_api.systems.transit` |
| **Shade** | 44 heat spots and their tree rows, plus all 8 wetlands | Two heat spots and their corresponding tree rows have grid evidence only. | `twin_api.systems.shade` |
| **Shelters & Cool Refuges** | 285 of 353 planned emergency shelters have matching site receipts | The remaining shelter locations and the additional proposed cool-refuge buildings have grid evidence. | `twin_api.systems.shelters` · `cool_refuges` |

### Power for cooling demand (`valencia.energy.*`)

- **Demand & peak storage:** Sized for Valencia airport's 46.8 °C record peak and 1,816 cooling degree days in `2041-2060` (SSP5-8.5, 90th percentile, `e53002a64899f76c`). Cooling 86.63 km² of post-plan floor area requires 1,489.7 GWh/yr (`4,125.1 GWh/yr` total demand at 2020 per-capita baseline use; peak 1,851.1 MW, cooling 1,414.8 MW). A 1,414.8 MW / 5,659 MWh battery covers 4 hours of post-sunset cooling peak.
- **Clean local generation.** Solar siting uses `solar_pvout`. Rooftop PV on 33,087 buildings contributes 1,234.4 GWh/yr. Ground PV contributes 4.14 GWh/yr after excluding sites rejected by the toolkit boundary check (`41d804a037997991`). The wind atlas and the v0f housing geometry identify one proposed turbine, WT-01. Its grid and setback checks are recorded in [the energy model](systems/energy_meta.json). With that proposal, modeled local generation is 1,246.0 GWh/yr, or 30.2 % of annual demand. The grid must supply the balance and carry the full coincident peak of 1,851.1 MW.
- **Grid hardening:** 6 of 18 substations standing in counted zones get safe replacement sites; 80 of 117 power lines (38.76 km in zones) carry hardening actions.

### Transit & crossings (`valencia.transit.*`, [`systems/transit.md`](systems/transit.md))

- **Connectivity across the cut:** Cutting zone-crossing roads leaves 441,201 plan residents north of the old riverbed, 375,891 south, and 42,933 outside both halves, pooled into 637 demand points. Hardening any 1 of the 14 north-south road crossing candidates (or 4 rail candidates) reconnects 817,092 residents (0.9501 of the city). Top-ranked Pont de les Flors (`X-road-a301db3c`) links 31,901 residents across 410 m of zone up to 8.03 m deep.
- **Rapid transit proximity:** Residents within `400 m` of a metro or tram line rise from 0.5881 today to 0.633 with the plan (0.6919 to 0.7297 including standard-gauge rail).

### Shade & urban cooling (`valencia.shade.*`)

- **Heat exposure.** The climate model uses 27.8 km cells. For street-level siting the model selects 1,171 densely built cells with sparse canopy and 301,624 plan residents. It groups nearby cells into 46 heat spots.
- **Tree rows and wetlands.** Planting 169,573 m of tree rows adds 1,687,880 m² of modeled canopy. The number of residents meeting the shade threshold rises from 127,545 to 278,554. Wetland SH-W-06-09 uses 115,001 m² of freed flood-zone land, lies 77 m from heat cells and serves 22,643 nearby residents.

### Shelters & cool refuges (`valencia.shelters.*`, `valencia.cool_refuges.*`, [`systems/shelters.md`](systems/shelters.md), [`systems/cool_refuges.md`](systems/cool_refuges.md))

- **Emergency shelters.** The model places 353 shelters and routes all 860,025 residents to one within 500 m on foot over safe streets. The mean modeled walk is 250 m. For 285 sites, the coordinates also match a `read_sites` receipt in [the shelter evidence](systems/shelter_receipts.json). Existing buildings near the sites supply 90.5 % of the required floor area.
- **Park evacuation and cool refuges.** There are mapped exits from 170 river-zone parks. Within the identified heat cells, 135 existing shelter buildings would put 140,451 residents within 300 m on foot. Opening 171 additional proposed buildings would increase coverage to 285,774 of 294,441 heat-cell residents, from 47.7 % to 97.1 %. Availability for use as a cool refuge is an assumption. [Cooling-refuge model](systems/cool_refuges.md)

### Green balance & access (`valencia.green.*`, `valencia.green_access.*`)

| Metric | Today | With the Plan | Register IDs |
|---|---:|---:|---|
| Green land (ha) | 6,282.9 | 7,859.9 | `city_green_area.today_ha`, `.plan_ha` |
| City green share (%) | 45.03 | 56.33 | `city_green_area.today_share_pct`, `.plan_share_pct` |
| Above-ground biomass carbon (t) | 29,228 | 31,215 | `city_biomass.today_mgc`, `.plan_mgc` |
| Mean greenness (MODIS NDVI) | 0.2214 | 0.2361 | `city_ndvi.today_mean`, `.plan_mean` |
| Residents within 300 m of >=1 ha green space (%) | 64.0 | 71.0 | `valencia.green_access.*.share_within_300m_pct` |

Inside the exact boundary, freed land covers 3,768.1 ha (1,484.8 ha built today, 1,813.9 ha already green, 208.4 ha water kept, 168.8 ha coastal dunes kept, and 1,577.0 ha newly greened). New green uses take the median biomass carbon of matching Valencian analogs (from 0.785 t/ha for city parks to 11.438 t/ha for tree stands). Even in a worst case where every receiving cell lost 100 % of its existing green cover (mean share 0.095), Valencia still gains 1,297.2 ha of green land and finishes at 29,595 t of biomass carbon. Straight-line access within 300 m of a >= 1 ha green space rises from 550,647 to 610,986 residents (+60,339).

## 3D Digital Twin and Impact Planner

Open the **[hosted Valencia twin](https://oracle-arm-vm.tailf637f4.ts.net/projects/valencia/twin)** and select **Flight** for the guided flythrough, use the hazard buttons to inspect each worst case, switch from **Today** to **Plan**, and click any number in the comparison to inspect its receipt. For the full judging view, open **Layers and data** and enable **All worst cases**.

- **Generated model city & real-world enrichment:** The React Three Fiber scene ([`web/src/twin/`](web/src/twin/), design spec in [`docs/twin-design.md`](docs/twin-design.md)) renders PBR buildings (with Spanish Catastro floor/height data where available), OSM roads, trees, sky/sun/night street lamps, SSAO, bloom, flood-water shaders, E1 worst-case overlays, and GPU-instanced CC0 vehicles and pedestrians (`tevy.dev`, pinned in `web/public/agents/`). Optional switches expose Google Photorealistic 3D Tiles (via `VITE_CESIUM_ION_TOKEN`), PNOA 25 cm orthophotos, and PNOA-LiDAR 3D Tiles ([`docs/valencia-lidar.md`](docs/valencia-lidar.md)).
- **Interactive City Impact Planner ([`docs/impact-model.md`](docs/impact-model.md)):** Place, move, convert, or remove parks, housing districts, shelters, solar fields, and wetlands directly in 3D. [`backend/twin_api/impact/`](backend/twin_api/impact/) evaluates 20+ parameters under the brief's locks and runs deterministic spatial suitability optimization.
- **Git-style revision history ([`docs/design/revision-history.md`](docs/design/revision-history.md)):** PostGIS stores content-addressed feature versions and Merkle bucket trees (`baseline`, `proposals/<slug>`, immutable tags) so diffs and evaluations pin to exact states and receipts.
- **Multi-city ingestion & Save the City:** The same pipeline and 3D viewer run on additional cities including **Karachi** (21,463,249 residents; 7,033,759+ in counted zones today; 8,062,279 moved by the automated rule at 621.7 residents/ha, surfacing 75,638 unaccommodated residents), **New York**, and **San Francisco**, with automated multi-city planning orchestration in [`backend/twin_api/save_city/`](backend/twin_api/save_city/).

```mermaid
flowchart LR
    PangeAI["PangeAI MCP Server"] --> Worker["Procrastinate Worker<br/>Ingest · Open Data · Analyze"]
    OpenData["Open Data Gaps<br/>OSM · Catastro · PNOA · Open-Meteo"] --> Worker
    Worker -->|"Commits, trees, blobs & receipts"| DB["PostgreSQL + PostGIS<br/>Revision History & Storage"]
    DB -->|"One DataSource interface"| API["FastAPI<br/>/api/v1/projects/..."]
    Fixtures["Checked-in Fixtures<br/>data/ · plan/ · systems/"] -.->|"TWIN_DATA_SOURCE=fixture"| API
    API -->|"Layers, 3D parts, Impact & Numbers"| Web["React 19 + Three.js R3F<br/>3D Twin & Impact Planner"]
```

## Bonus satellite model

[`scripts/bonus/`](scripts/bonus/README.md) trains a two-stage `HistGradientBoostingClassifier` that reads **only** a 10 m Sentinel-2 true-color scene of Valencia (8 September 2026) and outputs high-confidence finds inside the counted worst-case zones. Training labels come from Overture footprints, WorldCover 2021, and GHSL, evaluated with five-fold spatial cross-validation on `640 m` blocks so no find is predicted by a model that saw its own block.

![Overview of the 15 aerial-verified Sentinel-2 bonus finds in Valencia hazard zones](data/bonus/valencia/finds/overview.jpg)

- **Held-out precision (confidence >= 0.9):** 94.7 % for buildings, 91.2 % for park vegetation (trees or grass), and 99.1 % for liveable areas (`data/bonus/valencia/metrics.json`).
- **Counted & audited finds:** 15 finds (8 parks, 5 liveable areas, 2 buildings) in [`data/bonus/valencia/finds.geojson`](data/bonus/valencia/finds.geojson), each confirmed inside its claimed zone and boundary by `read_sites` (calls `b9b210ba610e0c56` and `2893bcc999c38f6f`) and inspected on 25 cm PNOA aerial photos ([`scripts/bonus/VERIFY.md`](scripts/bonus/VERIFY.md); 5 unconfirmed candidates were removed).
- **Post-flood change detection:** Comparing eight cloud-free Sentinel-2 scenes from September 2024 (before the October 2024 flood) to November 2026 flags unmapped post-flood structures inside hazard zones (`F04`, `N01` in `data/bonus/valencia/new_finds.geojson`).

## Utopia by PangeAI

[Watch the one-minute film](pangeai-video/out/utopia.mp4) or [download the Utopia logo](pangeai-video/utopia-logo.png). Utopia uses a mycelium-inspired street network to connect neighborhoods. The Valencia twin simulates river and coastal floods, maps wildfire exposure, and lets planners explore where to build homes and where residents could relocate. The closing maps show Venice, San Francisco, and New York.

The footage was captured from the digital twin with the [film recorder](scripts/record/README.md) and edited with PangeAI Demoreel. The opening storm sound was synthesized for the film. The city search introduces “You Were Right” by Off Beat, licensed through PangeAI’s [Demoreel music library](https://github.com/PangeAI-Inc/demoreel#license).

## Verification, receipts, and limits

### Number register & jury audit

- **Call log (`data/calllog.jsonl`):** Every PangeAI toolkit call (`find_place`, `list_layers`, `check_city`, `read_sites`, `export_grid`, `export_features`, `find_scenes`, `save_shapes`) is logged with arguments, `call_id`, `data_version`, and raw downloads in `data/raw/`. The deployed import stores open-data receipts with `src_...` identifiers in PostGIS.
- **Number register ([`data/numbers.json`](data/numbers.json)):** Built from [`data/numbers.d/`](data/numbers.d/README.md) via `twin_api.register build`. `twin_api.register check` enforces that every prose number in this README matches a verified register entry.
- **Jury dry-run (`twin_api.jury`):** Replay a strict sample from the register (from `backend/`) with:
  ```sh
  uv run python -m twin_api.jury --sample 5 --seed 20261206 --strict
  ```
  For every entry, use `uv run python -m twin_api.jury --all --fresh --strict`. The sample draws five entries per category. Script results are rebuilt in isolated copies of the repo. External assumptions link to their sources for inspection.

### Limits of the data

- **River flood and the Turia diversion:** The JRC global river flood layer (`90 m` cells, 1979 to 2016 baseline) routes floodwater through the old Turia riverbed (3.01 m deep beside Ciutat de les Arts i les Ciències). After the 1957 flood, Valencia diverted the river south via Plan Sur (completed 1969 to 1973; [1957 Valencia flood](https://en.wikipedia.org/wiki/1957_Valencia_flood), [Turia](https://en.wikipedia.org/wiki/Turia_(river))). The global model omits this diversion; we keep the toolkit's zone because judging counts with it.
- **Small river catchments:** `flood_river` excludes catchments under `500 km²` (`list_layers`). Consequently, València Sud (where the October 2024 ravine flood destroyed the metro control room) shows depth 0 for 1-in-100 and 1-in-500 floods (`155a288d6e32dd58`).
- **Heat & cooling resolution:** `hot_days` and `cooling_degree_days` (2041 to 2060, SSP5-8.5) have 27.8 km cells (`valencia.limits.*.grain_km`), and `street_heat` is not yet available in the toolkit.
- **Coastal flood without defences:** Uses 1.52 m (1.09 m sea-level rise by 2100 at SSP5-8.5 83rd percentile + 0.43 m 1-in-1000 storm tide) on a 30 m elevation model without coastal defences.
- **Soil carbon & building heights:** `soil_carbon` is unavailable in the toolkit (green balance counts green area and 2010 above-ground biomass only); footprint heights are sparse outside the US, supplemented by GHSL 2018 (`100 m`) and Spanish Catastro data.
- **Liquefaction and landslide.** The toolkit requires high susceptibility and at least 0.1 g peak ground acceleration for its liquefaction zone. Valencia peaks at 0.085 g. The 100 m cells without a liquefaction value hold 21,453 residents today and 3,986 after the plan. No one moves into those cells. The [plan limits](plan/limits.json) define these cell totals.
- **Edge streets & data version:** The toolkit road export stops at the city boundary; exclaves and edge corners rely on neighboring municipal roads and are tracked separately in [`network/growth/README.md`](network/growth/README.md). All Valencia toolkit answers use data version `2026-12-02b`.

<!-- numbers:ignore:begin -->

## Documentation & repository layout

Start at **[docs/README.md](docs/README.md)** for the full Diátaxis documentation index.

| Guide / Document | Purpose |
|---|---|
| [ARCHITECTURE.md](ARCHITECTURE.md) | System stack, container boundaries, DataSource contract, and team interfaces |
| [docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md) | Plain-language overview and visual diagrams of the platform |
| [docs/API.md](docs/API.md) | REST endpoints, example payloads (`contracts/examples/`), and DataSource modes |
| [docs/twin-design.md](docs/twin-design.md) | 3D twin visual design rules (W3 model city, O2 bar, E1 hazard language, film rules) |
| [docs/project-workflow.md](docs/project-workflow.md) | End-to-end ingestion: PangeAI MCP -> open data adapters -> 3D city -> analysis |
| [docs/impact-model.md](docs/impact-model.md) | City Impact Model: interactive evaluation, hard locks, scoring, and optimizer |
| [docs/design/revision-history.md](docs/design/revision-history.md) | Git-style content-addressed geodata history in PostGIS |
| [docs/valencia-lidar.md](docs/valencia-lidar.md) | Manual CNIG PNOA-LiDAR LAZ ingestion into 3D Tiles |
| [docs/DEPLOY.md](docs/DEPLOY.md) | CI/CD pipeline, Oracle ARM deployment, judge vs. team listeners, migrations, and backups |
| [docs/decisions.md](docs/decisions.md) | Architectural decision log |

<details>
<summary><strong>Repository directory map</strong></summary>

```text
backend/               FastAPI API, Procrastinate worker, Alembic, and analysis modules (twin_api/)
web/                   React 19 + TypeScript + Vite + shadcn/ui + Three.js R3F 3D twin
contracts/             Typed JSON API payload examples synced with Pydantic models
data/                  Toolkit call log (calllog.jsonl), raw exports, catalog, and number register (numbers.json)
plan/                  Valencia (& Karachi) housing plans, freed land, moves, phases, and green access
network/               Stage 1 safe road network and Stage 2 Physarum adaptive network (growth/)
features/              Utopia flood park, 12 elevated bridges, metro control/gates, and early warning
systems/               Energy, transit, shade, shelters, cool refuges, and merged systems/sites.geojson
scripts/               Call-log hook, catalog builder, deterministic film recorder (record/), bonus model (bonus/)
docs/                  Architecture, workflows, API reference, twin design rules, impact model, and deploy runbooks
```

</details>

## Development & checks

Run the full verification checks from the repository root before pushing:

```sh
# Backend layout guardrails, twin-design guardrails, number register checks, and unit/API tests
uv run --project backend --locked pytest backend/tests

# Verify README numbers & register receipts directly (from backend/)
cd backend && uv run python -m twin_api.register check

# Frontend typecheck and production bundle
npm --prefix web ci
npm --prefix web run build
```

## Team & data attribution

Built by **Elias Hühne**, **Peter Rohlfs**, and **Johannes Schwab** for the TUM.ai Summit Hackathon (December 2026).

- **Earth & hazard data:** PangeAI toolkit (`2026-12-02b`), JRC Global River Flood Hazard, GHSL, ESA WorldCover 2021, Global Solar Atlas, Global Wind Atlas, Copernicus Sentinel-2.
- **Open spatial & climate data:** OpenStreetMap contributors (ODbL 1.0), Dirección General del Catastro (INSPIRE), Instituto Geográfico Nacional / PNOA 25 cm orthophotos & LiDAR (CC BY 4.0 scne.es), Open-Meteo ERA5 & CAMS (CC BY 4.0).
- **3D assets:** `tevy.dev` CC0 vehicle & pedestrian models (`web/public/agents/`).

<!-- numbers:ignore:end -->
