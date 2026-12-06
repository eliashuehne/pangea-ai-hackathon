# Valencia systems in the judging twin

**Goal** Show Valencia's checked systems in the 3D plan and connect the judging flight to the same geometry and receipts.

**Architecture** Reuse the existing controls and Plan, power, and network colours. Read verified systems and example walks from the API. Picking uses the same evidence cards as the other layers.

**Spec** Issue #240, the Smart and Flair rubric, and the layer language in docs/twin-design.md.

- [x] Identify the original flight scenes and the geometry and receipts already published by the API.
- [x] Draw checked solar and transit candidates, shade, wetlands, and shelters. Display an example safe walk when a shelter is picked.
- [x] Connect the existing heat control to the shade and shelter scenes and use the actual shelter register IDs.
- [x] Verify picks for solar, wetlands, transit, and shelters with the PostGIS API. Observe the shelter scene loading routes and opening its receipt with no JavaScript errors.
- [x] Run the web build and backend suite before requesting review.
