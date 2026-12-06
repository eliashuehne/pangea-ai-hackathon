# Documentation

[Back to README](../README.md) · [Architecture](../ARCHITECTURE.md) · [API Reference](API.md)

This index organizes the repository documentation using the [Diátaxis](https://diataxis.fr/) structure: start with **Understanding** for concepts, follow **How-to Guides** for operational tasks, and use **Reference** for exact contracts and schemas.

## Understanding the platform

| Document | Audience | What it covers |
|---|---|---|
| [How the app works](HOW_IT_WORKS.md) | Everyone | Plain-language walkthrough and Mermaid diagrams of baseline vs. proposal comparisons |
| [System Architecture](../ARCHITECTURE.md) | Engineers | Tech stack, Docker Compose topology, backend-owned ingestion, DataSource boundary, and team ownership |
| [Project Workflow](project-workflow.md) | Backend & data engineers | State machine from city search (`find_place`) to PostGIS revision: PangeAI exports, open-data adapters, 3D city build, and receipts |
| [Twin Design Rules](twin-design.md) | Frontend & film engineers | Visual rules for the 3D twin and film shots (W3 model city, O2 bar, E1 hazard language, B2/U1 motion) |
| [City Impact Model](impact-model.md) | Simulation & frontend engineers | Interactive planner mechanics, 20+ evaluated parameters, brief locks, scoring, and deterministic suitability optimization |
| [Revision History Design](design/revision-history.md) | Backend & database engineers | Git-style content-addressed geodata versioning in PostGIS (`feature_versions`, Merkle bucket trees, branches, tags, diffs) |
| [Architectural Decisions](decisions.md) | Contributors | Binding log of architectural choices across web, API, rendering, storage, and deployment |

## How-to guides

| Task | Guide |
|---|---|
| Run locally with Docker Compose or `fixture` mode | [README Quickstart](../README.md#quickstart) |
| Ingest manual CNIG PNOA-LiDAR tiles into 3D Tiles | [Valencia LiDAR Import](valencia-lidar.md) |
| Deploy, inspect logs, roll back, or manage judge vs. team listeners on `oc` | [Hosted Deployment Runbook](DEPLOY.md) |
| Train and audit the Sentinel-2 bonus classifier for a city | [Bonus Model Guide](../scripts/bonus/README.md) · [Aerial Verification Sheet](../scripts/bonus/VERIFY.md) |
| Record deterministic 60 fps clips from the 3D twin | [Step Recorder Guide](../scripts/record/README.md) |
| Add or verify numbers in the register | [Number Register Schema](../data/numbers.d/README.md) |
| Run or extend the City Impact Model scenarios | [Impact Data & Scenarios](../data/impact/README.md) |

## Technical reference

| Subject | Document |
|---|---|
| HTTP REST endpoints, `DataSource` modes, and payload contracts | [API Reference](API.md) · [Contract Examples](../contracts/AGENTS.md) |
| Data catalog, raw exports, call log, and grid reading | [Data Guide](../data/README.md) |
| Four city systems (energy, transit, shade, shelters) & GeoJSON contract | [City Systems Contract](../systems/README.md) · [Transit](../systems/transit.md) · [Shelters](../systems/shelters.md) · [Cool Refuges](../systems/cool_refuges.md) |
| Utopia flood park, 12 elevated bridges, metro control, and early warning | [Utopia Features](../features/README.md) |
| Stage 2 *Physarum* adaptive road network model | [Grown Network Guide](../network/growth/README.md) |
| Backend package layout and shared helpers | [Backend Rules](../backend/twin_api/AGENTS.md) |
| Frontend structure, R3F twin core, and E1 hazard palette | [Web Rules](../web/AGENTS.md) · [Twin Core](../web/src/twin/core/README.md) · [E1 Look](../web/src/twin/e1/README.md) |
| Team PR workflow and coding-agent rules | [AGENTS.md](../AGENTS.md) |

## Historical plans & specs

Design specs and implementation plans produced during development live under `docs/superpowers/`:

- [Multi-city digital twin plan](superpowers/plans/2026-12-05-multi-city-digital-twin.md)
- [Source agreement spec](superpowers/specs/2026-12-05-source-agreement-design.md) & [plan](superpowers/plans/2026-12-05-source-agreement.md)
- [Save the city spec](superpowers/specs/2026-12-06-save-the-city-design.md) & [plan](superpowers/plans/2026-12-06-save-the-city.md)
- [New city ingestion plan](superpowers/plans/2026-12-06-new-city-ingestion.md) & [city plan coherence plan](superpowers/plans/2026-12-06-city-plan-coherence.md)
- [Realistic city rendering plan](superpowers/plans/2026-12-06-realistic-city-rendering.md)
