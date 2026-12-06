# Valencia network playback repair

**Goal** Restore both the normal growth animation and the worst-case regrowth sequence on existing hosted Valencia deployments.

**Architecture** The viewer uses the same layers endpoint for both data sources. PostGIS stores network geometries as feature layers and frame documents as content-addressed JSON assets.

**Spec** Issue #232 and the asset contract in `network/growth/README.md`.

- [x] Reproduce the hosted failure through the layers endpoint and confirm the existing normal frame document is readable through the assets endpoint.
- [x] Confirm a PostGIS test fails for the normal frame URL and for an existing database without the strike run.
- [x] Return stored JSON layers through the same source method as fixture mode. Keep binary assets on the asset endpoint.
- [x] Backfill missing strike layers and both frame assets without replacing an existing layer. Restore frames only when stored tubes match the fixture order. Record the resulting baseline.
- [x] Verify both frame sequences match their tube counts and rerunning the migration leaves the database unchanged.
