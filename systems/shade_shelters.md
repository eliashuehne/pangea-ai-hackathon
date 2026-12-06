# Shade and shelters (Smart)

Two of the four Smart systems for Valencia. The brief asks for "Shade, trees and water where the heat lands" and "Shelters and routes out on safe ground, close to the people who need them".

Both scripts read the housing plan `plan/districts.geojson` (residents after the move) and print which plan version they read (file name, plan name, sha256). When the plan changes, run them again; the number tables below are rewritten by the scripts themselves.

```sh
python3 -I scripts/systems/shade.py
python3 -I scripts/systems/shelters.py
```

Standard library only. Inputs are the files in `data/raw/` named by their call id (see `data/calllog.jsonl`).

| Output | What |
|---|---|
| [shade.geojson](shade.geojson) | `hot_cell` polygons (100 m cells), `tree_row` lines, `water_point` points (none at present) |
| [shelters.geojson](shelters.geojson) | `shelter` building polygons, `gap_cell` polygons (lived-in cells beyond 500 m), `route_out` lines per zone type, `exit_point` points |
| [../data/numbers/shade.json](../data/numbers/shade.json) | register of every shade number: value, unit, call ids, script, formula, note |
| [../data/numbers/shelters.json](../data/numbers/shelters.json) | same for shelters and routes out |

Every feature carries `call_ids` and `verified: false`. It turns `true` only once a `read_sites` receipt from the toolkit is in the repo (requested in [../requests/shade_shelters.md](../requests/shade_shelters.md)).

## Shade

**Heat proxy: an assumption, not a measurement.** The toolkit's heat layer `hot_days` exists only in cells of about 27.8 km, so it cannot say where in the city the heat lands. Street-level heat (`street_heat`) is listed as pending. In its place, each 100 m cell gets

    heat_proxy = built_surface / 10,000 × building_height_100m × (1 − tree cover share) × (1 − NDVI)

that is, built volume per m² of ground, reduced where trees (WorldCover tree cover share) or greenness (MODIS NDVI, clipped to 0..1) are present. Each cell is weighted with its residents after the move: `score = heat_proxy × residents`. The top tenth of lived-in cells by score are the hot cells. The share of one tenth is a choice.

**Tree rows.** Roads of class primary, secondary or tertiary (the city's avenues) are clipped exactly to the hot cells; every continuous piece is one row along one side of that way. The roads export has no width, so the class stands in for "wide enough". Motorway and trunk (ring roads) and all smaller classes are left out. Pieces shorter than one tree spacing are dropped.

- Spacing 7.62 m and crown diameter 9.14 m: City of Oakland, *Standard Specifications for Street Tree Planting*, p. 1, section "Spacing": medium trees, 30–40 ft canopy diameter, 20–25 ft spacing. We take 25 ft (fewest trees) and 30 ft (smallest crown).
- Trees per row = floor(length / 7.62 m).
- Because the spacing is smaller than the crown, a row forms a closed canopy band: added canopy = row length × 9.14 m, capped so that no cell exceeds a tree share of 1. This is canopy at maturity.
- Tree share before and after is area-weighted over the hot cells and over all cells inside the city boundary.

**Water.** The data hold no fountains. No canal or river from the waterways export (`9800863458d2fb85`) runs through a hot cell, and none runs through a lived-in cell whose heat proxy is at or above the median of lived-in cells. Water therefore cannot be placed where the heat lands with the data we have; the script keeps the rule and writes water points only if a rebuilt plan meets it.

**Limits.** Existing street trees are not in the data: WorldCover at 10 m catches single street trees only in part, so the tree count is an upper bound for new planting, and some rows run along avenues that already have trees. Road width, kerbs, utilities and driveways are not checked.

<!-- shade:start -->
Written by `scripts/systems/shade.py` from `data/numbers/shade.json`. Plan read: `plan/districts.geojson` (valencia_housing_v0_districts, 128 districts, 860025 residents, sha256 `834655efca21`).

| id | value | unit | what |
|---|---|---|---|
| `shade.lived_cells` | 5,741 | cells | 100 m cells with residents after the move |
| `shade.hot_cells` | 574 | cells | hot cells selected for shade |
| `shade.hot_cells_residents` | 144,399 | people | residents after the move living in the hot cells |
| `shade.hot_cells_residents_share` | 0.1679 | share | share of all residents living in the hot cells |
| `shade.tree_rows` | 285 | rows | tree rows (one per road way and continuous piece) |
| `shade.tree_rows_length_km` | 15.53 | km | length of all tree rows |
| `shade.trees` | 1,893 | trees | trees planted in the rows |
| `shade.spacing_m` | 7.62 | m | planting distance between trees |
| `shade.crown_diameter_m` | 9.14 | m | crown diameter of a mature medium tree |
| `shade.hot_cells_with_rows` | 179 | cells | hot cells crossed by at least one tree row |
| `shade.canopy_added_m2` | 142,000 | m2 | tree canopy added by the rows at maturity |
| `shade.tree_share_hot_before` | 0.0197 | share | tree cover share in the hot cells today |
| `shade.tree_share_hot_after` | 0.0519 | share | tree cover share in the hot cells with the rows |
| `shade.tree_share_city_before` | 0.0893 | share | tree cover share of the whole city today |
| `shade.tree_share_city_after` | 0.0903 | share | tree cover share of the whole city with the rows |
| `shade.waterway_pieces_in_hot_cells` | 0 | pieces | pieces of canal or river running through a hot cell |
| `shade.water_points` | 0 | points | candidate water points where a canal or river runs through a lived-in cell with heat proxy at or above the median |
| `shade.water_points_residents` | 0 | people | residents after the move in the cells with a water point |
| `shade.score_cut` | 1,417.14 | m3/m2 x people | lowest score among the hot cells |
<!-- shade:end -->

## Shelters

**Safe ground.** A point is safe when it lies inside the city boundary, river and coastal flood are 0 on the 50 m grid (`b208de52e1b9ee72`; a missing value counts as unsafe) and liquefaction, landslide and wildfire are 0 on the 100 m grid (`6b9539797ece4388`). Flood is read at 50 m because many 100 m cells along the Turia and the coast lie only partly in the zone (`shelters.partial_*_cells`). A building is a candidate when every grid cell its bounding box touches, widened by 30 m on each side, is safe; 30 m is the grain of the coastal flood layer in `data/layers.json`.

**Walking network.** All roads from `b0896891eb575025` except motorway and trunk. An edge is kept only if all its sample points (at most 25 m apart, as in `scripts/network_check.py`) are safe, so every walk to a shelter stays on safe ground. A lived-in cell's residents start at the cell centre and link in a straight line (over safe points) to the nearest node of every network part within 150 m (a choice: the last metres across a square or courtyard; without a part in reach, the nearest node up to three cells away).

**Selection.** Greedy set cover on the 100 m grid: per cell the largest safe building is a candidate; each step takes the candidate that brings the most residents not yet covered within a 500 m walk. Three passes so large buildings win: footprint ≥ 1,000 m² first, then ≥ 250 m², then any safe building. The buildings export has no building type, so the footprint is the only measure of size; `num_floors` is used where Overture has it.

**Capacity.** Ground-floor footprint / 4.5 m² per person. Sphere Handbook 2018 (4th edition), Shelter and settlement standard 3 "Living space", key indicators, p. 253: minimum 3.5 m² per person excluding cooking, bathing and sanitation, and 4.5–5.5 m² in cold climates or urban settings where internal cooking space and bathing and/or sanitation facilities are included. A building footprint contains its sanitation, so the urban figure applies. The 3.5 m² variant and an all-floors variant are in the register. Walls and stairs are not deducted.

**Gaps.** Lived-in cells whose nearest shelter is more than 500 m away on safe streets are written out as `gap_cell` with their cause: a detour longer than 500 m, no building on safe ground within 500 m, no street on safe ground near the cell, or safe streets that lead to no safe building. With plan v0 (sha256 `834655efca21`), most of these residents live in districts south-east of the city centre that the plan fills mainly with people moving in (D-14-14, D-13-15, D-12-14, D-12-15, D-14-13), where the safe streets form islands between flood zones. This is a hint for the next housing plan; `shelters.geojson` lists every gap cell with its cause for any plan version.

**Routes out.** From every 100 m cell of each counted zone type that holds a road node, the shortest way along any road (motorway and trunk included, since an evacuation may drive) to the nearest node of the safe walking network; from there the safe network leads on to a shelter. A zone cell is represented by its node nearest the cell centre. `route_out` holds the union of these ways per zone type; `exit_point` marks where at least 20 zone nodes arrive on safe ground (a display threshold). Liquefaction and landslide have no zone cells in Valencia. The roads export is clipped to the city boundary. Every network part of at least 1 km without a way out reaches the edge of the boundary (`shelters.no_way_out_parts_1km`), so its way out probably runs through neighbouring municipalities; these zone cells, mostly in the far south and north, show as "without way out".

<!-- shelters:start -->
Written by `scripts/systems/shelters.py` from `data/numbers/shelters.json`. Plan read: `plan/districts.geojson` (valencia_housing_v0_districts, 128 districts, 860025 residents, sha256 `834655efca21`).

| id | value | unit | what |
|---|---|---|---|
| `shelters.sites` | 405 | sites | shelter sites (one existing building each) |
| `shelters.sites_tier1_1000m2` | 258 | sites | sites with footprint >= 1,000 m2 |
| `shelters.sites_tier2_250m2` | 97 | sites | sites with footprint 250-1,000 m2 added in pass 2 |
| `shelters.sites_tier3_any` | 50 | sites | sites below 250 m2 added in pass 3 |
| `shelters.residents` | 860,025 | people | residents after the move (plan) |
| `shelters.capacity_people` | 160,205 | people | shelter places, ground floor only |
| `shelters.capacity_share` | 0.1863 | share | ground-floor places per resident |
| `shelters.capacity_people_3_5m2` | 206,035 | people | shelter places, ground floor, at Sphere's 3.5 m2 minimum |
| `shelters.capacity_people_all_floors` | 489,994 | people | shelter places counting every floor |
| `shelters.footprint_m2` | 721,817 | m2 | ground-floor footprint of all sites |
| `shelters.residents_within_500m_walk` | 846,023 | people | residents with a shelter within 500 m on foot over safe streets |
| `shelters.share_within_500m_walk` | 0.9837 | share | share of residents with a shelter within 500 m on foot |
| `shelters.share_within_500m_straight` | 0.9944 | share | share of residents with a shelter within 500 m in a straight line |
| `shelters.longest_walk_m` | 1,395 | m | longest walk from a lived-in cell to its nearest shelter |
| `shelters.longest_straight_m` | 10,073 | m | longest straight-line distance from a lived-in cell to its nearest shelter |
| `shelters.mean_walk_m` | 285 | m | mean walk to the nearest shelter, weighted by residents |
| `shelters.residents_beyond_500m_walk` | 14,001 | people | residents whose nearest shelter is more than 500 m away on foot (or not reachable on safe streets) |
| `shelters.residents_no_safe_route` | 8,046 | people | residents with no route on safe streets to any shelter |
| `shelters.gap_residents_detour` | 5,254 | people | residents beyond 500 m on foot because: nearest shelter more than 500 m away on safe streets |
| `shelters.gap_residents_no_safe_building` | 3,725 | people | residents beyond 500 m on foot because: no building on safe ground within 500 m |
| `shelters.gap_residents_no_safe_street` | 1,959 | people | residents beyond 500 m on foot because: no street on safe ground within reach of the cell |
| `shelters.gap_residents_street_island` | 3,063 | people | residents beyond 500 m on foot because: safe streets here do not lead to any building on safe ground |
| `shelters.out_flood_river_cells` | 3,777 | cells | 100 m cells in the flood_river zone with a road node |
| `shelters.out_flood_river_share_within_500m` | 0.4504 | share | share of those flood_river cells from which safe ground is within 500 m along roads |
| `shelters.out_flood_river_longest_m` | 6,795 | m | longest way along roads from a flood_river zone cell to safe ground |
| `shelters.out_flood_river_without_way_out` | 391 | cells | flood_river zone cells whose streets do not connect to safe ground |
| `shelters.out_flood_river_mean_m` | 1,153 | m | mean way along roads from a flood_river zone cell to safe ground |
| `shelters.out_flood_coast_cells` | 2,275 | cells | 100 m cells in the flood_coast zone with a road node |
| `shelters.out_flood_coast_share_within_500m` | 0.2259 | share | share of those flood_coast cells from which safe ground is within 500 m along roads |
| `shelters.out_flood_coast_longest_m` | 6,795 | m | longest way along roads from a flood_coast zone cell to safe ground |
| `shelters.out_flood_coast_without_way_out` | 398 | cells | flood_coast zone cells whose streets do not connect to safe ground |
| `shelters.out_flood_coast_mean_m` | 1,901 | m | mean way along roads from a flood_coast zone cell to safe ground |
| `shelters.out_liquefaction_cells` | 0 | cells | 100 m cells in the liquefaction zone with a road node |
| `shelters.out_landslide_cells` | 0 | cells | 100 m cells in the landslide zone with a road node |
| `shelters.out_wildfire_cells` | 2,290 | cells | 100 m cells in the wildfire zone with a road node |
| `shelters.out_wildfire_share_within_500m` | 0.1323 | share | share of those wildfire cells from which safe ground is within 500 m along roads |
| `shelters.out_wildfire_longest_m` | 6,795 | m | longest way along roads from a wildfire zone cell to safe ground |
| `shelters.out_wildfire_without_way_out` | 64 | cells | wildfire zone cells whose streets do not connect to safe ground |
| `shelters.out_wildfire_mean_m` | 1,801 | m | mean way along roads from a wildfire zone cell to safe ground |
| `shelters.exit_points` | 6,224 | points | nodes where routes out of a zone reach safe ground |
| `shelters.main_exit_points` | 461 | points | exit points reached from at least 20 street nodes in a zone (shown in the GeoJSON) |
| `shelters.no_way_out_parts_1km` | 25 | network parts | road network parts of at least 1 km with no link to safe ground |
| `shelters.partial_flood_river_cells` | 3,405 | cells | 100 m cells inside the boundary only partly in the flood_river zone (share between 0 and 1) |
| `shelters.partial_flood_coast_cells` | 1,973 | cells | 100 m cells inside the boundary only partly in the flood_coast zone (share between 0 and 1) |
| `shelters.safe_buildings` | 31,744 | buildings | buildings on safe ground (30 m margin) |
| `shelters.walk_edges_kept` | 123,732 | edges | street edges on safe ground used for walking |
<!-- shelters:end -->

## Not yet checked

- No feature has a `read_sites` receipt yet; all are `verified: false`.
- The heat proxy has not been compared with any measured street-level heat.
- Residents are spread evenly over each plan district, so cell-level residents are an approximation of the plan, not of today's population.
