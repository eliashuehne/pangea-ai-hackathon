# Save the city

Draft for review · December 6, 2026

## What the user sees

On a city with an imported baseline and no proposal, **Save the city** appears in the twin’s **Layers and data** menu. Selecting it starts a background optimization run. The existing statement shows progress in city terms, such as “Checking which districts can receive residents” or “Testing which crossings stay connected in a flood.” The visitor can keep exploring, close the tab, and pick up the run on return.

When the proposal is ready, the existing player opens the generated flight. If the visitor is actively navigating or has left the page, the statement offers **Play changes**. A short opening shot shows the baseline. Each subsequent scene moves the camera to one change, highlights its footprint in the existing palette, and reveals the proposed geometry. The caption explains the action and why it matters. Pause, scene navigation, and restart work as in the current flight. At the end, the proposed city stays on screen with the supported worst cases active.

**What changed** in the same menu reopens a compact list of scenes. Selecting an entry returns to that location and its evidence card. **Today / Plan** switches between the pinned baseline and the completed proposal at the same camera position. Results remain accessible without replaying the flight.

## Data overview

The app already has a Data Sources view and a project inventory API. Give that inventory a full-page, shareable address at `/projects/:id/data` using the existing app layout and components. Keep quick access from the twin. The page is read-only and describes the selected baseline revision, using the existing inventory, layers, assets and receipts. Opening, filtering or previewing the inventory starts no imports, external lookup or new source calls.

Show all existing inventory topics. Within them, make housing and population, buildings and land use, hazards and climate, roads and active travel, rail and transit, power and renewables, parks and trees, waterways and wetlands, public services and shelters, terrain and imagery, the 3D model, and proposal evidence independently discoverable. Surface additional assets or layers with provenance when the project has them. For each dataset show what it contains, the provider and attribution, coverage or scale when known, revision or source version, and a link to its receipt. Distinguish imported source data from derived models. Expand an entry to see fields or bands relevant to planning and where they are missing. Give mapped datasets an **Open in twin** action when the viewer already supports the layer. Keep unknown coverage or fields explicit.

Show **What this data supports** alongside the inventory. A stored geometry can be good enough to draw and still lack the attributes for a particular engineering claim. On Valencia, the live inventory lists transmission lines and substations from OpenStreetMap / Overture via PangeAI, parks from OpenStreetMap via Overpass, and land cover and greenness grids from PangeAI. Those entries say which analyses can run and which can only return a narrower result. [Live Valencia inventory](https://oracle-arm-vm.tailf637f4.ts.net/api/v1/projects/valencia/inventory)

## The first step for every city

**Check city data** is the first workflow step. It runs before the LLM chooses an intervention. The Data overview exposes the same results for the same baseline. City identity supplies a boundary and a revision. The checks and optimization steps use the revision's layers and attributes.

1. **Pin the input revision.** Resolve the boundary, frame, revision, available layers, grid assets and their recorded provenance together. List unfamiliar layers with their actual metadata. An existing proposal is shown separately from the baseline inventory.
2. **Inspect content and coverage.** For vector data, check geometry type, usable feature count, spatial coverage and the presence of the attributes each evaluator needs. For grids, check bands, units, resolution, modeled area, no-data coverage and the scenario or time horizon. Use stored metadata or reproducible local checks. OpenStreetMap labels and a grid's file presence establish availability at most.
3. **Decide eligibility per output.** Compare the measured inputs with each evaluator’s requirements. Return the supported outputs, limitations and missing inputs with evidence links. An exposure check, a route comparison and a capacity study can have different statuses for the same dataset. Missing hazard coverage is shown as unknown. A grid that measures zero exposure is recorded separately.
4. **Run supported work.** Give LangGraph the structured readiness report, dependency graph and supported actions only. A step may produce a narrower result, such as line exposure without a proposed reroute. Recheck downstream requirements when a prior step produces a dependency, such as housing demand or freed land. Preserve the report with the run and keep unsupported stages inspectable.
5. **Verify a city with no authored proposal.** Use Karachi as the second acceptance project. Derive units, geometry, camera framing and readiness from its stored data, using the same code path as Valencia. Exercise missing prerequisites separately with fixtures. A result with insufficient evidence should be understandable even when the supported steps cannot complete a proposal.

### What the live inventories show

| Input | Valencia, revision 2 | Karachi, revision 1 |
| --- | --- | --- |
| Population grid | 100 m | 200 m |
| River flood grid | 50 m | 200 m |
| Power lines and recorded maximum voltage | 117 lines, 35 with a value | 200 lines, 42 with a value |
| Park geometry records | 8,700 | 3,204 |
| Housing plan, shelter routes, proposed systems | Present | Missing on this revision |

The line layers supply geometry for exposure comparisons at the supported grid scale. The recorded maximum-voltage field is incomplete and the inspected line attributes do not include load or capacity. A route or reliability decision needs its own prerequisites. Karachi's coarser flood grid also changes the precision a crossing conclusion can support. Park records identify mapped areas. Walking access still depends on the walking network and population coverage.

[Valencia inventory](https://oracle-arm-vm.tailf637f4.ts.net/api/v1/projects/valencia/inventory) · [Karachi inventory](https://oracle-arm-vm.tailf637f4.ts.net/api/v1/projects/karachi/inventory) · [Valencia power lines](https://oracle-arm-vm.tailf637f4.ts.net/api/v1/projects/valencia/layers/osm.power_lines) · [Karachi power lines](https://oracle-arm-vm.tailf637f4.ts.net/api/v1/projects/karachi/layers/osm.power_lines)

## Optimization steps and data requirements

**Save the city** evaluates the same capabilities the Data overview displays, against the pinned baseline. Register each named step with required layers, required fields or coverage, supported outputs and dependencies. The backend calculates readiness. Progress uses the same step names and shows whether each is ready, limited, running, completed, or skipped with a concrete reason. LangGraph can run independent steps in either order and revisit a step when an upstream result changes. The run uses already stored data and receipts.

| Step | Existing inputs it needs | Output and limits |
| --- | --- | --- |
| Optimize housing | Population, built land, boundary, hazard grids, receiving capacity rules | Receiving districts, moves, and land freed for new uses. Unplaced residents or unverifiable coverage are shown explicitly. |
| Optimize roads and bridges | Road geometry and connectivity, hazard grids, and housing demand | Compare hardened crossings and show who stays connected in modeled closures. Crossing geometry alone does not establish structural safety. |
| Optimize transmission lines | Line and substation geometry, known connections or voltage, hazard layers, and feasible corridor constraints | Start with exposure, hardening and replacement options. Propose a connected reroute only when corridor and endpoint checks can run. Require capacity and load evidence for reliability claims. |
| Optimize parks | Existing parks, land cover, population, walking network, and hazard data. Freed land from housing can add candidates. | Compare candidate park sites by walking access and residents served. Add cooling or retention claims only when appropriate local layers and models support them. |
| Adapt buildings and land use | Building footprints, built area and height where known, hazards, land cover, protected areas | Flag exposed buildings and compare keeping, adapting or clearing their sites. Require engineering evidence for structural performance. |
| Improve walking and cycling | Paths and crossings, network connectivity, slope where needed, population and destinations | Find gaps and compare safe connections to services and transit. Grade coverage when footpath records are incomplete. |
| Optimize public transport | Road and rail network, stops and routes, planned population | Compare walking access and connections to priority destinations. State when schedule or ridership data is unavailable. |
| Site clean power and storage | Solar and wind layers, eligible land and roofs, projected cooling demand and stated sizing assumptions | Compare feasible sites and modeled annual output. Report any unmodeled capacity or dispatch check. |
| Reduce extreme heat | Heat and tree cover, walking routes, population and sensitive destinations | Rank shade, trees and cooling access by the people or routes served. Quantify temperature change only with a supported model. |
| Optimize flood storage and wetlands | Flood depth and extent, terrain, waterways, land cover and freed land | Identify space for floodable parks or retention. A hydraulic effect requires a hydraulic model. |
| Improve shelters and evacuation | Shelter locations and capacity where available, road and footpath graph, hazard exposure, population | Compare reachable shelters, bottlenecks and coverage. Capacity claims require usable capacity records. |
| Protect critical services | Hospitals, schools and other facilities, network access, hazard exposure | Flag isolated or exposed sites and test safer access. Replacement recommendations require suitable site and service data. |
| Restore habitat and carbon | Protected areas, land cover, greenness and biomass, proposed land changes | Compare land conversion and modeled biomass outcomes. Include habitat connectivity when the available data supports it. |
| Stress-test the whole plan | Accepted changes, pinned baseline and supported hazard models | Replay each supported worst case and show what improves, falls short, or still lacks evidence. |

The full capability list is visible from the first release. Readiness checks both data and evaluator availability. The product distinguishes a missing input from an analysis we have yet to implement. No step can report success until a real evaluator returns a result. A missing input remains visible on the overview alongside the analysis it prevents. A limited step can emit a valid scene for a narrower action, with the limitation on its evidence card. A skipped step contributes no map changes or performance claim.

## The first Valencia run

| Scene | What the viewer sees | What the backend has to establish |
| --- | --- | --- |
| Where people move | A few representative flows from exposed blocks to receiving districts, then the proposed housing and freed land | All residents stay within the boundary. Destinations meet the hazard rules and available capacity. The caption and card use the computed move and its receipts. |
| Which crossing changes | The worst-case cut separates parts of the road network. The camera shows the selected crossing, reveals its proposed treatment, then shows the change in connectivity | Compare eligible crossings against the post-move demand and use the same closure assumptions before and after. Distinguish a modeled connection from the feasibility of the bridge design. |
| How power changes | Show the old alignment and a highlighted replacement corridor when the run has a supported reroute. Otherwise, show a supported substation replacement or line-hardening action if one exists | A reroute needs source and destination connections, proposed route geometry, and documented exposure and design constraints. Grid capacity and reliability are separate checks. The caption describes the action actually supported. |
| Where to add a park | Highlight a candidate on freed or eligible land, reveal its proposed bounds, and show the neighborhoods that gain walking access | Compare walkable access on the same network and check land use and hazard constraints before proposing the site. |
| What still works | Compare the completed proposal with the baseline, then hold with the supported worst cases on | Report the measured effects, failed checks and data gaps. Include an evidence link for each quantitative claim. |

Example caption for a supported reroute: “We reroute this power line to avoid the flood zone and keep it connected to the same substations.” For the existing replacement action: “We move this substation to higher ground outside the modeled flood zone.” The latter uses “higher ground” only when elevation verifies it. The same approach works for road, land, transit and shelter scenes. A stage with insufficient data can appear as unavailable in the summary. It generates no intervention scene.

## How the workflow makes decisions

Use LangGraph to orchestrate bounded, typed actions in the existing Python worker. Start with a pinned baseline commit, the available toolkit layers, the challenge locks and a default objective that needs no setup. A published proposal must pass the required checks. Among feasible crossing options, prioritize the number of residents connected after the worst case, then minimize exposed length and use a stable tie-break. Keep housing displacement and its distances visible throughout. Reuse the city housing allocator and proposal evaluation work in [City Health #197](https://github.com/eliashuehne/pangea-ai-hackathon/pull/197), with a single implementation for the shared logic. Coordinate that dependency before touching its files. Start from the allocator in plan.capacity and the existing history API if the draft is unavailable. Evaluate the impact of each accepted change before the next system uses it.

The LLM reads structured evidence, proposes which supported alternatives to evaluate and explains why one was selected. Domain functions produce the geometry, allocate residents, simulate network cuts, compare outcomes and return receipt IDs. The worker checks schema, geometry, missing inputs and lock results before accepting a change. Candidate exploration can revisit a prior stage within a fixed work budget, for example when the housing allocation leaves a district isolated after the flood. A rejected candidate is recorded with its reason and stays out of the published proposal. An LLM outage leaves the run resumable at the last checkpoint.

Use the existing project job queue and PostGIS revision history. A run has one proposal branch pinned to its original baseline, an ordered record of stage attempts, and a manifest for the completed comparison. Save a stage’s geometry, metrics, receipts and caption inputs together. Retrying a stage uses its existing result when already accepted. The final comparison opens only after the worker publishes a complete manifest. Pin its Today and Plan reads to the exact baseline and final proposal commits, so a later import never changes what a saved flight illustrates. Key the scene, geometry and evidence caches by commit. Refreshing the browser or repeating a request for an active run reopens that run. Use the existing job polling first. The browser gets progress, geometry, and flight scenes through FastAPI. The demo can replay a published proposal through the existing viewing access. Launching model runs on the hosted site follows the team’s project access decision.

The server derives a flight scene from accepted changes using bounded camera framing, a known action type and optional caption text. Verify the entity names, action, metrics and geometry cited by the caption against the accepted record. Use a short template when the generated explanation fails that check. Reuse the renderer, player and caption surface. Today the tour loader only instantiates bundled lists. Extend it to open a validated API scene list by proposal commit. The generated flight and the authored judging flight have separate player identities, so changing lists or projects cannot reuse the previous player or its scene state.

## Approaches considered

- **Fixed pipeline.** Run the same stages in a fixed order. It provides a repeatable starting point for comparison, and cross-system decisions require explicit rules for each new case.
- **Staged LLM workflow.** Let the model pick from supported analyses and ask for a revision when the evidence warrants it. Domain functions and versioned proposals make each decision inspectable. This is the proposed approach.
- **Open-ended planning agent.** Give the model broad control over which tools to call and what to draw. This would require a substantially larger validation surface and make the same run harder to reproduce.

## First delivery and acceptance

Ship housing, crossing comparison and flood replay end to end on a fresh Valencia import, with no preexisting proposal or hard-coded scene landmarks. Derive each camera target from the accepted geometry and skip scenes whose required inputs are missing. Include named power and park steps, with a scene for each action that can be supported by the existing inputs. Add a transmission reroute only when geometry and corridor checks support it. A saved proposal and its flight must replay after refresh without recomputing. Use recorded source receipts and model outputs for a reproducible demo of the same workflow, plus a separate run with model-driven candidate selection to establish the live path.

Check identical readiness in the Data overview and workflow for two real city inputs with different resolution and coverage. Include absent layers, missing attributes, a true zero, a no-data area and an unrecognized layer in fixtures. Check that visiting the overview starts no jobs. Test start, progress, refresh, interrupted run, retry, duplicate start, failure and successful publication on PostGIS. In the 3D browser check, every scene has its actual map changes and a supported caption, and Today and Plan stay at the same viewpoint while comparing. Check the existing judging flight still plays and the generated flight ends on the proposal with the supported worst cases on. This delivery uses the current design system and interactive twin.
