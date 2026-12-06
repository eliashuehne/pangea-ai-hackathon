# Impact model data

Data that the city impact model ([docs/impact-model.md](../../docs/impact-model.md), section 6) needs in addition to the toolkit exports. Dates in this folder are UTC.

| File | What it holds | Made by |
|---|---|---|
| `services.geojson` | 743 schools, health facilities, fire stations and police stations inside the Valencia boundary outline, from OpenStreetMap | `python3 -I scripts/fetch_osm_services.py` |
| `assumptions.json` | Values the model takes from published sources, one entry per value with key, value, unit, sentence, source, URL and access date | written by hand from the sources listed below |
| `../raw/osm_services_2026-12-06.json` | The Overpass API answer exactly as downloaded | `scripts/fetch_osm_services.py` |
| `../numbers.d/impact_assumptions.json` | Register entries for the assumptions (source kind `external`, and `calc` for converted values) | written by hand |
| `scenarios.json` | The impact model's named scenarios: each one request to the engine, written the way the twin's planner sends it | written by hand |
| `scenario_results.json` | Per scenario the exact request and the engine's answer, the files the engine read and the call ids of the toolkit inputs | `cd backend && python3 -m twin_api.impact.cli run` |
| `../numbers.d/impact.json` | Register entries for every number of the scenarios (source kind `script`, read back from `scenario_results.json`) | the same command |

## Scenarios, results and register

A number from the impact model may appear in the film or the twin only if it belongs to a named scenario in `scenarios.json` and has its entry in `data/numbers.d/impact.json`.

```
cd backend
python3 -m twin_api.impact.cli list                                   # the scenarios
python3 -m twin_api.impact.cli evaluate --scenario wetland_sh_w_07_10_moved
python3 -m twin_api.impact.cli optimize --scenario park_new_5ha
python3 -m twin_api.impact.cli run                                    # results, register fragment, API examples
python3 -m twin_api.impact.cli check                                  # runs again; exit code 1 on a difference
python3 -m twin_api.register build && python3 -m twin_api.register check
```

**Scenarios.** Each entry of `scenarios.json` has a `name` (the subject of its register ids, `valencia.impact.<name>.<measure>`), a `kind` (`evaluate` or `optimize`), a `title` for the register texts, `used_in`, and the `request` body. Two short forms of action are expanded the way the planner (`web/src/twin/planner/store.ts`) builds its actions: `{"move": "<object id>", "shift_cells": {"east": 3, "north": -2}}` is a drag of a plan object by whole cells, and `{"apply_candidate": {"scenario": "<optimize scenario>", "rank": 1}}` is a click on an optimizer candidate. Missing fields get the planner's values: the engine's baseline key, weight 1 for every weighted group, `include_cells` true, `top_k` 5, `min_separation_m` 500. The scenario `plan_unchanged` (no action) gives today's and the plan's value of every parameter (`valencia.impact.baseline.<parameter>.today` and `.plan`). A scenario lists only parameters that it changes; an unchanged parameter keeps the baseline's plan value.

**Reproducibility.** The engine draws no random numbers, so the same inputs give the same answers and the command needs no seed. `run` records every repo file the engine opens while it runs (`sys.addaudithook`) and lists them under `inputs`; the call ids come from the parameters' receipts and from the file names of the toolkit downloads in `data/raw/`. `check` runs every scenario in a fresh process again and compares the results, the fragment and the examples; only the measured run time (`elapsed_ms`) is left out, and it has no register entry. A film or twin view should therefore not show run times.

**API examples.** `run` also writes `contracts/examples/impact-*.json`, each from one engine call; the key `_generated` names the command and the scenario (`examples` in `scenarios.json` picks them). The objects example keeps the first object of each type and says so in `_generated.trimmed`.

**Adding a scenario for the film.** Add an entry to `scenarios.json`, run `run`, then `register build` and `register check`, and commit the scenario, the results, the fragment, `data/numbers.json` and the examples together. To show the same numbers in the twin, the twin has to send the scenario's request from `scenario_results.json`, for example by loading the scenario instead of dragging by hand.

## Services from OpenStreetMap

**Source.** OpenStreetMap through the Overpass API instance `https://overpass-api.de/api/interpreter`, downloaded on 2026-12-06 at 04:47 UTC. The answer states the OSM database state `timestamp_osm_base` 2026-12-06T04:46:36Z. Raw answer: `data/raw/osm_services_2026-12-06.json` (433,022 bytes, sha256 `3ff3329126e9f13a5f4075b50141111b5b990a10cc8e367f2a25283b28082086`).

**Licence and attribution.** Data (c) OpenStreetMap contributors, available under the Open Database License (ODbL) 1.0, https://www.openstreetmap.org/copyright. Any map, film frame or page that shows these points carries the line "(c) OpenStreetMap contributors".

**Query.** The bounding box is the extent of `data/boundary.geojson` (west -0.4325512, south 39.2784496, east -0.2727165, north 39.566609):

```
[out:json][timeout:180][bbox:39.2784496,-0.4325512,39.566609,-0.2727165];
(
  nwr["amenity"="school"];
  nwr["amenity"~"^(clinic|doctors|hospital)$"];
  nwr["healthcare"];
  nwr["amenity"="fire_station"];
  nwr["amenity"="police"];
);
out center tags;
```

**Method.** Nodes keep their position; ways and relations are reduced to the centre Overpass reports (`out center`). A point is kept when it lies inside the boundary outline of `data/boundary.geojson` (ray casting over the four outline parts). That outline is the simplified preview of the toolkit boundary `e39384d8b7900f24`, so points within some tens of metres of the city limit can fall on the wrong side.

**Properties.** `kind`, `name` (the OSM `name` tag, `null` when missing), `osm_id`, `osm_type` (`node`, `way` or `relation`), and `tag`, the OSM tag that set the kind. The feature id is `<osm_type>/<osm_id>`.

| `kind` | OSM tags | Inside the boundary | In the bounding box |
|---|---|---|---|
| `school` | `amenity=school` | 214 | 376 |
| `health` | `amenity=clinic` (72), `amenity=hospital` (28), `amenity=doctors` (18), `healthcare=centre` (5), `healthcare=clinic` (1), `healthcare=doctor` (1) | 125 | 180 |
| `health_other` | every other `healthcare=*` value: pharmacy (242), dentist (72), physiotherapist (17), psychotherapist (11), laboratory (5), optometrist (5), and 15 points with eight other values | 367 | 472 |
| `fire_station` | `amenity=fire_station` | 6 | 9 |
| `police` | `amenity=police` | 31 | 66 |

An element that matches several kinds gets the first of `fire_station`, `police`, `health`, `school`, `health_other`. Of the 743 points, 463 are nodes, 268 ways and 12 relations.

**What to use for the parameters.**

- `services.health_share` (walk radius to primary care): the `health` kind mixes public primary care, hospitals and private clinics. 36 of the 125 `health` points are public primary care centres by name (`Centre de Salut`, `Centro de Salud` or `Consultori`). Filter on that name pattern for primary care, or use all of `health` and say so. `health_other` (mostly pharmacies and dentists) is not primary care.
- `services.school_share` (walk radius to a primary school): `amenity=school` covers infant and primary schools, secondary schools and vocational centres. Only 30 of the 376 schools in the bounding box carry `isced:level`, so the file does not separate primary schools; the share computed from all 214 schools overstates primary school access.
- `services.fire_share`: the 6 fire station points are Parc Central, Parc Oest, Parc Campanar, Parc Zona Nord, and two points at El Saler (Parque de Bomberos El Saler and Retén de Bomberos del Saler).

**Limits.** Each OSM element is one point, so a facility mapped as several elements counts several times (the seven towers of Hospital La Fe are seven `health` points); coverage shares are not affected, counts are. Services just outside the boundary also serve residents near the city limit; they are in the raw answer (the bounding box column above) but not in `services.geojson`. OpenStreetMap is complete only as far as volunteers have mapped it.

**Rebuild.** `python3 -I scripts/fetch_osm_services.py` downloads again and writes a new dated raw file. `python3 -I scripts/fetch_osm_services.py --raw data/raw/osm_services_2026-12-06.json --endpoint https://overpass-api.de/api/interpreter` rebuilds `services.geojson` from the saved answer.

## Assumptions

Each value was read in the source document itself (full text, or the table it sits in), on 2026-12-06. `assumptions.json` holds the sentence, source and URL per key; the register fragment `data/numbers.d/impact_assumptions.json` carries the same values as `external` entries, so `register check` covers them.

| Key | Value | Source and place in it | Kind of source |
|---|---|---|---|
| `park_cooling_distance_m` | 350 m | Aram et al. 2019, Heliyon 5(4):e01339, abstract and section 3: parks above 10 ha cool by 1 to 2 °C over 350 m from the boundary | narrative review, field and satellite studies |
| `park_cooling_min_area_ha` | 10 ha | same sentence of Aram et al. 2019 | narrative review |
| `park_cooling_delta_c` | 0.94 °C | Bowler et al. 2010, Landscape and Urban Planning 97(3):147-155, section 4.1, p. 149: mean daytime difference, 95 % CI 0.71 to 1.16 °C, 26 effect sizes from 16 studies | systematic review with meta-analysis |
| `embodied_co2_kg_per_m2_new_residential` | 335 kg CO2e/m² GFA | Röck et al. 2020, Applied Energy 258:114107, section 3.1, p. 7: 6.7 kg CO2e/m² and year for new residential buildings to current energy rules, normalised to a 50-year study period (section 2.2.1), so 6.7 x 50 = 335 | systematic review of 238 LCA cases |
| `embodied_co2_kg_per_m2_residential_eu_benchmark` | 591 kg CO2e/m² GFA | Röck et al. 2022, Towards embodied carbon benchmarks for buildings in Europe #2, section 3.2.1 and Table 6: mean of 634 residential cases in BE, DK, FI, FR and NL, modules A1 to C4 without operational energy | European benchmark report |
| `school_walk_radius_m` | 300 m | Ministerio de Fomento and Agencia de Ecología Urbana de Barcelona 2012, Guía metodológica ... sostenibilidad en el medio urbano, indicator CHS.07.41 Proximidad a equipamientos, table on p. 438, row Primaria | Spanish national indicator system (recommended threshold, not binding law) |
| `health_walk_radius_m` | 600 m | same table, row Centro de salud / Centro de urgencias | Spanish national indicator system (recommended threshold) |

Notes on the choices:

- **Park cooling.** Bowler et al. (2010) give no pooled cooling distance; their narrative cites about 500 m around two parks in Singapore and up to 1 km at night around one 156 ha park in Gothenburg, and on p. 154 they state that a minimum size threshold is not established. Aram et al. (2019) give one distance with the park size it belongs to, so both come from there. Their 10 ha marks the size class with the longest cooling reach, not a size below which parks do not cool; a model that gives no cooling below 10 ha understates small parks. Aram et al. give the temperature drop only as a range (1 to 2 °C), so the mean is Bowler's 0.94 °C.
- **Embodied carbon.** The key `embodied_co2_kg_per_m2_new_residential` uses Röck et al. (2020), the peer-reviewed source; the floor area is gross floor area, and its scope varies by case study (all cover at least modules A1 to A3). The EU benchmark (591) covers more modules and is kept as a second key for a sensitivity check. Neither source has Spanish cases.
- **Walk radii.** The same table appears in the earlier "Sistema de indicadores y condicionantes para ciudades grandes y medianas" (indicator Proximidad de la población a equipamientos públicos, pp. 78 to 79; copy read at https://www.upv.es/contenidos/CAMUNISO/info/U0722854.pdf). The indicator's minimum target is that more than 75 % of residents reach all five facility types at once. The table says "radio" and does not say whether that is a street or a straight-line distance. Valencian planning law (Decreto Legislativo 1/2021, Anexo XII, section 3.2) asks for a maximum of ten minutes on foot from any point of a neighbourhood to its shared facilities and gives no metres, so it does not set a value here.
- **Copies read.** The publisher pages of Bowler et al. and Röck et al. refuse automated access; Bowler was read in an archived copy of the full article, Röck et al. 2020 in the open-access copy of the KIT library (https://publikationen.bibliothek.kit.edu/1000104739/54065390), Aram et al. in Europe PMC (PMC6458494), the EU benchmark report on Zenodo.

- **Fire response radius: not added.** `fire_response_radius_m` is left out of `assumptions.json` because two of the steps from a response time to a radius have no source. Until it is sourced, `services.fire_share` stays `available: false`. What was found and read:
  - Response time: the search found no Valencian or Spanish law that sets a response time for urban areas. The Barcelona fire service charter (Carta de Servicios del SPCPEIS, Ajuntament de Barcelona, approved 22/12/2022, updated 02/07/2024, p. 4, https://ajuntament.barcelona.cat/transparencia/sites/default/files/spcpeis_20240702_carta-servicios.pdf) commits to arriving in under 10 minutes in 90 % of emergencies within the urban core, without saying whether the clock starts at the call, at dispatch or at departure.
  - Speed: the UK manual FSEC Toolkit Review (Fire Service Emergency Cover; Office of the Deputy Prime Minister, March 2006, section 4.3.6, Table 4, https://assets.publishing.service.gov.uk/media/5a795ddded915d07d35b4e58/144578.pdf) gives default fire engine speeds in cities of 27 mph on A roads, 23 on B roads and 20 on C and unclassified roads, as defaults that each service calibrates. They are speeds on roads, so they give a road distance.
  - Missing: no source quantifies how much of the 10 minutes is call handling and turnout, and none gives a factor from road distance to the straight-line distance the impact model uses. Treating all 10 minutes as driving at 20 mph (32.19 km/h) would give 5,364 m. With the 6 fire stations of `services.geojson`, that radius would put 98.6 % of today's residents (`population_today` of `plan/cells.csv`, straight-line distance from cell centre to the nearest station) within reach, so the parameter would hardly vary between scenarios even if both missing steps were sourced.

## Toolkit export plan

Checked against the call log on 2026-12-06 (245 lines, data version `2026-12-02b`) and `list_layers` `e4ed8844b6adfe00` (`data/layers.json`).

**Solar yield per cell: already exported, no new call needed.** `solar_pvout` (kWh per kWp per day, native grain 1,000 m) is a band of `export_grid` `28b471bd4bc88dc6` for the boundary ref `e39384d8b7900f24` at `cell_m` 100 (`data/raw/28b471bd4bc88dc6_export-grid-land-cover-elevation-slope-s.tif`). It holds a value for all 19,219 cells of the plan grid, 605 distinct values between 4.414 and 4.538, resampled from the 1 km source. An export at a smaller `cell_m` would only resample the same 1 km data again. The impact model can read the band per cell with `twin_api.grid.read_grid`, as `systems/energy.py` does. `solar_ghi` (native grain 250 m) is in `9c59901d217b616d`.

**Heat finer than 27.8 km: not available in the toolkit.** The two heat layers that are available, `hot_days` (in `6b9539797ece4388`) and `cooling_degree_days` (in `28b471bd4bc88dc6`, 9 distinct values over the city), both have a grain of 27,800 m. `street_heat` is listed as pending ("a PangeAI dataset or an Earth Engine read; becomes heat's zone when it lands"). The finer layers that relate to heat are land cover (10 m), tree height (10 m) and greenness (250 m), which the repo already uses.

**Calls to make when the PangeAI server is authorized.** The `pangeai` MCP server was not authorized in the session that wrote this file, so no toolkit call was made here. The calls are:

1. `list_layers` with `{}`, to see whether `street_heat` has landed since data version `2026-12-02b`.
2. If `street_heat` is listed with `available: true`: `export_grid` with `{"area": {"shapes_ref": "e39384d8b7900f24"}, "layers": ["street_heat"], "cell_m": 100}`.

Both calls go through the call log hook in `.claude/settings.json` (server `pangeai` or the claude.ai connector); the hook saves the export in `data/raw/` under its call id. Then run `python3 -I scripts/catalog.py`.
