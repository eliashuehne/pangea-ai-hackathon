# Project workflow: from a city name to a revision in PostGIS

[Back to README](../README.md) · [Documentation Hub](README.md) · [API Reference](API.md)

This is how a project is created and filled with PangeAI data. Code: `backend/twin_api/projects_api.py`, `backend/twin_api/workflow/`, `backend/twin_api/pangeai/`, `web/src/app/`.

## What happens

```mermaid
sequenceDiagram
    participant Web as Web app
    participant API as FastAPI
    participant DB as PostGIS + queue
    participant Worker
    participant P as PangeAI MCP
    Web->>API: POST /api/v1/projects {name, city}
    API->>DB: project (locating), job, Procrastinate task
    Worker->>DB: claims task
    Worker->>P: find_place, check_city
    Worker->>DB: place, boundary, check (located)
    Web->>API: POST /projects/{id}/imports
    Worker->>P: export_grid x n, export_features x 7 (polls call_again)
    Worker->>DB: revision n: boundary, osm.* layers, grid files, numbers
    Web->>API: GET /projects/{id}/layers, /numbers, /assets, /city/{part}
```

| Status | Meaning | Next action in the web app |
|---|---|---|
| `new` | Seeded, never located | Find city |
| `locating` | Worker runs find_place and check_city | wait |
| `not_found` | find_place found no boundary; the message has the toolkit's hint | correct name, country or admin level |
| `located` | Boundary and check_city stored, including the two hackathon locks | Import data |
| `importing` | Worker runs the exports; the job shows the step and PangeAI's wait time | wait |
| `ready` | A revision is published | Open 3D twin, import again |
| `failed` | The job failed; a project with a revision keeps it and stays `ready` | retry |

A revision is written in one transaction and the project points at it only afterwards, so a failed import never leaves partial data. Every layer, grid file and number of a revision lists the call ids of the PangeAI calls it came from. A new revision keeps every layer, number, asset and city part of the previous revision that the import did not produce itself; only comparisons are not kept, they belong to the inputs of their own import.

## After the PangeAI exports: open data, 3D city, analysis

An import runs every stage in one job (`backend/twin_api/workflow/pipeline.py`) and publishes them in the same revision:

1. **PangeAI exports** (`workflow/recipe.py`): `list_layers` first, then the grids and features, then `find_scenes` for a Sentinel-2 scene.
2. **Open data for the gaps** (`twin_api/opendata/`). PangeAI is the preferred source (Elias, 2026-12-06). An adapter only fetches data the toolkit does not have; an adapter that stands in for a PangeAI layer names it in `replaces` and is skipped when `list_layers` reports that layer available.
   - `OsmAdapter`: OpenStreetMap through Overpass, layers `osm.amenities` (hospitals, schools, fire stations, shelters and other services), `osm.parks`, `osm.transit_stops`, `osm.transit_routes`, `osm.trees`. ODbL 1.0.
   - `OpenMeteoAdapter`: ERA5 daily temperatures 1995 to 2024 at the city centre, numbers `climate.*`. CC BY 4.0.
   - `AirQualityAdapter`: CAMS air quality of the last 92 days, numbers `air.*`; replaces PangeAI `air_quality`, which `list_layers` reports unavailable today. CC BY 4.0.
   - `CatastroAdapter` (Spain only): Catastro INSPIRE buildings of every municipality covering the project (DG del Catastro, free use with attribution). Layer `es.catastro.buildings` (use, dwellings, floor area, year built, floors), asset `catastro.parts` (building parts with floor counts) and numbers `catastro.*`. The city build keeps the PangeAI footprints and takes the height from the Catastro part under each footprint when the export has no height or floor count.
   - `PnoaOrthoAdapter` (Spain only): PNOA orthophotos of IGN (CC BY 4.0 scne.es) through WMS: a far and a city image, and 25 cm tiles over 3 km x 3 km around the densest built-up area of the PangeAI buildings. They replace the Sentinel-2 image as the `ortho` city part.
   - LiDAR (Spain): CNIG serves PNOA-LiDAR only behind a reCAPTCHA, so the tiles are downloaded by a person and placed in the worker's inbox (`twin_api/lidar/manual.py`); the import builds the 3D Tiles point cloud and the terrain grid from them.
3. **3D city** (`twin_api/city/build.py`, `build_parts` with `inputs_from_import`): buildings, roads, trees and hazard grids from the revision's own exports, written to `revision_city_parts`. OSM tree points replace the synthetic trees when the OSM adapter found any. The aerial image is cut from the `find_scenes` Sentinel-2 scene with HTTP range requests (`workflow/imagery.py`) and stored as part `ortho/sentinel2.png`.
4. **Analysis** (`twin_api/analyze/`): exposure per hazard (cross-checked against check_city), buildings and services in hazard zones, green-space access and heat priority. Numbers `<project>.analysis.*`, layers `analysis.buildings_at_risk`, `analysis.services_at_risk`, `analysis.heat_priority`.

A failed stage is listed on the job's message and never fails the import; only the required PangeAI exports can.

### Receipts of open data

Every open-data request is recorded like a PangeAI call: `$CALLLOG_ROOT/data/sourcelog.jsonl` holds the request (URL, method, parameters or body, Range header), the SHA-256 and size of the answer, the licence, the attribution and the time; the answer itself is kept in `data/sources/`. Its call id starts with `src_`. The receipts table holds it with `source` set to the provider (`osm-overpass`, `open-meteo`, `open-meteo-air`, `sentinel-cogs`). A number from open data has `source.kind = "open_data"` and lists its receipts in `source.receipt_ids` (Elias decided on 2026-12-06 that such numbers may be shown, marked as non-PangeAI); a derived number has `source.kind = "derived"` and lists the receipts of all its inputs. `python -m twin_api.receipts export` merges the source log into the repo together with the call log.

`OPENDATA_MODE` selects `live`, `replay` (answers only from logged requests, no network; the tests use it) or `auto` (the default: a logged identical request is replayed, anything else is fetched).

## Where the PangeAI answers come from

`PANGEAI_TOOLKIT` selects the worker's toolkit:

- `live`: calls https://mcp.pangeai.com/mcp with the worker's OAuth token. Each call is written by `scripts/calllog.py` to `$CALLLOG_ROOT/data/calllog.jsonl` (on the `assets` volume) and its export files to `$CALLLOG_ROOT/data/raw/`, in the same format as the hook of the Claude Code sessions.
- `replay`: answers from the repo's `data/calllog.jsonl` and `data/raw/` when a finished call with the same tool and arguments was logged. No network and no login. Valencia works this way; a city nobody fetched fails at its first export with a message saying so.
- `auto` (default): `live` when the token file exists, otherwise `replay`.

## One-time PangeAI login on the oc server

Elias decided on 2026-12-06 that the worker signs in once on oc. The token is kept on the worker's private Docker volume `pangeai-auth` and refreshed by the MCP SDK. It never goes into the repo, an image, `.env` or GitHub.

```sh
ssh oc
sudo -u deploy -i
cd /srv/pangea-twin/app
docker compose -p pangea-twin -f compose.yaml -f compose.prod.yaml --env-file /srv/pangea-twin/.env \
  run --rm worker python -m twin_api.pangeai login
```

The command prints a sign-in address. Open it in the browser on the Mac, sign in with the hackathon PangeAI account and approve. The browser then tries to open `127.0.0.1:8765` and shows an error page: copy that page's full address and paste it into the terminal. On a machine with a browser, `login --listen --open` opens the page and takes the redirect itself, so nothing needs pasting; the token file can then be copied into the `pangeai-auth` volume.

## Bringing the server's receipts into the repo

Judges re-run numbers from `data/calllog.jsonl` in the repo, so calls the worker made on the server must be merged into it:

```sh
docker compose -p pangea-twin ... exec worker python -m twin_api.receipts export --into /tmp/out
docker compose -p pangea-twin ... cp worker:/tmp/out /tmp/server-receipts
# on a checkout, then commit data/calllog.jsonl and data/raw/
cd backend && uv run python -m twin_api.receipts export --from /tmp/server-receipts
```

The export appends only calls whose `tool_use_id` is not yet in the log and copies missing export files.
