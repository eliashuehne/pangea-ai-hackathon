# Valencia: The Living City

Submission of team Elias Hühne, Peter Rohlfs and Johannes Schwab to PangeAI's challenge "Utopia vs the Earth" at the TUM.ai Summit hackathon in San Francisco, December 2026. Brief: https://show.pangeai.com/hackathon-brief/_v6-d8eb67d3/

The city is Valencia, Spain: boundary ref `e39384d8b7900f24`, 860,025 residents inside the boundary (`check_city`, call `9924905561477caa`). The plan moves every resident out of the counted hazard zones into safe parts of the same city that are already built on. The population of the city stays the same. The cleared land becomes green land. The street network uses safe road segments and identifies crossings that need to be hardened.

[Open the Valencia twin](https://oracle-arm-vm.tailf637f4.ts.net/projects/valencia/twin) · [Compare exposure today and with the plan](#today-and-with-the-plan) · [Check the satellite finds](scripts/bonus/VERIFY.md)

The [fixture-mode instructions](#run-valencia-from-fixtures) also run the twin from the files in this repo without a toolkit login.

## What we found in the toolkit data for Valencia, and what we do about it

We checked the toolkit layers against the map of Valencia before building on them, and found three places where they do not match the city. The code is in `backend/twin_api/datacheck/`, the results are in `data/datacheck/valencia.json`, and every number below is in the register under `valencia.datacheck.` or `valencia.plan.`.

![Toolkit river zone, today's Turia channel, port land and the cells where plan v0e put people south of the channel and on port land](docs/datacheck/valencia-data-check.jpg)

Map: `python -m twin_api.datacheck.map` (from `backend/`). Aerial photo PNOA CC BY 4.0 scne.es.

**1. The river model runs the Turia through its old bed.** The river flood zone of the toolkit comes from the JRC global river flood hazard map v2.1 with 90 m cells (`list_layers`, call `e4ed8844b6adfe00`). Since the Plan Sur, completed in 1969, the Turia runs in a man-made channel south of the city, and its old bed is the Jardí del Túria park ([Wikipedia, Turia](https://en.wikipedia.org/wiki/Turia_(river)); [Wikipedia, Turia Garden](https://en.wikipedia.org/wiki/Turia_Garden)). The model floods the old bed already in its 1-in-10-year event: on the Pont de les Arts the water reaches 8.41 m, at the Pont de l'Exposició 9.46 m (`read_sites`, calls `2e67f4daf1d2c9e0` and `fdf69a52b75964bb`). Of the 83,230 residents in the river zone, 56,149 (67.5 %) live in the old bed and its mouth, more than 700 m from today's channel, and 36,910 of them on cells that the model floods in the 1-in-10-year event. A further 5,554 live in the port area at the old mouth and 5,115 on the beach strip of Cabanyal and Malva-rosa, where no river runs. Of the 169,936 residents who move in the plan, 91,266 move only because their cell in the old bed touches the river zone.

**2. The river model leaves out small catchments.** The layer computes catchments of 500 km² and more (`rule_source` of `flood_river` in `list_layers`). The Rambla del Poyo drains 422.3 km² into the Albufera, south of today's Turia channel; the figure is attributed to CEDEX, and the text of the same page gives 479 km², which is also below the threshold ([Hispanopedia, Rambla del Poyo](https://es.hispanopedia.com/wiki/Rambla_del_Poyo)). In the flood of October 2024 the Poyo overflowed and flooded La Torre, a district of Valencia south of the channel, and the Policía Local closed the access to it ([Última Hora, October 2024](https://www.ultimahora.es/sucesos/ultimas/2024/10/30/2267343/valencia-todas-noticias-sobre-dana.html)). Maldita lists La Torre among the places the Poyo flood reached ([Maldita, November 2024](https://maldita.es/malditateexplica/20241108/cronologia-avisos-rio-magro-rambla-poyo/)). The toolkit puts La Torre in no zone. The previous version of the plan, v0e, moved 6,964 residents into La Torre and Sociópolis, onto cells where 1,781 live today, and 546 near Faitanar and 962 into Pinedo, all south of the channel.

**3. The receiving rule took port land.** Plan v0e moved residents onto every safe cell that GHSL and WorldCover show as built, and that includes the port. On the PNOA aerial photo these cells are container terminals, a car terminal, a tank farm and quays. Our first rule for the port, east of `0.329° W` and south of `39.452° N`, finds 20,651 v0e residents there. On the photo that rule misses terminal and rail-yard land west of it and quays north of it, so we traced the port polygon by hand on the photo (`data/city/valencia/ortho/city.jpg`) along the landward edge of the terminals, the tank farm, the rail yard and the quays, leaving out the housing of Natzaret; its corners are in `plan/plan_meta.json`. Inside the polygon, plan v0e placed 26,185 residents on 128 cells. The toolkit's building export carries no use class for the buildings in the port (`export_features`, call `874da00d7ff2cea7`), so the polygon cannot be derived from it.

**What we do about it.** The scored numbers keep the toolkit's zones, because the judging recomputes them with the toolkit layers: the table below, `plan/verification.json` and the register count the zones as the toolkit draws them. The plan goes further with two rules of its own (plan v0f, rules in `plan/plan_meta.json`):

- Nobody moves onto a cell south of today's Turia channel (OSM way Riu Túria, `export_features` call `9800863458d2fb85`), where the Poyo flood came in 2024.
- Nobody moves onto port land, a polygon traced on the aerial photo (`backend/twin_api/datacheck/geo.py`).

Plan v0f places the 34,657 residents that v0e put there on other safe built cells; 0 move south of the channel or onto port land. The density cap stays at 313.5 residents per hectare, because the remaining receiving cells have room for 304,280 residents under it, more than the 169,936 who move. The freed cells in the old bed become green land joined to the Jardí del Túria (new use "floodable river park" in `plan/freed_land.geojson`). The two rules lengthen the moves, because the villages in the south can no longer move to cells south of the channel: the mean move grows from 1,798 m in v0e to 2,359 m in v0f, the longest from 16,479 m to 19,420 m, and 9,316 residents move 10 km or more (`plan/limits.json`).

## Contents

| Part | What it is | Where | How it is made again |
|---|---|---|---|
| Code | FastAPI backend with the analysis modules (Python with uv; analysis in the standard library) and the web app (React, TypeScript, Vite). `scripts/` keeps the call-log hook, repo tools and the bonus model (needs scikit-learn) | `backend/twin_api/`, `web/`, `scripts/` | see each part below; module commands run from `backend/` |
| Data | Toolkit exports, named after their call id; results derived from them. Start with `data/README.md`; `data/catalog.json` lists every data file with its source and checksum | `data/` | `python3 -I scripts/catalog.py` for the catalog; the toolkit calls in the call log and the scripts below for the data |
| City boundary | Outline of boundary ref `e39384d8b7900f24`, simplified by the toolkit: 142.6 km² against 139.5 km² for the boundary the toolkit computes with | `data/boundary.geojson` | `uv run python -m twin_api.boundary` |
| Call log | Every toolkit call with arguments, call id, data version and full answer | `data/calllog.jsonl` | `python3 -I scripts/calllog.py sync --transcript <session.jsonl>`, or the hook in `.claude/settings.json` |
| Number register | Every number of this README, the twin and the film, with its receipt | `data/numbers.json`, sources in `data/numbers.d/`, schema in `data/numbers.d/README.md` | `uv run python -m twin_api.register build`, then `uv run python -m twin_api.register check` |
| Housing plan | Housing districts with their `read_sites` receipts, freed land, moves, rules and a per-cell table | `plan/` | `uv run python -m twin_api.plan.build`; check with `uv run python -m twin_api.plan.verify --ref c473cfccb002d4f1 --saves ea8614806adf4c12,5200f1631c041a38,84855dc07cd99dcc` |
| Street network | Safe road segments, candidate crossings, and a simulation of how the network changes under the worst cases | [Network model and results](network/growth/README.md) | see the network model's reproduction commands |
| Systems | Power for the cooling demand, transit, shade and shelters, each with the numbers that place its sites and the state of their `read_sites` receipts | `systems/` (contract in `systems/README.md`), modules in `backend/twin_api/systems/`; served as layer `systems.sites` | `uv run python -m twin_api.systems.<energy, transit, shade, shelters, cool_refuges>`, then `uv run python -m twin_api.systems.sites` |
| Green balance | Green land, greenness and carbon in biomass today and with the plan | `plan/green_balance.json`, module `backend/twin_api/plan/green_balance.py`, section Systems | `uv run python -m twin_api.plan.green_balance` |
| Bonus model | Satellite model that finds buildings, building sites, parks and liveable areas in the zones | `scripts/bonus/README.md`, `data/bonus/valencia/` | see `scripts/bonus/README.md` |
| Twin | Valencia in the browser with hazard switches, Today and Plan views, and a flythrough | [Hosted Valencia twin](https://oracle-arm-vm.tailf637f4.ts.net/projects/valencia/twin), source in `web/` | [Run from the checked-in fixtures](#run-valencia-from-fixtures) |
| Platform | Web app, API and database of the multi-city twin | `web/`, `backend/`, `compose.yaml`, `ARCHITECTURE.md` | see the last section |
| Film | One minute, recorded in the twin | open | open |

## Today and with the plan

The plan (v0f) is saved as one shapes ref, `c473cfccb002d4f1` (`plan/verification.json`). The declared `residents` of all its housing polygons add up to 860,025, the population of the city today, so everyone stays in Valencia.

The table gives the residents and the built area (footprint, as GHSL measures it) in each counted zone of the brief. The today columns are check_city's numbers for the worst cases of the brief (call `9924905561477caa`). For the plan, the residents in a zone are the declared residents of each housing polygon times the polygon's share in the zone, summed over all polygons; `read_sites` returns both for every polygon, and the built area is counted the same way. All 127 housing polygons of the plan were read back with `read_sites` (`plan/verification.json`), and none lies outside the boundary. Heat counts the whole city as one zone (`city_wide` in check_city), so it is neutral in the comparison and not in the table. Earthquake shaking is compared through the liquefaction zone.

<!-- numbers:table:begin -->
| Hazard (worst case of the brief) | Residents in the zone today | Residents in the zone with the plan | Built area in the zone today (m²) | Built area in the zone with the plan (m²) |
|---|---:|---:|---:|---:|
| River flood, 1-in-500-year flood | 83,230 | 0 | 2,892,620 | 0 |
| Coastal flood, 1-in-1000-year storm tide on the sea level of 2100 | 13,808 | 0 | 1,223,483 | 0 |
| Wildfire, wildland-urban interface or burnt 2017 to 2024 | 33,610 | 0 | 2,638,523 | 0 |
| Liquefaction | 0 | 0 | 0 | 0 |
| Landslide | 0 | 0 | 0 | 0 |
<!-- numbers:table:end -->

The table is written by `uv run python -m twin_api.register readme` from the register.

Between 110,419 and 111,526 residents live in at least one counted zone of the brief today, about 111,000 (`twin_api.grid` on the 100 m grid of call `6b9539797ece4388`; the two bounds differ because zones overlap within a cell). The city has 18,329,360 m² of built surface on the same grid.

## Plan submission

The whole housing plan is saved with `save_shapes` as one shapes ref, `c473cfccb002d4f1`, built by the calls `ea8614806adf4c12`, `5200f1631c041a38` and `84855dc07cd99dcc` (`plan/verification.json`). Every housing polygon carries `residents` and `built_m2` (footprint, as GHSL measures it). The GeoJSON of exactly these shapes is `plan/districts.geojson`; `backend/twin_api/plan/verify.py` checks that the saved features match it. The declared `residents` add up to 860,025.

A second check needs no toolkit: `uv run python -m twin_api.plan.check` (from `backend/`) counts the plan again from the district polygons back to the 100 m grid exports in `data/raw/` (`6b9539797ece4388` for population, built surface and bands for the counted zones, `b208de52e1b9ee72` for the finer flood and elevation grid). It confirms the sum of residents, that no housing cell lies in a counted zone of the brief or on the city edge, and that no cell belongs to two districts.

## Five numbers to check

Each command prints the logged toolkit call, its arguments and the value at the field path. Run from `backend/`: `uv run python -m twin_api.register show <id>`.

| Number | Register id | Receipt | Field path |
|---|---|---|---|
| 860,025 residents | `valencia.city.population.residents` | `check_city` `9924905561477caa` | `payload.population_2025` |
| 83,230 residents in the river flood zone today | `valencia.today.flood_river.residents_in_zone` | `check_city` `9924905561477caa` | `payload.hazards[layer=flood_river].residents_in_zone` |
| 0 residents in the river flood zone with the plan | `valencia.plan.flood_river.residents_in_zone` | `read_sites` on shapes `c473cfccb002d4f1`, calls in `plan/verification.json` | `payload.sites\|sumprod:residents*exposure.flood_river.zone_share` |
| 3.01 m flood depth in the old Turia bed | `valencia.today.ciutat_arts.flood_river_depth_m` | `read_sites` `ef05635ff47b6ea2` | `payload.sites[id=old_turia_ciutat_arts].values.flood_river.value` |
| 139.5 km² inside the boundary | `valencia.city.boundary.area_km2` | `find_place` `6d3ee25abd3381f0` | `payload.candidates[ref=e39384d8b7900f24].area_km2` |

## The city today

- The old bed of the Turia lies in the river flood zone. Beside the Ciutat de les Arts i les Ciències the 1-in-500-year flood stands 3.01 m deep (`read_sites`, call `ef05635ff47b6ea2`).
- If every street segment that passes through a 100 m cell lying mostly inside a counted zone of the brief is closed, today's street network splits along the old riverbed. The larger part, north of the riverbed, holds 355,624 of the 696,433 residents on safe cells (51 %); the second part, south of it, holds 312,692 (45 %). Segments that cross a zone over a short distance with both ends outside it are kept as bridges, and footpaths are left out (`twin_api.network`).
- Built cells outside every counted zone of the brief hold 145 residents per hectare today. If all residents of the city lived on them, it would be 179 per hectare (`twin_api.network`).
- In the flood of October 2024 the control room of Valencia's metro at València Sud was destroyed ([Valencia Plaza, November 2024](https://valenciaplaza.com/valenciaplaza/fgv-trabaja-en-replicar-un-puesto-de-mando-mientras-reconstruye-el-arrasado-por-la-dana)). The regional government is spending 34 million euros on rebuilding the València Sud site with its control room, workshops and offices ([Valencia Plaza, March 2025](https://valenciaplaza.com/valenciaplaza/comarca-y-empresa/la-generalitat-destina-34-millones-de-euros-a-reconstruir-el-puesto-de-mando-y-talleres-de-valencia-sud)).
- Today the city has 6,283 ha of green land, and its biomass holds 29,228 t of carbon (`check_city`, call `9924905561477caa`). The checked-in register also records the same total from `read_sites` (`valencia.today.biomass.total_mgc`, call `f6678848560ef8f5`).

## Housing plan

`plan/` holds the plan as GeoJSON: housing districts with their declared residents, built area and `read_sites` receipt, the freed land and the moves between blocks. The rules are in `plan/plan_meta.json`: everyone in a cell that touches a counted zone of the brief moves; residents move only onto safe cells that are already built and not green; a density cap limits the move-ins.

- 127 housing districts hold all 860,025 declared residents. `plan/districts_saved.geojson` holds them exactly as sent with `save_shapes` (shapes ref `c473cfccb002d4f1`, calls `ea8614806adf4c12`, `5200f1631c041a38`, `84855dc07cd99dcc`), with `residents` and `built_m2`. With the plan, 0 residents live in a counted zone of the brief (table above).
- 169,936 residents move: 163,279 because their cell touches a counted zone of the brief and 6,657 because their cell lies partly outside the city boundary. The mean move is 2,359 m; the longest is 19,420 m, from the south of the city.
- For 1,696 residents the nearest receiving cell inside the boundary is ten to fifteen kilometres away, and for 7,098 it is more than fifteen kilometres away. These residents live in the south of the city; plan v0f takes no cell south of the Turia channel, so their nearest receiving cells lie north of it.
- Plan v0f takes no receiving cell south of today's Turia channel and none on port land (section "What we found in the toolkit data for Valencia"). 1,920 of the 3,731 cells that remain eligible receive residents.
- The density cap for move-ins is 313.5 residents per hectare, the 90th percentile of Valencia's populated interior cells today. No receiving cell goes above it, and the receiving cells of v0f have room for 304,280 residents under it. 924 safe cells are denser than the cap already today; they keep their residents and take nobody new.
- The freed land covers 40.35 km² and holds 6,428,291 m² of built footprint today. This counts every freed 100 m cell whole; the green balance below counts only the part of each edge cell inside the boundary and gets 3,768.1 ha for the same land.

All plan numbers are in the register under `valencia.plan.`; `twin_api.plan.numbers` writes them from `plan/verification.json` and `plan/plan_meta.json`.

## Street network

The network model adapts the method that Tero et al. used to reproduce the Tokyo rail network. Valencia's housing districts supply the trips, and the model penalizes crossings of counted hazard zones. The repository records both the grown network and a simulation that closes exposed roads and lets the network regrow. [Model, source receipts and reproduction commands](network/growth/README.md)

## Systems

The brief scores the systems in two categories. Under Smart, each system names the numbers that justify where its sites are, and the jury re-computes five of them. Under Sustainable, clean energy sits where the solar and wind atlas layers are strongest, and the land ends up greener or richer in carbon than today. Four modules in `backend/twin_api/systems/` write one GeoJSON file per system to `systems/`. `systems/README.md` describes the files and the feature contract, and `uv run python -m twin_api.systems.sites` merges them into `systems/sites.geojson`, which the API serves as layer `systems.sites`. Each feature carries its own values (yield, flood depth, residents served) and the call ids of its inputs.

Every number in this section is a register entry. Its id follows the number in parentheses, written without the prefix that each part names; `uv run python -m twin_api.register show <id>` prints the entry with its receipt.

**Receipts for the sites.** The toolkit checks each proposed site against the boundary and hazard rules. A site with a passing check carries its call id and `verified: true`. Transit crossing checks compare the toolkit's samples with the grid-derived estimates, since the crossings are designed to pass through exposed ground.

| System | Sites that passed | Other sites |
|---|---|---|
| Power | 60 new sites (`valencia.energy.sites.verified_count`), including the retained ground solar, rooftop solar, replacement substations and wind check sites | Today's power lines use the export and the grid analysis |
| Transit | 573 demand points and 132 crossing candidates (`valencia.transit.demand_points.verified_count`, `valencia.transit.crossings.verified_count`) | The [transit verification ledger](systems/receipts.json) records both the checks that passed and the discrepancies |
| Shade | Every heat spot, tree row and wetland | None |
| Shelters | 354 of the 354 shelters (`valencia.shelters.receipts.zone_free_count`, `valencia.shelters.sites.count`) | The cooling refuges have their own checks |

### Power for the cooling demand

`twin_api.systems.energy` sizes Valencia's electricity for the hottest projected year after the plan, places solar on roofs, bare land and paved yards outside every counted zone of the brief, checks the windiest cells for turbines and gives each substation in a zone a replacement site. Register ids in this part start with `valencia.energy.`.

**Demand.** The cooling peak is sized for 46.8 °C, the highest temperature on record at Valencia airport (AEMET; `peak.design_temperature_c`). Valencia's hottest projected cell has 1,816 cooling degree days a year in 2041 to 2060 (SSP5-8.5, 90th percentile of the climate models; `cooling.degree_days`, `read_sites` call `e53002a64899f76c`). Cooling the 86.63 km² of floor area after the plan takes 1,489.7 GWh of electricity a year (`floor_area.cooled_km2`, `cooling.electricity_gwh`). With all other uses at Valencia's 2020 use per resident, the demand is 4,125.1 GWh a year (`demand.total_gwh`); today's cooling is in both parts, so the total errs high. The grid is sized for a peak of 1,851.1 MW, of which 1,414.8 MW is cooling (`peak.total_mw`, `peak.cooling_mw`). A battery of 1,414.8 MW and 5,659 MWh carries the cooling peak for 4 hours after sunset, when rooftop solar gives nothing (`storage.power_mw`, `storage.energy_mwh`, `storage.hours`).

**Where the clean energy goes.** Solar follows the toolkit layer `solar_pvout` (Global Solar Atlas); Valencia's sunniest cell yields 4.538 kWh per kWp a day (`solar.pvout_max_kwh_per_kwp_day`). Rooftop solar goes on the 33,087 buildings that stand outside the freed land and outside every counted zone (`rooftop.buildings_count`): 747.6 MWp that make 1,234.4 GWh a year, each building at the solar yield of its own cell (`rooftop.capacity_mwp`, `rooftop.yield_gwh`). Ground solar goes on bare land and paved yards outside every counted zone where nobody lives: 2.51 MWp that make 4.14 GWh a year (`ground.capacity_mwp`, `ground.yield_gwh`). The calculation excludes every candidate that `read_sites` returned as outside Valencia (call `41d804a037997991`). Wind follows the layer `wind_power_100m` (Global Wind Atlas); Valencia's windiest cell has 243.1 W/m² (`wind.power_max_w_m2`). The windiest safe cell, `WC-01`, is green land, where one turbine would make 8.07 GWh a year (`wind_cell_01.turbine_gwh`). The windiest safe cell that is not green, `WC-02`, lies too close to homes of the plan, where one turbine would make 6.48 GWh a year (`wind_cell_02.turbine_gwh`). The plan therefore builds 0 turbines (`wind.turbines_count`). Sun inside the city supplies 1,238.6 GWh a year, 30.0 % of the modeled annual demand (`local.supply_gwh`, `local.cover_pct`). The balancing supply comes from the external grid. At the design peak, after the battery discharges or with no stored charge, it must be able to supply the full coincident load (`peak.total_mw`). The toolkit gives network locations and voltage, so the plan treats that import capacity as a design requirement. Spain's peninsular grid drew 56.8 % of its electricity from renewable sources in 2024 (Red Eléctrica; `spain_grid.renewable_pct`).

**Substations and lines.** The toolkit lists 18 substations in Valencia (`substations.count`). 6 of them stand in a counted zone of the brief at their point (`substations.in_zone_count`); each gets a replacement site on a cell outside every counted zone of the brief, a feature of kind `substation_new` that names the old substation in `replaces`. The toolkit lists 117 power lines (`power_lines.count`). 80 of them run partly through a counted zone of the brief (`power_lines.in_zone_count`), over 38.76 km in all (`power_lines.in_zone_km`); each of these lines carries an action in its feature, such as flood-proof towers in the flood zone or a fire break in the wildfire zone.

**Limits.** The demand uses one climate value for the whole city, because `cooling_degree_days` and `hot_days` have cells of 27.8 km (`valencia.limits.cooling_degree_days.grain_km`, `valencia.limits.hot_days.grain_km`; see Limits of the data). At some replacement substations the liquefaction layer has no data, which the receipt lists as not modelled.

Files: `systems/energy.geojson`, `systems/energy_meta.json`; module `backend/twin_api/systems/energy.py`; register fragment `data/numbers.d/energy.json`. Rebuild: `uv run python -m twin_api.systems.energy` (from `backend/`).

### Transit

`twin_api.systems.transit` finds where the residents of the plan live, where roads and railways can cross the river zone, and how many residents live near a metro or tram line. Its outputs are inputs of the street network model. Register ids in this part start with `valencia.transit.`.

**Where and why.** When every street segment that runs through a counted zone of the brief is cut, the road network splits along the old riverbed. In the plan, 441,201 residents live in the north half and 375,891 in the south half (`plan_north.residents`, `plan_south.residents`); 42,933 live in neither half (`plan_outside_halves.residents`). The module pools the plan's residents into 637 demand points, one per bin of the grid and road part (`demand_points.count`). It lists 198 road and 29 railway crossing candidates between populated parts (`crossings_road.count`, `crossings_rail.count`). 14 road candidates and 4 railway candidates join the north and south halves across the river zone (`crossings_north_south_road.count`, `crossings_north_south_rail.count`). If any one of them is hardened, 817,092 residents of the plan, a share of 0.9501, live in one connected road network (`plan_halves_joined.residents`, `plan_halves_joined.share`). The top-ranked road candidate is Pont de les Flors (`X-road-a301db3c`): 410 m of it lie in a counted zone of the brief, the 1-in-500-year river flood is up to 8.03 m deep on the cells it crosses, and it links 31,901 residents (`best_crossing.length_in_zone_m`, `best_crossing.max_depth_rp500_m`, `best_crossing.residents_linked`). The shallowest north-south road candidate still has a maximum 1-in-500-year depth of 2.96 m (`north_south_road_crossings.min_max_depth_rp500_m`). These depths come from the global river model, which does not include the Turia diversion (see Limits of the data). The crossings are candidates; the module does not select which ones are built.

**Reach.** The share of residents who live near a metro or tram line in today's railway data is 0.5881 today and 0.633 with the plan (`metro_and_tram_400m.today_share`, `metro_and_tram_400m.plan_share`; the radius is part of the id). With standard-gauge railway lines included it is 0.6919 today and 0.7297 with the plan (`metro_tram_rail_400m.today_share`, `metro_tram_rail_400m.plan_share`). The distance is measured to the line, because the toolkit has no station layer.

**Limits.** Every transit demand point and crossing candidate has a `read_sites` receipt. Checks that disagree with the modeled boundary or exposure stay flagged in the ledger. Pont de les Flors passed its crossing check (call `02c8a4b624e0b557`). The plan declares residents per district only, so the module spreads them evenly within each district. `systems/transit.md` describes the method, the crossing table and further limits.

Files: `systems/demand_points.geojson`, `systems/crossings.geojson`, `systems/transit_coverage.json`, `systems/transit.md`; module `backend/twin_api/systems/transit.py`; register fragment `data/numbers.d/transit.json`. Rebuild: `uv run python -m twin_api.systems.transit` (from `backend/`).

### Shade

`twin_api.systems.shade` plants tree rows and places retention wetlands where heat meets many people. The toolkit's heat layers `hot_days` and `cooling_degree_days` have cells of 27.8 km (`valencia.limits.hot_days.grain_km`, `valencia.limits.cooling_degree_days.grain_km`), and the street-level layer `street_heat` is not available yet (see Limits of the data). The module therefore uses a stand-in: a heat cell is a grid cell with dense living after the plan, dense building and almost no tree crown. `systems/shade_config.json` holds the thresholds and the reason for each. Register ids in this part start with `valencia.shade.`.

**Where and why.** 1,229 grid cells are heat cells (`total.heat_cells`), and 314,398 residents of the plan live in them (`total.residents_in_heat_cells`). The heat cells form 50 heat spots in the plan's blocks (`total.heat_spots`). Tree crowns cover a share of 0.0021 of the heat-spot area today (`total.tree_share_heat_before`). One example is heat spot `SH-H-06-10` in the old town: 20,852 residents live in it after the plan (`sh_h_06_10.residents_after`), buildings cover a share of 0.455 of its ground and tree crowns 0.001 (`sh_h_06_10.built_share`, `sh_h_06_10.tree_share_before`), and no counted zone of the brief touches it (`sh_h_06_10.zone_share_max`).

**Tree rows.** The rows line 170,433 m of street through the heat spots (`total.street_m_planted`) and add 1,696,362 m² of tree crown (`total.crown_m2_added`). They are planted at 10.12 m² of crown per metre of street, the value of Valencia's best-shaded dense blocks today (`total.crown_m2_per_street_m`). With the rows, tree crowns cover a share of 0.1892 of the heat-spot area (`total.tree_share_heat_after`), and in `SH-H-06-10` a share of 0.113 (`sh_t_06_10.tree_share_after`). Across the city the share rises from 0.0893 today to 0.1008 (`total.tree_share_city_before`, `total.tree_share_city_after`); the greening of the freed land is counted separately in the green balance below. A cell counts as shaded from a tree share of 0.2 (`total.shaded_tree_share`). Residents in a shaded cell rise from 120,489 with today's trees to 271,523 with the rows (`total.residents_shaded_before`, `total.residents_shaded_after`). Residents in a cell that meets the tree-cover benchmark of the `3-30-300` rule rise from 67,140 to 117,058 (`total.residents_benchmark_before`, `total.residents_benchmark_after`).

**Wetlands.** Retention wetlands take 605,729 m² of freed river-flood land near heat spots (`total.wetland_area_m2`). One of them, `SH-W-06-09`, covers 115,001 m² and lies 77 m from the nearest heat cell (`sh_w_06_09.area_m2`, `sh_w_06_09.distance_to_heat_m`). The 1-in-500-year river flood stands 3.844 m deep on average where it goes (`sh_w_06_09.flood_depth_mean_m`, `read_sites` call `6a27315997d28508`), and 22,633 residents of the plan live near it (`sh_w_06_09.residents_within`; the entry's text gives the radius).

**Limits.** A heat cell marks where heat meets many people; the module does not compute a temperature or a cooling effect in degrees.

Files: `systems/shade.geojson`, `systems/shade_meta.json`, `systems/shade_config.json`; module `backend/twin_api/systems/shade.py`; register fragment `data/numbers.d/shade.json`. Rebuild: `uv run python -m twin_api.systems.shade` (from `backend/`).

### Shelters

`twin_api.systems.shelters` places shelters on safe ground so that every resident of the plan reaches one on foot, and maps the walk out of the parks on freed land. Register ids in this part start with `valencia.shelters.`.

**Where and why.** The walk limit is 500 m on streets that lie entirely outside every counted zone of the brief, a design choice of the plan (`walk.limit_m`); these streets are 1,971.9 km long (`streets.safe_km`). In each safe cell the candidate site is the existing building with the most floor area whose footprint lies on safe ground; where the cell has no building on safe ground, the candidate is a new shelter inside the home block. The module takes the candidate that brings the most residents not yet within the limit, until everyone is covered. It needs 354 shelters (`sites.count`). With the plan, 100.0 % of the residents reach a shelter within the limit (`residents.within_limit_pct`); the longest walk is 500 m and the mean walk, weighted by residents, is 252 m (`walk.longest_m`, `walk.mean_m`).

**Size.** Each shelter holds every resident of its catchment at once: 860,025 places in all (`capacity.people`) at 3.5 m² of covered space per person (UNHCR emergency shelter standard; `space.m2_per_person`), which needs 3,010,088 m² of floor area (`capacity.floor_area_m2`). Existing buildings on safe ground near each shelter already provide 87.4 % of that floor area (`capacity.nearby_pct`). The largest shelter, `SH-200`, serves 11,129 residents, needs 38,952 m² and is at most 489 m from each of their homes (`sh200.residents`, `sh200.floor_area_m2`, `sh200.walk_max_m`; receipt `50d71410cd3322b8`).

**Routes out of the parks.** 170 parks on freed land in the river flood zone have a mapped walk out to safe ground (`park_exit.river_count`). The median of their longest walks out is 1,934 m, and the longest is 7,590 m (`park_exit.river_median_m`, `park_exit.river_longest_m`). Most of the long walks are in the south of the city, where park visitors depend on early warning.

**Receipts.** `twin_api.systems.shelter_receipts` reads the shelters with `read_sites` in groups of points. Over the calls `29d29ff71207e326`, `50d71410cd3322b8`, `8d436ae289b2260d` and `98fef52cfe91d9c6`, the largest zone share of any group is 0 for every counted hazard (`receipts.flood_river_zone_share` and the matching entries for the other zones). All 354 shelters have such a receipt (`receipts.zone_free_count`).

**Cool refuges.** `twin_api.systems.cool_refuges` opens shelter buildings in summer as cool refuges for the residents of the shade system's heat spots, after Barcelona's network of climate refuges (`systems/cool_refuges.md`). Its register ids start with `valencia.cool_refuges.`. The heat spots hold 1,182 heat island cells with residents, and 302,768 residents of the plan live in them (`heat_island_cells.count`, `heat_island_cells.residents`). The shade system's own density rule finds 1,229 heat cells (`valencia.shade.total.heat_cells`); the two counts use different rules. 127 existing shelter buildings lie within the walk that the module sets as the reach of a cool refuge (`refuges_from_shelters.count`); they serve 138,105 heat-cell residents, 45.6 % (`refuges_from_shelters.residents_within`, `refuges_from_shelters.share_pct`). The module proposes 171 further large existing buildings outside every counted zone of the brief (`proposals.count`). With them, 283,976 heat-cell residents have a cool refuge within reach, 93.8 %, and 18,792 do not (`with_proposals.residents_within`, `with_proposals.share_pct`, `with_proposals.residents_beyond`). A cool refuge from the shelters carries the receipt of its shelter where one exists; the proposed buildings have no receipt yet. Rebuild: `uv run python -m twin_api.systems.cool_refuges` (from `backend/`).

**Limits.** The building data carry no use class, so a shelter is the largest building on safe ground, not a known school or hall. The liquefaction layer has no data at some sites in the south of the city; there a zone share of 0 means no data. `systems/shelters.md` describes the method and its inputs.

Files: `systems/shelters.geojson`, `systems/shelter_buildings.geojson`, `systems/shelter_routes.geojson`, `systems/shelters_meta.json`, `systems/shelters_config.json`, `systems/shelter_receipts.json`, `systems/shelters.md`; modules `backend/twin_api/systems/shelters.py` and `backend/twin_api/systems/shelter_receipts.py`; register fragment `data/numbers.d/shelters.json`. Rebuild: `uv run python -m twin_api.systems.shelters` (from `backend/`).

### Green balance

`twin_api.plan.green_balance` compares green land and carbon in biomass today with the plan. Today's values come from `read_sites` on the city boundary (call `e53002a64899f76c`); the plan's values are computed on the land-cover grid (call `28b471bd4bc88dc6`). Register ids in this part start with `valencia.green.`.

| | Today | With the plan | Register ids |
|---|---:|---:|---|
| Green land (ha) | 6,282.9 | 7,859.9 | `city_green_area.today_ha`, `city_green_area.plan_ha` |
| Share of the city that is green (%) | 45.03 | 56.33 | `city_green_area.today_share_pct`, `city_green_area.plan_share_pct` |
| Carbon in above-ground biomass (t) | 29,228 | 31,215 | `city_biomass.today_mgc`, `city_biomass.plan_mgc` |
| Mean greenness (MODIS NDVI) | 0.2214 | 0.2361 | `city_ndvi.today_mean`, `city_ndvi.plan_mean` |

Green land grows by 1,577.0 ha, or 25.1 % (`city_green_area.delta_ha`, `city_green_area.delta_pct`). Carbon in biomass grows by 1,987 t, or 6.8 % (`city_biomass.delta_mgc`, `city_biomass.delta_pct`).

**Freed land.** The freed land covers 3,768.1 ha inside the city (`freed_land.area_ha`). The housing plan gives 40.35 km² for the same land (`valencia.plan.freed_land.area_km2`), because it counts every freed grid cell whole, while the green balance counts only the part of each edge cell that lies inside the boundary. Of the 3,768.1 ha (`freed_land.area_ha`), 1,484.8 ha are built up today and 1,813.9 ha are green already (`freed_land.builtup_today_ha`, `freed_land.green_today_ha`). 208.4 ha of water stay water, and 168.8 ha of bare land on the coast stay beach and open dune (`freed_land.water_kept_ha`, `freed_land.bare_kept_ha`). The built-up land and the bare land away from the coast turn green, 1,577.0 ha in all (`freed_land.newly_green_ha`). The plan keeps 0 m² of built surface and 0 residents on the freed land (`freed_land.built_m2_plan`, `freed_land.residents_plan`).

**How new green land is valued.** New green land gets the median biomass carbon of today's cells of the same use in Valencia, per hectare of green: 0.785 t for city parks, 0.824 t for floodable city parks, 1.096 t for huerta fields, 1.639 t for Albufera rice paddies, 2.979 t for Albufera dune and marsh, and 11.438 t for tree stands (`analog_city_park`, `analog_floodable_city_park`, `analog_horta_fields`, `analog_albufera_rice`, `analog_albufera_dune_wetland` and `analog_tree_stand`, each with the measure `mgc_per_green_ha`). Where a cell holds more biomass today than this value gives, the cell keeps today's value.

**Worst case.** The district cells that take or could take new residents have a mean green share of 0.095 today (`receiving_cells.green_share_mean`). If every one of them lost all of its green and its biomass, green land would still grow by 1,297.2 ha (`city_green_area.delta_worst_case_ha`), and biomass would hold 29,595 t of carbon, more than the 29,228 t of today (`city_biomass.plan_worst_case_mgc`, `city_biomass.today_mgc`).

**Limits.** The toolkit layer `soil_carbon` is not available yet, so the balance counts green land and carbon in above-ground biomass only. The biomass layer shows the year 2010.

Files: `plan/green_balance.json`; module `backend/twin_api/plan/green_balance.py`; register fragment `data/numbers.d/green.json`. Rebuild: `uv run python -m twin_api.plan.green_balance` (from `backend/`).

## Bonus model

`scripts/bonus/README.md` describes the model, its validation and its finds: a classifier that reads only a Sentinel-2 scene of Valencia and reports buildings, building sites, parks and liveable areas inside the counted zones. The [bonus verification sheet](scripts/bonus/VERIFY.md) lists every submitted find with its evidence card, aerial photo, and the `read_sites` receipt for its hazard zone and boundary check. On blocks the model never saw in training, its confident predictions have a precision of 94.7 % for buildings, 91.2 % for park vegetation and 99.1 % for liveable areas (`data/bonus/valencia/metrics.json`; the confidence threshold and the validation are described in `scripts/bonus/README.md`).

## Twin

Open [Valencia](https://oracle-arm-vm.tailf637f4.ts.net/projects/valencia/twin) and select **Flight** for the flythrough. Use the hazard buttons to inspect each worst case. Switch from **Today** to **Plan** and click a number in the comparison to open its receipt. For the final judging view, open **Layers and data** and turn on **All worst cases**. **Assumptions and data limits** explains the toolkit's treatment of heat and ground hazards.

If the hosted link is inaccessible, [run Valencia from fixtures](#run-valencia-from-fixtures).

Replay a sample from the register with `uv run python -m twin_api.jury --sample 5 --seed 20261206 --strict` from `backend/`. The command reads logged toolkit results and reruns the recorded local calculations.

## Film (open)

The one-minute film is recorded in the twin and follows here as a link or as a zipped MP4.

## City boundary

`data/boundary.geojson` holds the outline that `find_place` returns for boundary ref `e39384d8b7900f24` (call `6d3ee25abd3381f0`). The toolkit offers no other geometry of the boundary: `find_place` returns a simplified preview outline and `export_features` has no boundary kind. Every toolkit call in this repo passes the boundary ref, so the toolkit computes with the boundary it stores for that ref; the file shows the outline the toolkit returns for it. The outline covers 142.6 km², against 139.5 km² for the stored boundary, and 99.2 % of the residents on the toolkit's 100 m grid live in cells whose centre lies inside it (`twin_api.boundary`).

## Call log

`data/calllog.jsonl` has one JSON line per toolkit call: time, tool, arguments, call id, data version, status and the full answer. Only the eight tools of the brief are logged. Export answers contain download links that expire within minutes; `scripts/calllog.py` fetches the files at once into `data/raw/`, and each file name starts with the call id of its export. The data sources and their licences are listed in the `sources` field of each answer.

## Number register

`data/numbers.json` lists every number of this README, the twin and the film. Each entry has an id, the value, the unit, an English sentence saying what the number is, the source, the data version and whether the value was checked. There are four kinds of source:

- a toolkit call: call id and the field path in the logged answer, for example `payload.hazards[layer=flood_river].residents_in_zone`;
- a script: script, command, input files with their call ids, the calculation step, and the output file with the field path;
- a calculation from other entries, for example a share;
- an external source with its URL.

The ID schema, the four source kinds and the field-path syntax are described with examples in [`data/numbers.d/README.md`](data/numbers.d/README.md). `uv run python -m twin_api.register build` reads the sources in `data/numbers.d/` and fills in each value from its receipt, rounded as the entry states. `uv run python -m twin_api.register check` confirms that every call id is in the call log, that each value equals the logged answer at its field path, that every id is unique, and that every number in this README is in the register. `uv run python -m twin_api.register show <id>` prints one entry with its logged call, for example `uv run python -m twin_api.register show valencia.today.flood_river.residents_in_zone`.

## Limits of the data

- **River flood and the Turia diversion.** The river flood layer is a global model with 90 m cells (JRC global river flood hazard, baseline 1979 to 2016). It puts the old Turia bed in the zone, 3.01 m deep beside the Ciutat de les Arts i les Ciències. After the flood of October 1957 the river was moved to a new channel south of the city (Plan Sur); the old bed is now the Turia Gardens. [Wikipedia, 1957 Valencia flood](https://en.wikipedia.org/wiki/1957_Valencia_flood) gives 1964 to 1973 for the works, [Wikipedia, Turia](https://en.wikipedia.org/wiki/Turia_(river)) gives 1969 for the completion. Our assumption: the global model does not include the diversion. The model floods the old bed already in its 1-in-10-year event, 8.41 m deep on the Pont de les Arts (`read_sites`, call `2e67f4daf1d2c9e0`), which a river that left this bed in 1969 would not do. We keep the toolkit's zone in the scored numbers, because the judging counts with it; the section on our data check gives the residents per part of the zone.
- **Small river catchments.** The river flood layer leaves out catchments under 500 km² (`rule_source` of `flood_river` in `list_layers`). València Sud, where the flood of October 2024 destroyed the metro control room, therefore lies in no zone of the toolkit: `read_sites` gives a flood depth of 0 there for the 1-in-100 and the 1-in-500-year flood (call `155a288d6e32dd58`). Our reading: the ravines that flooded in 2024 drain catchments below this size, so the zones of the toolkit do not show that flood. The Rambla del Poyo drains 422.3 km² and flooded La Torre in 2024; plan v0f puts nobody south of the Turia channel (section on our data check).
- **Heat and cooling demand.** `hot_days` and `cooling_degree_days` (2041 to 2060, SSP5-8.5) have cells of 27.8 km, so Valencia lies in only a few cells. check_city treats heat as a city-wide zone and does not compare it. The street-level heat layer `street_heat` is not available yet in the toolkit.
- **Coastal flood without defences.** The coastal zone uses a flood level of 1.52 m: the sea-level rise by 2100 (1.09 m, SSP5-8.5, 83rd percentile) plus the 1-in-1000-year storm tide (0.43 m). The layer notes say that defences are not modelled. Its elevation model has 30 m cells.
- **Soil carbon.** The layer `soil_carbon` is not available yet; check_city returns no value for soil carbon. Green land and carbon in biomass are available.
- **Building heights.** The toolkit notes that building heights in its footprint data are sparse outside the US. The building height grid with 100 m cells (GHSL 2018, mean per cell) is the other source of heights.
- **Liquefaction and landslide.** Both maps have cells of 1 km. By the rule in `list_layers`, a liquefaction zone needs high or very high susceptibility and at least 0.1 g in the toolkit's earthquake layer (`quake_pga`). Inside Valencia that layer reaches at most 0.085 g, so by this rule the city has no liquefaction zone. The liquefaction map has no value on cells where 21,453 residents live today (`twin_api.limits`), and check_city reports liquefaction as not modelled for 2.61 % of the residents. check_city counts these residents as outside the zone; because the shaking stays below 0.1 g everywhere, they would be outside it with data as well. With the plan, `read_sites` has no liquefaction data under all or part of 11 housing districts with 5,039 declared residents. For the districts next to the port it returns no liquefaction zone share at all (`plan/verification.json`). By the rule in `list_layers` (`e4ed8844b6adfe00`) these districts lie outside the zone as well, because the shaking inside Valencia stays below 0.1 g.
- **Streets at the edge of the city.** The street export of the toolkit holds only streets inside the boundary. Some housing districts, in the city's exclaves, in the north-west corner and in the south-west, are reached today only over streets of neighbouring towns. The street network model counts these districts separately, so a statement that no district is cut off refers to the districts that the network inside the boundary reaches today. The [network model](network/growth/README.md) documents how it treats these links.
- **Data version.** All toolkit answers in this repo carry data version 2026-12-02b. The brief names 2026-11-30c. If the toolkit changes its data version before judging, all numbers are pulled again; `twin_api.register check` warns when entries use different versions.

## Repository layout

```
data/
  calllog.jsonl        toolkit call log
  boundary.geojson     city boundary outline
  numbers.json         number register (built)
  numbers.d/           register sources, one file per area
  raw/                 toolkit exports, file names start with the call id
  derived/             results of the scripts
  screening/           city screening table
plan/                  housing plan
systems/               city systems (power, transit, shade, shelters)
scripts/               call-log hook, repo tools, bonus model
backend/               API, worker and analysis modules (platform)
web/                   web app (platform)
contracts/             API payload examples (platform)
docs/                  architecture notes and plans
```

<!-- numbers:ignore:begin -->

## Run it

The analysis modules run from `backend/` with `uv run python -m twin_api.<module>`.

### Start locally

With Docker and Docker Compose running:

```sh
docker compose up --build -d --wait
```

Open the web app on [localhost](http://localhost:5173). The web server proxies the backend at [/api/v1/projects](http://localhost:5173/api/v1/projects). Only the local web port is published. Override it with `WEB_PORT` in an optional local `.env` file. The hosted copy on the oc server deploys from `main`, see [docs/DEPLOY.md](docs/DEPLOY.md).

To stop the stack and keep local data, run `docker compose down`. Inspect startup with `docker compose ps -a` or `docker compose logs migrate api worker`.

The scaffold seeds Valencia without a PangeAI login. Shared examples live in [contracts/examples/](contracts/examples/). The raw assets and receipts used by future import jobs are listed in [the fixture manifest](contracts/examples/valencia-fixture.json).

### Run Valencia from fixtures

```sh
TWIN_DATA_SOURCE=fixture docker compose up --build -d --wait
```

Open [the local Valencia twin](http://localhost:5173/projects/valencia/twin). The fixture includes the checked-in plan, systems and network data.

### Data source

The web app only talks to FastAPI. Behind the API, one data-source interface ([backend/twin_api/sources.py](backend/twin_api/sources.py)) answers every request. `TWIN_DATA_SOURCE` picks the implementation:

- `fixture` reads the checked-in files listed in [data/fixtures.json](data/fixtures.json). It needs no database. Add a layer by adding its file and an entry with its receipt ids.
- `postgis` reads the database that imports and jobs write to. Compose uses it by default.

Run the API alone on fixtures with `TWIN_DATA_SOURCE=fixture uv run --project backend uvicorn twin_api.main:app --app-dir backend`. Layers are listed at `/api/v1/projects/valencia/layers` and served as GeoJSON at `/api/v1/projects/valencia/layers/<key>`. The number register is served at `/api/v1/projects/valencia/numbers`; the viewer shows numbers only from there.

### Check changes

```sh
uv run --project backend --locked pytest backend/tests
npm --prefix web ci
npm --prefix web run build
```

[Architecture](ARCHITECTURE.md) · [Plain-language diagrams](docs/HOW_IT_WORKS.md) · [Implementation plan](docs/superpowers/plans/2026-12-05-multi-city-digital-twin.md)

<!-- numbers:ignore:end -->
