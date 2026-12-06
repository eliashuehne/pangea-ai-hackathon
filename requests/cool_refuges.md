# Toolkit requests: cool refuges

For Johannes' session (all toolkit calls run on one account). Boundary: `shapes_ref` `e39384d8b7900f24`. Please put each receipt into `data/calllog.jsonl` and the files into `data/raw/` as usual.

Rebuild first if the plan, the shelters or the heat spots have changed: `uv run python -m twin_api.systems.cool_refuges` (from backend/).

## 1. Proposed cool refuges on safe ground (needed)

- Tool: `save_shapes` with the building footprints, then `read_sites` with the returned `sites_ref`.
- Sites: every feature of `systems/cool_refuges.geojson` with `role == "proposed"` (171 on plan v0). The footprint of each is the Overture building with the feature's `building_id` in `data/raw/1c93ea29099c3ea4_export-features-buildings.geojson`.
- Layers: `flood_river`, `flood_coast`, `liquefaction`, `landslide`, `wildfire`.
- Why: proof that each proposed building has zone share 0 in every counted zone, so it also serves as a flood shelter. The module checks this on the 100 m and 50 m grids with a 25 m margin. With the receipt, `receipt` and `verified` of the feature can be set.

The cool refuges with `role == "shelter"` carry the receipt of their shelter already (`systems/shelter_receipts.json`).
