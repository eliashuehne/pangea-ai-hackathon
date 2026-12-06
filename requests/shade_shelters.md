# Toolkit requests: shade and shelters

For Johannes' session (all toolkit calls run on one account). These requests belong to the comparison version in `systems/compare/`; requests 1 and 2 are needed only if Peter keeps it in place of the shade (PR #7) or shelters (PR #16) system in main. Boundary: `shapes_ref` `e39384d8b7900f24`. Please put each receipt into `data/calllog.jsonl` and the files into `data/raw/` as usual; then `verified` can be set to `true` feature by feature.

Rebuild the two files first if the housing plan has changed: `python3 -I scripts/systems/shade.py` and `python3 -I scripts/systems/shelters.py`.

## 1. Shelters on safe ground (needed)

- Tool: `save_shapes`, then `read_sites` with the returned `sites_ref`.
- Sites: every feature of `systems/compare/shelters.geojson` with `kind == "shelter"` (building polygons, id `SR-001` …).
- Layers: `flood_river`, `flood_coast`, `liquefaction`, `landslide`, `wildfire`.
- Why: proof that each shelter has zone share 0 in every counted zone. The script checks this on the 100 m and 50 m grids with a 30 m margin; the receipt is the evidence for Smart.

## 2. Hot cells: inputs of the heat proxy (needed)

- Tool: `save_shapes`, then `read_sites`.
- Sites: every feature of `systems/compare/shade.geojson` with `kind == "hot_cell"` (100 m cell polygons, id `SH-C-…`).
- Layers: `built_surface`, `building_height_100m`, `land_cover`, `tree_height`, `greenness`, `population`.
- Why: a receipt for the per-cell inputs (`built_m2_per_ha`, `building_height_m`, `tree_share_before`, `ndvi`) so the jury can trace the selection of hot cells.

## 3. Street-level heat (when it lands)

- Tool: `export_grid`, `cell_m` 100, area `shapes_ref` `e39384d8b7900f24`.
- Layer: `street_heat` (listed as pending in `data/layers.json`).
- Why: to replace or test the heat proxy (built volume × (1 − tree share) × (1 − NDVI)), which is an assumption.

## 4. Roads beyond the city boundary (nice to have)

- Tool: `export_features`, kind `roads`, area: the city's bounding box widened by about 5 km.
- Why: the routes out of the southern (Albufera) and northern zone areas connect to safe ground only through neighbouring municipalities; with the current export, which ends at the boundary, those cells show as "without way out".
