# Multi-city digital twin implementation plan

> **For agentic workers:** Use the subagent-driven-development or executing-plans skill to implement these tasks. Checkboxes track work after this plan is approved.

**Goal.** Deliver a web workspace where the team can import a city's Earth data, draw proposals, calculate before-and-after exposure, and demonstrate the published redesign in 3D.

**Architecture.** One repository and one deployable stack. A React browser app talks to FastAPI. A separate Python worker runs import and evaluation jobs using the same PostgreSQL instance. PostGIS holds queryable geometry, with files in a storage volume locally and S3-compatible storage when hosted. Each project and proposal is versioned. One MapLibre scene renders both Today and Proposal.

**Stack.** React, TypeScript, Vite, MapLibre GL JS, Terra Draw, FastAPI, Pydantic, SQLAlchemy, Alembic, PostgreSQL/PostGIS, Procrastinate, Rasterio, NumPy, Shapely, and Docker Compose.

**References.** [Architecture proposal](../../../ARCHITECTURE.md) · [Plain-language diagrams](../../HOW_IT_WORKS.md) · [Hackathon brief](https://show.pangeai.com/hackathon-brief/_v6-d8eb67d3/)

## Scope and first demo

- Build the first complete project for Valencia. Project creation accepts another city boundary and import bundle so the same pipeline can be used for another city.
- First vertical slice: seed Valencia from the repo, show the 500-year river flood, draw or load a relocation proposal, evaluate it, and inspect the evidence in the 3D viewer. After it works, add the other applicable worst cases and the complete hackathon design.
- Use the recorded PangeAI population, boundary, and exposure as the baseline. Projects must keep the existing population within the chosen boundary. Distinguish modeled zero, partial coverage, and missing data.
- Use one versioned baseline and proposal revision per evaluation, with no implicit refresh. A published demo is a snapshot served by the same web app with a read-only interface. Live provider calls happen in background jobs.
- Use PangeAI's hazard scenarios for exposure comparisons. Recomputing floods after terrain or defense changes would require a separate model. Keep video production separate from the implementation critical path.

## Three owners and parallel work

| Owner | Owns | Starts with | Delivers |
|---|---|---|---|
| 1 · Web | `web/` | Agreed mock payloads and a small set of Valencia display assets | Projects and layers UI, drawing, evaluation status, evidence cards, published tour |
| 2 · API and platform | `backend/api/`, shared models and migrations, root deployment | Contracts and fixture metadata | Project access, catalog and revision lifecycle, job/status API, storage access, provider connector, local and hosted stack |
| 3 · Geospatial worker | `backend/worker/`, transform and evaluation tests | Checked-in raw exports and site receipts | Import validation and map preparation, exposure computation, reproducibility and evidence |

Agree on Task 1 together. Owners then work in parallel on their paths. Owner 2 reviews changes to shared persistence and contracts, Owner 3 reviews any change to evidence semantics, and Owner 1 reviews browser-visible contract changes. Integrate one project and one hazard before widening scope.

## Contracts to agree on before coding

Use FastAPI's OpenAPI document as the HTTP contract. Put one committed JSON example of each payload in `contracts/examples/`. CI compares changes in the schema and examples, so the browser and worker can start against the same shapes.

| Operation | Proposed API | Input and output |
|---|---|---|
| Projects | `GET /api/v1/projects`, `POST /api/v1/projects` | Create a named project from a city boundary or saved boundary reference. Return project ID, display name, and boundary. |
| Import | `POST /api/v1/projects/{project_id}/imports` | Accept the project-scoped source, requested layer keys, and fixture or boundary reference. Return HTTP 202 with a job ID. Job access uses the same project authorization. |
| Layer catalog | `GET /api/v1/projects/{project_id}/layers` | Return ready layer versions with layer key, units, bounds, asset references, coverage, and receipt IDs. Include the baseline snapshot ID. |
| Save proposal | `POST /api/v1/projects/{project_id}/proposals`, `POST /api/v1/projects/{project_id}/proposals/{proposal_id}/revisions` | Store a new immutable revision from baseline ID, GeoJSON, and typed feature properties. Return proposal and revision IDs. |
| Evaluate | `POST /api/v1/projects/{project_id}/evaluations` | Accept proposal revision ID and baseline snapshot ID. Return HTTP 202 with a job ID. |
| Read job and result | `GET /api/v1/projects/{project_id}/jobs/{job_id}`, `GET /api/v1/projects/{project_id}/evaluations/{evaluation_id}` | Job states are queued, running, succeeded, and failed. A successful evaluation returns per-hazard baseline and proposal exposure, coverage, input versions, methodology, and evidence references. |
| Publish and present | `POST /api/v1/projects/{project_id}/publications`, `GET /api/v1/publications/{publication_id}` | An editor selects a successful evaluation and a list of tour stops. Public read access serves the chosen snapshot and only the approved display assets. |

**Data model.** A project owns its boundary and proposal revisions. A baseline snapshot points to its boundary, the authoritative baseline result, and immutable layer versions. A layer version points to raw file and prepared asset records with checksums, provider, source version, geometry extent, units, and receipt. An evaluation binds the baseline snapshot, proposal revision, and algorithm version. A publication binds a completed evaluation and its exact display assets. Geographic API data uses GeoJSON longitude/latitude ordering. Use an appropriate projected CRS for area, distance, and footprint calculations.

**Job interface.** Pass project-scoped identifiers to jobs, then resolve files and records in the worker. Use application-owned job status records with a queue reference. Key imports by source and acquisition inputs, and key evaluations by baseline, revision, and algorithm version. Retries should reuse identical artifacts or results. Mark a layer ready only when the file and its metadata are available. An interrupted job leaves the last published version readable.

## Task 1 · Shared contracts and Valencia fixture

**Owners:** All three, with Owner 2 maintaining HTTP contracts.

- [ ] Commit examples for the project, layer catalog, proposal revision, job state, evaluation, and publication. Include one known-zero hazard and one unmodeled hazard.
- [ ] Make a fixture manifest that points to existing files and receipts. Use Valencia boundary reference `e39384d8b7900f24`, baseline receipt `9924905561477caa`, 100 m grid receipt `6b9539797ece4388`, and site experiment receipt `80c57338d4b30dcc`. Use the boundary preview for display until the exact submission geometry is obtained and reconciled. Keep the official saved reference authoritative for checks.
- [ ] Specify an illustrative proposal fixture for automated tests and label it as such. Use measured results from the logged site experiment to test interpretation of the provider response, with explicit assumptions for any proposed allocation. Keep the mock evaluation separate from the actual Valencia design.
- [ ] Review the existing [Valencia housing draft](../../../plan/plan_meta.json) and its [move list](../../../plan/moves.json) as candidate inputs for the actual design. Validate the geometry, capacity, and exposure claims before using them in the demo.
- [ ] Verify frontend and backend can parse the examples and worker tests can locate all inputs from a repository-relative root.

## Task 2 · Local stack, data model, and API

**Owner:** 2. **Paths:** root `compose.yaml`, `backend/api/`, and shared backend models and migrations.

- [ ] Write API tests for project-scoped access, immutable revision IDs, job submission, and read-only publication. Include a test that a proposal or job ID from another project is rejected.
- [ ] Define Compose services for web, API, worker, and PostgreSQL/PostGIS. Run migrations as a one-shot startup dependency. Use named volumes for the database and locally served files. Keep Postgres private to the stack. Provide `.env.example` with fixture mode as the default, one root startup command, and logs that identify jobs without printing credentials or signed URLs.
- [ ] Use Alembic for application migrations. Start Procrastinate in a separate worker process backed by PostgreSQL. Make the API own authorization and queue only the import and evaluation operations it exposes. Add readiness checks for the database and API.
- [ ] Use the same storage interface with a Docker volume in local development and S3-compatible storage in a hosted deployment. Keep raw assets and evidence private by default. Expose only prepared assets and approved evidence referenced by a publication.
- [ ] For hosted team access, use one configured editor workspace behind the host's authentication. Authenticate writes and reads of drafts. Serve a read-only publication route for judges, scoped to an explicitly published snapshot. Keep editor credentials and MCP credentials server-side.
- [ ] Verify a clean local start, project creation, proposal revision saving, polling of job status, and published snapshot reads without PangeAI credentials.

## Task 3 · Data import and the MCP connector

**Owners:** 2 for the provider interface and authorization, 3 for ingest and asset outputs. **Paths:** `backend/connectors/` and `backend/worker/`.

- [ ] Define a provider interface that supplies a boundary, catalog metadata, city check, site checks, and downloadable artifacts. Implement the checked-in Valencia fixture first so ingestion can run while live authorization is being configured.
- [ ] Write fixtures for successful imports, a pending response, an expired link, duplicate data, and invalid raster metadata. Confirm a failed refresh leaves the previous ready layer version and all earlier publications accessible.
- [ ] Connect the worker to `https://mcp.pangeai.com/mcp` with server-side OAuth. Use `find_place`, `list_layers`, `check_city`, `export_grid`, `export_features`, and `read_sites` for the core path. Resume pending calls with identical arguments and respect the server's delay. Download files immediately and reacquire an expired download through the provider. Store provider receipts and redacted evidence.
- [ ] Validate geometry, band names, units, NoData, coordinate system, and expected extent. Store original bytes and checksums. Build a renderer-ready GeoJSON layer and georeferenced hazard overlay for the first slice, then run the same process for other layers. Record original units and distinguish display resampling from the scoring grid.
- [ ] Smoke-test a small live import and a site check after backend OAuth is configured. Confirm credentials can be refreshed in the target hosting environment. If direct OAuth is unavailable, keep the app usable through fixture and saved-export imports, and report live ingestion as pending.

## Task 4 · Exposure evaluation

**Owner:** 3. **Paths:** `backend/worker/` and worker tests.

- [ ] Reproduce the recorded rounded Valencia baseline of 860,025 residents, with 83,230 river-flood, 13,808 coastal-flood, and 33,610 wildfire exposures. Use the authoritative `check_city` result and compare against the checked-in grid calculation. Treat the documented coastal share as a fraction and preserve missing coverage. [Baseline and bands](../../../data/derived/valencia_exposure_100m.json)
- [ ] Validate disjoint retirements and additions, city-wide resident balance, and in-boundary placement. For the first slice, use non-overlapping full retirement zones and receiving housing sites with assessed occupancy. A retirement deducts only the existing residents and footprint documented as removed. Keep retained stock in the baseline.
- [ ] Calculate each comparable hazard independently as **baseline exposure − removed exposure + added exposure** for residents and horizontal built m². Use measured existing stock for removals. For additions, apply the zone to the proposed allocation and record any explicitly assumed uniform allocation across a partially overlapping polygon. Unknown coverage stays unknown. Display citywide heat as a separate planning input.
- [ ] Test population conservation, a full move outside a hazard, a partial overlap, a zero baseline, missing coverage, an overlapping or outside-boundary edit, and a re-run after layer refresh. The test for the recorded site experiment checks that changing the proposed resident property leaves measured existing stock unchanged.
- [ ] Store outputs with the exact input versions, algorithm version, and evidence IDs. Run worker tests with fixture mode and no MCP login.

## Task 5 · Browser workspace and 3D tour

**Owner:** 1. **Path:** `web/`.

- [ ] Build project selection, layer controls, proposal editing, and the result panel against the agreed example payloads. Allow multiple projects in the UI while keeping Valencia as the seeded example.
- [ ] Render both states with one MapLibre map. Use Terra Draw for proposal geometry and React forms for occupancy and project metadata. The hazard controls change the visible overlays and the evidence panel. Mark inferred display heights and missing coverage clearly.
- [ ] Connect import and evaluation progress to the job API. Keep the last valid view while a job runs or fails. A new edit that differs from the last evaluated revision visibly needs re-evaluation before it can be published.
- [ ] Add project click-through, preset camera stops, and an overview. Provide a shared read-only tour with a final view showing all required worst cases. Use the exact publication revision and assets.
- [ ] Verify keyboard controls, a mobile-width layout, and an end-to-end browser test that saves a draft, evaluates it, switches states, and opens the read-only publication.

## Task 6 · Integrate, deploy, and rehearse

**Owners:** All three. Owner 2 owns deployment, 1 owns the tour, and 3 owns evidence checks.

- [ ] First merge milestone: a clean checkout starts locally, seeds Valencia, shows river flood in 3D, and evaluates a full proposal revision from the browser. CI runs the frontend typecheck/build, API and worker tests, and that fixture-backed browser flow.
- [ ] Complete the submission design with the other applicable scenarios, documented siting for power, transport, shade, and shelters, and green-area evidence. Keep citywide heat contextual unless a defensible local model is supplied.
- [ ] Deploy the same images on a Linux container host with HTTPS and persistent database and asset storage. Test the read-only judge link in a fresh browser without using PangeAI credentials. A successful deployment keeps the previous publication available for rollback.
- [ ] Ask a teammate to trace five displayed figures back to a receipt or computation. Run the live three-minute tour and finish with the worst cases shown. When ready to produce the film, record that same app with Demoreel and link the resulting one-minute film from the submission README.

## Review before the demo

- Confirm the city name and official boundary match the selected project, especially when PangeAI returns similarly named areas.
- Confirm duplicate jobs cannot create conflicting ready layer versions and a partial import cannot publish broken assets.
- Confirm a dataset refresh cannot change previously published numbers or map layers.
- Confirm the browser distinguishes zero, unknown, and partial coverage. Keep coastal coverage fractions separate from flood depth.
- Confirm the publication can load with PangeAI unavailable and gives viewers no access to unpublished drafts or raw provider credentials.
