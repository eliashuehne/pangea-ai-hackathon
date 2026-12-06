# New city ingestion implementation plan

**Goal**

Run source discovery, downloads and native baseline ingestion in the normal new-city worker. Show progress and provenance for each phase on the project setup screen.

**Architecture**

The Python worker runs a LangGraph graph using the dependency introduced in PR #264. Discovery builds a city-independent checklist from the PangeAI import recipe, regional catalog hints, public catalog results and supported open-data adapters. Downloads use the existing receipt-backed fetch paths. Search ArcGIS Open Data globally and the regional US or European catalogues as appropriate. Download compatible, explicitly licensed public feature services with a receipt through the same job. Keep other matches visible as candidates. Publish the baseline and the completed job together.

**Scope**

Use the approved New City mock. Keep Save the city proposal generation independent. Show the actual project boundary and use the existing design system. Replay imports make no new external requests.

- [x] Write focused tests for source priority, region selection, catalogue gaps, and a two-city graph.
- [x] Add dataset discovery and typed progress on the existing job response. Test older jobs without progress.
- [x] Move existing downloads and publication into graph stages. Bound concurrent exports, preserve receipt and required-layer behavior, and never report a candidate as imported.
- [x] Render phase status, the city boundary and the filterable checklist using the app components.
- [x] Verify the normal worker entry, full backend suite, build and browser interaction before opening the PR.
