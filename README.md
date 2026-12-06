# Valencia: The Living City

Submission of team Elias Hühne, Peter Rohlfs and Johannes Schwab to PangeAI's challenge "Utopia vs the Earth" at the TUM.ai Summit hackathon in San Francisco, December 2026. Brief: https://show.pangeai.com/hackathon-brief/_v6-d8eb67d3/

The city is Valencia, Spain: boundary ref `e39384d8b7900f24`, 860,025 residents inside the boundary (`check_city`, call `9924905561477caa`). The plan moves every resident out of the counted hazard zones into safe parts of the same city that are already built on. The population of the city stays the same. The cleared land becomes green land, and a street network on today's streets avoids the zones.

Status of this draft: the city today, the boundary, the call log, the number register and the housing plan with its receipts are in place. The street network, the systems, the twin and the film are still open and marked as open below. How to run the web app, API and database is described in the last section.

## Contents

| Part | What it is | Where | How it is made again |
|---|---|---|---|
| Code | FastAPI backend with the analysis modules (Python with uv; analysis in the standard library) and the web app (React, TypeScript, Vite). `scripts/` keeps the call-log hook, repo tools and the bonus model (needs scikit-learn) | `backend/twin_api/`, `web/`, `scripts/` | see each part below; module commands run from `backend/` |
| Data | Toolkit exports, named after their call id; results derived from them. Start with `data/README.md`; `data/catalog.json` lists every data file with its source and checksum | `data/` | `python3 -I scripts/catalog.py` for the catalog; the toolkit calls in the call log and the scripts below for the data |
| City boundary | Outline of boundary ref `e39384d8b7900f24` | `data/boundary.geojson` | `uv run python -m twin_api.boundary` |
| Call log | Every toolkit call with arguments, call id, data version and full answer | `data/calllog.jsonl` | `python3 -I scripts/calllog.py sync --transcript <session.jsonl>`, or the hook in `.claude/settings.json` |
| Number register | Every number of this README, the twin and the film, with its receipt | `data/numbers.json`, sources in `data/numbers.d/`, schema in `data/numbers.d/README.md` | `uv run python -m twin_api.register build`, then `uv run python -m twin_api.register check` |
| Housing plan | Housing districts with their `read_sites` receipts, freed land, moves, rules and a per-cell table | `plan/` | `uv run python -m twin_api.plan.build`; check with `uv run python -m twin_api.plan.verify --ref 44e956830d55e268 --saves a0b06b473997ecca,9b19979eb334a073,59b60275c55592e9` |
| Street network | Network on today's streets that avoids the zones | open | open |
| Systems | Power for the cooling demand, transit, shade and shelters | `systems/` (contract in `systems/README.md`), modules in `backend/twin_api/systems/`; served as layer `systems.sites` | `uv run python -m twin_api.systems.<energy, shade, shelters, transit>`, then `uv run python -m twin_api.systems.sites` |
| Bonus model | Satellite model that finds buildings, building sites, parks and liveable areas in the zones | `scripts/bonus/README.md`, `data/bonus/valencia/` | see `scripts/bonus/README.md` |
| Twin | 3D twin of Valencia in the browser with all worst cases | `web/` (open: the 3D layers are being ported into the web app) | `docker compose up --build -d --wait`, then http://localhost:5173 |
| Platform | Web app, API and database of the multi-city twin | `web/`, `backend/`, `compose.yaml`, `ARCHITECTURE.md` | see the last section |
| Film | One minute, recorded in the twin | open | open |

## Today and with the plan

The plan is saved as one shapes ref, `44e956830d55e268` (`plan/verification.json`). The declared `residents` of all its housing polygons add up to 860,025, the population of the city today, so everyone stays in Valencia.

The table gives the residents and the built area (footprint, as GHSL measures it) in each counted zone. The today columns are check_city's numbers for the worst cases of the brief (call `9924905561477caa`). For the plan, the residents in a zone are the declared residents of each housing polygon times the polygon's share in the zone, summed over all polygons; `read_sites` returns both for every polygon, and the built area is counted the same way. All 128 housing polygons of the plan were read back with `read_sites` (`plan/verification.json`), and none lies outside the boundary. Heat counts the whole city as one zone (`city_wide` in check_city), so it is neutral in the comparison and not in the table. Earthquake shaking is compared through the liquefaction zone.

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

Between 110,419 and 111,526 residents live in at least one counted zone today, about 111,000 (`twin_api.grid` on the 100 m grid of call `6b9539797ece4388`; the two bounds differ because zones overlap within a cell). The city has 18,329,360 m² of built surface on the same grid.

## The city today

- The old bed of the Turia lies in the river flood zone. Beside the Ciutat de les Arts i les Ciències the 1-in-500-year flood stands 3.01 m deep (`read_sites`, call `ef05635ff47b6ea2`).
- If every street segment that passes through a 100 m cell lying mostly inside a counted zone is closed, today's street network splits along the old riverbed. The larger part, north of the riverbed, holds 355,624 of the 696,433 residents on safe cells (51 %); the second part, south of it, holds 312,692 (45 %). Segments that cross a zone over a short distance with both ends outside it are kept as bridges, and footpaths are left out (`twin_api.network`).
- Built cells outside every counted zone hold 145 residents per hectare today. If all residents of the city lived on them, it would be 179 per hectare (`twin_api.network`).
- In the flood of October 2024 the control room of Valencia's metro at València Sud was destroyed ([Valencia Plaza, November 2024](https://valenciaplaza.com/valenciaplaza/fgv-trabaja-en-replicar-un-puesto-de-mando-mientras-reconstruye-el-arrasado-por-la-dana)). The regional government is spending 34 million euros on rebuilding the València Sud site with its control room, workshops and offices ([Valencia Plaza, March 2025](https://valenciaplaza.com/valenciaplaza/comarca-y-empresa/la-generalitat-destina-34-millones-de-euros-a-reconstruir-el-puesto-de-mando-y-talleres-de-valencia-sud)).
- Today the city has 6,283 ha of green land, and its biomass holds 29,228 t of carbon (`check_city`, call `9924905561477caa`).

## Housing plan

`plan/` holds the plan as GeoJSON: housing districts with their declared residents, built area and `read_sites` receipt, the freed land and the moves between blocks. The rules are in `plan/plan_meta.json`: everyone in a cell that touches a counted zone moves; residents move only onto safe cells that are already built and not green; a density cap limits the move-ins.

- 128 housing districts hold all 860,025 declared residents. With the plan, 0 residents live in a counted zone (table above).
- 169,936 residents move: 163,279 because their cell touches a counted zone and 6,657 because their cell lies partly outside the city boundary. The mean move is 1,798 m; the longest is 16,479 m, from El Perellonet in the south of the city.
- For 5,484 residents the nearest safe built-up cell inside the boundary is ten to fifteen kilometres away, and for 2,581 it is more than fifteen kilometres away. These residents live in the south of the city; there is no safe built-up land closer to them inside the boundary.
- The density cap for move-ins is 313.5 residents per hectare, the 90th percentile of Valencia's populated interior cells today. No receiving cell goes above it. 924 safe cells are denser than the cap already today; they keep their residents and take nobody new.
- The freed land covers 40.35 km² and holds 6,428,291 m² of built footprint today.

All plan numbers are in the register under `valencia.plan.`; `twin_api.plan.numbers` writes them from `plan/verification.json` and `plan/plan_meta.json`.

## Street network (open)

The name of the project comes from a 2010 experiment: researchers placed oat flakes for the slime mould *Physarum polycephalum* at the positions of Tokyo and the towns around it, and the mould grew a network similar to the Tokyo rail system (Tero et al., [Science, 2010](https://doi.org/10.1126/science.1177894); summary in [Wikipedia, Physarum polycephalum](https://en.wikipedia.org/wiki/Physarum_polycephalum)). The network model applies a rule of this kind to Valencia's streets, with the residents as food sources and the hazard zones as blocked ground. The model and its numbers (crossings over the old riverbed, parts after the plan, districts cut off) are being built. Today's split is described above.

## Systems (open)

Modules in `backend/twin_api/systems/` write one GeoJSON per system to `systems/` (power for the cooling demand, transit, shade, shelters); `systems/README.md` describes the files and their contract. Their numbers go to the register under `valencia.energy.`, `valencia.shade.`, `valencia.shelters.` and `valencia.green.`. The main numbers of each system follow here once its fragment passes `uv run python -m twin_api.register check`.

## Bonus model

`scripts/bonus/README.md` describes the model, its validation and its finds: a classifier that reads only a Sentinel-2 scene of Valencia and reports buildings, building sites, parks and liveable areas inside the counted zones. It reports 15 finds, each with an evidence card in `data/bonus/valencia/finds/` and a `read_sites` receipt that places its evidence point in the claimed zone and inside the boundary (call `b9b210ba610e0c56`). On blocks the model never saw in training, its confident predictions have a precision of 94.7 % for buildings, 91.2 % for park vegetation and 99.1 % for liveable areas (`data/bonus/valencia/metrics.json`; the confidence threshold and the validation are described in `scripts/bonus/README.md`).

## Twin (open)

The twin is a 3D view of Valencia in the web app (`web/`). It shows the city today, plays the worst cases, switches between today and the plan, and shows each number with its receipt. It gets every layer, number and receipt from the API, which reads them through one data source (see Run it below). Open: the 3D layers are being ported into the web app; the hosted address is not decided yet.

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

- **River flood and the Turia diversion.** The river flood layer is a global model with 90 m cells (JRC global river flood hazard, baseline 1979 to 2016). It puts the old Turia bed in the zone, 3.01 m deep beside the Ciutat de les Arts i les Ciències. After the flood of October 1957 the river was moved to a new channel south of the city (Plan Sur); the old bed is now the Turia Gardens. [Wikipedia, 1957 Valencia flood](https://en.wikipedia.org/wiki/1957_Valencia_flood) gives 1964 to 1973 for the works, [Wikipedia, Turia](https://en.wikipedia.org/wiki/Turia_(river)) gives 1969 for the completion. Our assumption: the global model does not include the diversion. We keep the toolkit's zone, because the judging counts with it.
- **Small river catchments.** The river flood layer leaves out catchments under 500 km² (`rule_source` of `flood_river` in `list_layers`). València Sud, where the flood of October 2024 destroyed the metro control room, therefore lies in no zone of the toolkit: `read_sites` gives a flood depth of 0 there for the 1-in-100 and the 1-in-500-year flood (call `155a288d6e32dd58`). Our reading: the ravines that flooded in 2024 drain catchments below this size, so the zones of the toolkit do not show that flood.
- **Heat and cooling demand.** `hot_days` and `cooling_degree_days` (2041 to 2060, SSP5-8.5) have cells of 27.8 km, so Valencia lies in only a few cells. check_city treats heat as a city-wide zone and does not compare it. The street-level heat layer `street_heat` is not available yet in the toolkit.
- **Coastal flood without defences.** The coastal zone uses a flood level of 1.52 m: the sea-level rise by 2100 (1.09 m, SSP5-8.5, 83rd percentile) plus the 1-in-1000-year storm tide (0.43 m). The layer notes say that defences are not modelled. Its elevation model has 30 m cells.
- **Soil carbon.** The layer `soil_carbon` is not available yet; check_city returns no value for soil carbon. Green land and carbon in biomass are available.
- **Building heights.** The toolkit notes that building heights in its footprint data are sparse outside the US. The building height grid with 100 m cells (GHSL 2018, mean per cell) is the other source of heights.
- **Liquefaction and landslide.** Both maps have cells of 1 km. By the rule in `list_layers`, a liquefaction zone needs high or very high susceptibility and at least 0.1 g in the toolkit's earthquake layer (`quake_pga`). Inside Valencia that layer reaches at most 0.085 g, so by this rule the city has no liquefaction zone. The liquefaction map has no value on cells where 21,453 residents live today (`twin_api.limits`), and check_city reports liquefaction as not modelled for 2.61 % of the residents. check_city counts these residents as outside the zone; because the shaking stays below 0.1 g everywhere, they would be outside it with data as well. With the plan, `read_sites` has no liquefaction data under all or part of 12 housing districts with 31,608 declared residents. For the districts in the port area it returns no liquefaction zone share at all (`plan/verification.json`). By the rule in `list_layers` (`e4ed8844b6adfe00`) these districts lie outside the zone as well, because the shaking inside Valencia stays below 0.1 g.
- **Streets at the edge of the city.** The street export of the toolkit holds only streets inside the boundary. Some housing districts, in the city's exclaves, in the north-west corner and in the south-west, are reached today only over streets of neighbouring towns. The street network model counts these districts separately, so a statement that no district is cut off refers to the districts that the network inside the boundary reaches today. The numbers follow with the network model.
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

Open the web app on [localhost](http://localhost:5173). The web server proxies the backend at [/api/v1/projects](http://localhost:5173/api/v1/projects). Only the local web port is published. Override it with `WEB_PORT` in an optional local `.env` file. The development database image uses x86 emulation on Apple Silicon.

To stop the stack and keep local data, run `docker compose down`. Inspect startup with `docker compose ps -a` or `docker compose logs migrate api worker`.

The scaffold seeds Valencia without a PangeAI login. Shared examples live in [contracts/examples/](contracts/examples/). The raw assets and receipts used by future import jobs are listed in [the fixture manifest](contracts/examples/valencia-fixture.json).

### Data source

The web app only talks to FastAPI. Behind the API, one data-source interface ([backend/twin_api/sources.py](backend/twin_api/sources.py)) answers every request. `TWIN_DATA_SOURCE` picks the implementation:

- `fixture` reads the checked-in files listed in [data/fixtures.json](data/fixtures.json). It needs no database. Add a layer by adding its file and an entry with its receipt ids.
- `postgis` reads the database that imports and jobs write to. Compose uses it by default.

Run the stack on fixtures with `TWIN_DATA_SOURCE=fixture docker compose up --build -d --wait`, or the API alone with `TWIN_DATA_SOURCE=fixture uv run --project backend uvicorn twin_api.main:app --app-dir backend`. Layers are listed at `/api/v1/projects/valencia/layers` and served as GeoJSON at `/api/v1/projects/valencia/layers/<key>`. The number register is served at `/api/v1/projects/valencia/numbers`; the viewer shows numbers only from there.

### Check changes

```sh
uv run --project backend --locked pytest backend/tests
npm --prefix web ci
npm --prefix web run build
```

[Architecture](ARCHITECTURE.md) · [Plain-language diagrams](docs/HOW_IT_WORKS.md) · [Implementation plan](docs/superpowers/plans/2026-12-05-multi-city-digital-twin.md)

<!-- numbers:ignore:end -->
