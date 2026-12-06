# Project workflow: from a city name to a revision in PostGIS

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

A revision is written in one transaction and the project points at it only afterwards, so a failed import never leaves partial data. Every layer, grid file and number of a revision lists the call ids of the PangeAI calls it came from.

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

The command prints a sign-in address. Open it in the browser on the Mac, sign in with the hackathon PangeAI account and approve. The browser then tries to open `localhost:8765` and shows an error page: copy that page's full address and paste it into the terminal. On a machine with a browser, `login --listen --open` opens the page and takes the redirect itself, so nothing needs pasting; the token file can then be copied into the `pangeai-auth` volume.

## Bringing the server's receipts into the repo

Judges re-run numbers from `data/calllog.jsonl` in the repo, so calls the worker made on the server must be merged into it:

```sh
docker compose -p pangea-twin ... exec worker python -m twin_api.receipts export --into /tmp/out
docker compose -p pangea-twin ... cp worker:/tmp/out /tmp/server-receipts
# on a checkout, then commit data/calllog.jsonl and data/raw/
uv run --project backend python -m twin_api.receipts export --from /tmp/server-receipts
```

The export appends only calls whose `tool_use_id` is not yet in the log and copies missing export files.
