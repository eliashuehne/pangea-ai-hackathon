# Valencia flood park layer

**Goal** Render the verified Turia flood park in Valencia's Plan, alongside the river flood.

**Architecture** The twin loads the staged park polygons from the existing features layer. It shades and outlines those polygons using the Plan palette and routes picks to the existing evidence card.

**Spec** Issue #236 and the Flair rubric for features backed by evidence.

- [x] Confirm the hosted API has the park geometry and the registered stage figures while the original scene has no park layer.
- [x] Reuse the existing polygon geometry, Plan styles, picker and city data API.
- [x] Verify that an interior point in each of the three stages opens its area and water-volume entries with Plan and river flood on.
- [x] Complete the web build, backend suite and final visual inspection.
