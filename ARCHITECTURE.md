# Multi-city digital twin platform

[Plain-language diagrams](docs/HOW_IT_WORKS.md) · [Implementation plan](docs/superpowers/plans/2026-12-05-multi-city-digital-twin.md)

One web app for creating city projects, managing layers, drawing proposals, comparing exposure, and flying through the results. **Valencia is the first complete project.** Each project has a city boundary, a versioned baseline, and one or more proposals. The hackathon entry uses the same viewer for the live tour and the film. [Hackathon brief](https://show.pangeai.com/hackathon-brief/_v6-d8eb67d3/)

## Proposed stack

| Component | Technology | Responsibility |
|---|---|---|
| Web workspace | **React, TypeScript, and Vite** | Project selection, layer catalog, editing controls, import progress, and evidence panels. [Vite](https://vite.dev/) |
| Map editing and rendering | **MapLibre GL JS and Terra Draw** | Draw proposal geometry and render the existing and proposed city in one 3D scene. Reuse MapLibre's extrusion and camera examples. [Drawing example](https://maplibre.org/maplibre-gl-js/docs/examples/draw-geometries-with-terra-draw/) · [3D buildings](https://maplibre.org/maplibre-gl-js/docs/examples/display-buildings-in-3d/) |
| Backend API | **FastAPI** | Own projects, dataset imports, layer versions, proposal revisions, job status, analysis requests, and access to results. [FastAPI](https://fastapi.tiangolo.com/) |
| Earth data connector | **Server-side PangeAI MCP client** | Call the PangeAI tools directly from backend jobs to find city boundaries, list layers, check baseline and proposed sites, and request exports. [PangeAI toolkit](https://show.pangeai.com/hackathon-brief/_v6-d8eb67d3/#tools) |
| Background worker | **Python, Procrastinate, Rasterio, NumPy, and Shapely** | Run imports and evaluations as jobs. Procrastinate uses the same PostgreSQL instance, so the dev stack has one database to run. Reuse the baseline check as a cross-check. [Procrastinate](https://procrastinate.readthedocs.io/en/stable/) · [Rasterio](https://rasterio.readthedocs.io/en/stable/topics/masks.html) · [Baseline script](scripts/grid_stats.py) |
| Data storage | **PostgreSQL with PostGIS, Alembic, and file storage** | PostgreSQL owns projects, revisions, layer metadata, receipts, results, and queue state. PostGIS owns spatial fields such as city boundaries and proposal geometry. Use Alembic as the single migration history for the application schema. Original GeoTIFFs, raw GeoJSON, and browser-ready assets go through a storage interface backed by a persistent Docker volume locally and S3-compatible object storage when hosted. [PostGIS](https://postgis.net/) · [Alembic](https://alembic.sqlalchemy.org/en/latest/) · [S3 object storage](https://docs.aws.amazon.com/AmazonS3/latest/userguide/Welcome.html) |
| Deployment and film | **Docker Compose and PangeAI Demoreel** | Run the frontend, API, worker, and database on the Mac or a Linux host. Use the running web app for the live demo and the recorded cut. [Docker Compose](https://docs.docker.com/compose/) · [Demoreel](https://github.com/PangeAI-Inc/demoreel) |

## Backend-owned ingestion

When a user chooses **Import PangeAI data** for Valencia, the API creates an import job and returns its ID. A worker uses the project's boundary and requested layers to acquire the data. The browser can show the job's progress while the user continues working.

1. **Acquire.** The worker calls PangeAI at `https://mcp.pangeai.com/mcp` through a backend MCP client. It uses `find_place`, `list_layers`, and `check_city` to establish a baseline, and requests data with `export_grid` and `export_features`. It resumes pending calls with the same arguments and downloads the completed exports over HTTPS before their URLs expire. The backend can call these tools with structured arguments from the web app. The connector needs its own supported PangeAI OAuth authorization, with credentials stored server-side. The same ingestion path accepts the repo's saved exports and receipts while that connection is being configured. [Toolkit](https://show.pangeai.com/hackathon-brief/_v6-d8eb67d3/#tools) · [Existing exports](data/raw/) · [Call log](data/calllog.jsonl)
2. **Validate and store.** Check file type, bounds, coordinate system, band names, units, and missing-data values. Preserve original files in object storage. Register the layer version, extent, file checksum, and PangeAI receipt in PostgreSQL. Import useful editable geometry into PostGIS and generate browser-ready layers.
3. **Publish.** The API exposes the new version after its assets are ready. Retrying an import of identical content can reuse the existing version. A failed import leaves the last usable version available. Each analysis references the exact proposal revision and layer versions it used, so a refresh leaves previous comparisons reproducible.

## High-level diagram · where the work runs

```mermaid
flowchart LR
    User["Team or judge"] --> Browser["React workspace<br/>One MapLibre scene per open project"]
    Source["PangeAI MCP server"]
    Film["Demoreel<br/>Records the running viewer"]

    subgraph Deployment["Docker deployment"]
        Web["Web frontend and HTTPS entry point"]
        API["FastAPI<br/>Projects, layers, proposals and jobs"]
        Worker["Python worker<br/>Ingestion and analysis"]
        Connector["Backend MCP client<br/>PangeAI OAuth"]
        DB["PostgreSQL and PostGIS<br/>Project state, geometry, receipts and job queue"]
        Files["File storage<br/>Docker volume locally, object storage when hosted"]

        Web --> API
        API -->|"Writes state and enqueues jobs"| DB
        DB -->|"Worker claims jobs"| Worker
        Worker --> Connector
        Worker --> DB
        Worker --> Files
        API -->|"Authorizes asset access"| Files
    end

    Browser <-->|"App, requests and results"| Web
    Connector <-->|"Tool calls, checks and export URLs"| Source
    Web -->|"Viewer URL"| Film
```

Run the stack with Docker Compose on the Mac or a Linux host. Keep the API, worker, and database on a private network behind one HTTPS entry point. The ingest worker holds source credentials. The judge-facing view reads the published scenario and its prepared assets without making live calls to PangeAI. PostgreSQL and object storage retain data across container replacements. [Docker Compose](https://docs.docker.com/compose/)

## Component diagram · from import to comparison

```mermaid
flowchart TD
    Import["Import request<br/>City boundary and selected layers"]
    Acquire["Acquire<br/>PangeAI export or saved files"]
    Validate["Validate and normalize<br/>Geometry, bands, units and coverage"]
    Original["Versioned original files and map assets"]
    Catalog["Layer catalog and baseline<br/>Version, extent, receipt and checksum"]
    Edit["Browser editor<br/>Proposed geometries and occupancies"]
    Revision["Saved proposal revision"]
    Compare["Python analysis job<br/>Compare today's and proposed exposure"]
    Result["Versioned results and evidence"]
    Scene["One MapLibre scene<br/>Today, Proposal and flyover"]

    Import --> Acquire --> Validate
    Validate --> Original
    Validate --> Catalog
    Edit --> Revision
    Original --> Compare
    Catalog --> Compare
    Revision --> Compare
    Compare --> Result
    Original --> Scene
    Revision --> Scene
    Result --> Scene
```

### What the analysis measures

PangeAI's `check_city` gives today's exposure. `read_sites` measures existing exposure and hazard overlap for the sites sent to it. In the recorded Valencia test, the same geometry tagged with 0 and 5,000 proposed residents returned identical existing exposure. The worker computes **proposed exposure = baseline exposure − exposure removed + exposure added** for each comparable hazard and keeps the population balance visible. Preserve unmodeled areas as unknown and use each band in its reported unit. For example, the Valencia coastal export reports a coverage fraction. [Site experiment](data/calllog.jsonl#L57) · [Valencia export metadata](data/calllog.jsonl#L38)

The first analysis uses PangeAI's modeled hazard zones to compare the two layouts. Modeling how a new seawall changes water flow would be a separate analysis job with its own model, inputs, and evidence.

## Team of three · ownership and interfaces

Keep one repository and three work areas. The API and worker can share a Python package and database, with separate processes and clear module ownership.

| Owner | Work area | Owns | Handoff |
|---|---|---|---|
| 1 · Web | `web/` | Project workspace, MapLibre scene, Terra Draw editor, layer controls, job progress, and flyover. | Sends proposal GeoJSON and analysis requests. Renders API-provided layer manifests, numbers, and evidence. |
| 2 · API and platform | `backend/api/` and local deployment | FastAPI contracts, project access, PostGIS schema and migrations, job submission and status, file access, Compose, and PangeAI MCP/OAuth connection. | Provides a typed API and a callable PangeAI connector to the worker. Owns integration changes to the shared schema. |
| 3 · Geospatial pipeline | `backend/worker/` | Export ingestion, band validation, map asset generation, exposure math, and evidence output. | Accepts project, revision, and layer identifiers. Produces validated layer versions and reproducible results. |

Agree on three payloads first and save a Valencia example of each. **OpenAPI** documents the HTTP contract. Use the same example JSON for frontend mocks and backend integration checks.

| Payload | Contents |
|---|---|
| **Layer manifest** | Project ID, immutable layer version, scenario, units, bounds, browser-ready asset URL, and receipt. |
| **Proposal revision** | Project and baseline IDs, GeoJSON in longitude/latitude, stable change IDs, and planned resident or footprint attributes where applicable. |
| **Job and result** | Job ID and state (`queued`, `running`, `succeeded`, or `failed`). For a completed evaluation, include the proposal revision, layer versions, today/proposed exposure, missing coverage, and evidence references. |

The browser talks to the API only. The API owns project state and permissions. The worker owns geospatial processing. Both backend processes use the same persistent records, so an import can finish after someone closes the tab.

## Local development and first integration check

- **One startup path.** A root Docker Compose configuration starts the web app, API, worker, and PostGIS, with persistent volumes for the database and files. Run migrations once before API and worker startup. Use local hot reload, a shared `.env.example` with placeholder values, and lockfiles for the Node and Python dependencies. Verify the chosen Linux images on Apple Silicon and the deployment host. [Docker Compose](https://docs.docker.com/compose/)
- **A credential-free Valencia fixture.** Seed a project from the checked-in boundary lookup, baseline, a small set of layers, and receipts. The frontend can begin with the example responses. The worker can develop against the saved GeoTIFFs. Live PangeAI OAuth is needed only for the separate live-import check. [Existing exports](data/raw/) · [Valencia baseline](data/derived/valencia_exposure_100m.json)
- **One end-to-end check.** From a clean start, open Valencia, show a flood layer, save a proposal revision, run an evaluation, and display the result and receipts in the flyover. Verify that a failed import leaves the current layer available and that repeating an evaluation with the same inputs reproduces its figures. CI checks the frontend build, the API contract, and the worker's baseline and unknown-coverage handling.
