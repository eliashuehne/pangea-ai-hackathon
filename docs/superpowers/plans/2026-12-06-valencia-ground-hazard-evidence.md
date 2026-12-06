# Valencia ground hazard evidence implementation plan

**Goal** Let judges see the verified ground hazard findings even when the scene has no ground hazard overlay.

**Architecture** The existing ground hazards layer registers an evidence block in the existing data legend. The project's number register supplies the values and call ids.

**Spec** Issue #234 and the worst-case hazard requirements in the official brief.

- [x] Open the data panel on the unmodified viewer and record the missing earthquake, landslide, and liquefaction results.
- [x] Add the evidence to the existing legend for projects with verified ground hazard figures. Keep available overlays and controls as they are.
- [x] Check the updated legend against the PostGIS register and run the web build and backend suite.
