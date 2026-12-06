# Shade and shelters (Smart)

Two of the four Smart systems for Valencia. The brief asks for "Shade, trees and water where the heat lands" and "Shelters and routes out on safe ground, close to the people who need them".

This is a comparison version. Main already holds the shade system from PR #7 (`backend/twin_api/systems/shade.py`, `systems/shade.geojson`) and the shelters system from PR #16 (`backend/twin_api/systems/shelters.py`, `systems/shelters.geojson`). This version was built independently of both and writes to `systems/compare/`. Its numbers appear only in the tables below and in the `summary` member of each GeoJSON, not in `data/numbers.d/`, so the register holds no duplicate ids. Peter decides whether parts of it replace main.

Both scripts read the housing plan `plan/districts.geojson` (residents after the move) and print which plan version they read (file name, plan name, sha256). When the plan changes, run them again; the number tables below are rewritten by the scripts themselves.

```sh
python3 -I scripts/systems/shade.py
python3 -I scripts/systems/shelters.py
```

Standard library only. Inputs are the files in `data/raw/` named by their call id (see `data/calllog.jsonl`).

| Output | What |
|---|---|
| [compare/shade.geojson](compare/shade.geojson) | `hot_cell` polygons (100 m cells), `tree_row` lines, `water_point` points (none at present) |
| [compare/shelters.geojson](compare/shelters.geojson) | `shelter` building polygons, `gap_cell` polygons (lived-in cells beyond 500 m), `route_out` lines per zone type, `exit_point` points |

Every feature carries `system` (`shade` or `shelters`), `kind`, `call_ids` and `verified: false`. `verified` turns `true` only once a `read_sites` receipt from the toolkit is in the repo (requested in [../requests/shade_shelters.md](../requests/shade_shelters.md)). Each GeoJSON also holds a `summary` member with the unrounded values. The scripts build each number as an entry in the format of `scripts/register.py` whose `source.path` points into that member; if this version replaces main, the entries go to `data/numbers.d/` and the register build re-reads every value from the output file.

## Shade

**Heat proxy.** The heat proxy is an assumption, not a measurement. The toolkit's heat layer `hot_days` exists only in cells of about 27.8 km, so it cannot say where in the city the heat lands. Street-level heat (`street_heat`) is listed as pending. In its place, each 100 m cell gets

    heat_proxy = built_surface / 10,000 × building_height_100m × (1 − tree cover share) × (1 − NDVI)

that is, built volume per m² of ground, reduced where trees (WorldCover tree cover share) or greenness (MODIS NDVI, clipped to 0..1) are present. Each cell is weighted with its residents after the move: `score = heat_proxy × residents`. The top tenth of lived-in cells by score are the hot cells. The share of one tenth is a choice.

**Tree rows.** Roads of class primary, secondary or tertiary (the city's avenues) are clipped exactly to the hot cells; every continuous piece is one row along one side of that way. The roads export has no width, so the class stands in for "wide enough". Motorway and trunk (ring roads) and all smaller classes are left out. Pieces shorter than one tree spacing are dropped.

- Spacing 7.62 m and crown diameter 9.14 m: City of Oakland, *Standard Specifications for Street Tree Planting*, p. 1, section "Spacing": medium trees, 30 to 40 ft canopy diameter, 20 to 25 ft spacing. We take 25 ft (fewest trees) and 30 ft (smallest crown).
- Trees per row = floor(length / 7.62 m).
- Because the spacing is smaller than the crown, a row forms a closed canopy band: added canopy = row length × 9.14 m, capped so that no cell exceeds a tree share of 1. This is canopy at maturity.
- Tree share before and after is area-weighted over the hot cells and over all cells inside the city boundary.

**Water.** The data hold no fountains. No canal or river from the waterways export (`9800863458d2fb85`) runs through a hot cell, and none runs through a lived-in cell whose heat proxy is at or above the median of lived-in cells. Water therefore cannot be placed where the heat lands with the data we have; the script keeps the rule and writes water points only if a rebuilt plan meets it.

**Limits.** Existing street trees are not in the data: WorldCover at 10 m catches single street trees only in part, so the tree count is an upper bound for new planting, and some rows run along avenues that already have trees. Road width, kerbs, utilities and driveways are not checked.

<!-- shade:start -->
Written by `scripts/systems/shade.py`; comparison version, not registered in `data/numbers.d/`. Plan read: `plan/districts.geojson` (valencia_housing_v0_districts, 128 districts, 860025 residents, sha256 `834655efca21`).

| id | value | unit | what |
|---|---|---|---|
| `valencia.shade.lived_cells.count` | 5,741 | count | Number of 100 m cells in which residents live after the move, from the housing plan. |
| `valencia.shade.hot_cells.count` | 574 | count | Number of hot cells: the tenth of lived-in 100 m cells with the highest heat proxy times residents. |
| `valencia.shade.hot_cells.residents` | 144,399 | residents | Residents after the move who live in the hot cells. |
| `valencia.shade.hot_cells.residents_share` | 16.79 | % | Share of all residents after the move who live in the hot cells. |
| `valencia.shade.tree_rows.count` | 285 | count | Number of new tree rows along primary, secondary and tertiary roads through the hot cells. |
| `valencia.shade.tree_rows.length_km` | 15.53 | km | Total length of the new tree rows through the hot cells. |
| `valencia.shade.trees.count` | 1,893 | count | Number of trees planted in the new rows at a spacing of 7.62 m. |
| `valencia.shade.trees.spacing_m` | 7.62 | m | Planting distance between street trees of medium size, 25 ft, from the City of Oakland standard. |
| `valencia.shade.trees.crown_diameter_m` | 9.14 | m | Crown diameter of a mature medium street tree, 30 ft, from the City of Oakland standard. |
| `valencia.shade.hot_cells.with_tree_rows` | 179 | count | Number of hot cells that at least one new tree row crosses. |
| `valencia.shade.canopy.added_m2` | 142,000 | m2 | Tree canopy that the new rows add at maturity, as seen from above. |
| `valencia.shade.hot_cells.tree_share_before` | 1.97 | % | Tree cover share of the hot cells today, from WorldCover 2021. |
| `valencia.shade.hot_cells.tree_share_after` | 5.19 | % | Tree cover share of the hot cells with the new rows at maturity. |
| `valencia.shade.city.tree_share_before` | 8.93 | % | Tree cover share of all 100 m cells inside the city boundary today, from WorldCover 2021. |
| `valencia.shade.city.tree_share_after` | 9.03 | % | Tree cover share of all cells inside the city boundary with the new rows at maturity. |
| `valencia.shade.water.waterway_pieces_in_hot_cells` | 0 | count | Number of pieces of canal or river from the waterways export that run through a hot cell. |
| `valencia.shade.water.points` | 0 | count | Number of candidate water points where a canal or river runs through a lived-in cell with a heat proxy at or above the median. |
| `valencia.shade.water.residents` | 0 | residents | Residents after the move in the cells that hold a candidate water point. |
| `valencia.shade.hot_cells.score_cut` | 1,417.14 | m3/m2 x residents | Lowest score (heat proxy times residents) among the hot cells. |
<!-- shade:end -->

## Shelters

**Safe ground.** A point is safe when it lies inside the city boundary, river and coastal flood are 0 on the 50 m grid (`b208de52e1b9ee72`; a missing value counts as unsafe) and liquefaction, landslide and wildfire are 0 on the 100 m grid (`6b9539797ece4388`). Flood is read at 50 m because many 100 m cells along the Turia and the coast lie only partly in the zone (`shelters.partial_*_cells`). A building is a candidate when every grid cell its bounding box touches, widened by 30 m on each side, is safe; 30 m is the grain of the coastal flood layer in `data/layers.json`.

**Walking network.** All roads from `b0896891eb575025` except motorway and trunk. An edge is kept only if all its sample points (at most 25 m apart, as in `scripts/network_check.py`) are safe, so every walk to a shelter stays on safe ground. A lived-in cell's residents start at the cell centre and link in a straight line (over safe points) to the nearest node of every network part within 150 m (a choice: the last metres across a square or courtyard; without a part in reach, the nearest node up to three cells away).

**Selection.** Greedy set cover on the 100 m grid: per cell the largest safe building is a candidate; each step takes the candidate that brings the most residents not yet covered within a 500 m walk. Three passes so large buildings win: footprint ≥ 1,000 m² first, then ≥ 250 m², then any safe building. The buildings export has no building type, so the footprint is the only measure of size; `num_floors` is used where Overture has it.

**Capacity.** Ground-floor footprint / 4.5 m² per person. Sphere Handbook 2018 (4th edition), Shelter and settlement standard 3 "Living space", key indicators, p. 253: minimum 3.5 m² per person excluding cooking, bathing and sanitation, and 4.5 to 5.5 m² in cold climates or urban settings where internal cooking space and bathing and/or sanitation facilities are included. A building footprint contains its sanitation, so the urban figure applies. The 3.5 m² variant and an all-floors variant are in the register. Walls and stairs are not deducted.

**Gaps.** Lived-in cells whose nearest shelter is more than 500 m away on safe streets are written out as `gap_cell` with their cause: a detour longer than 500 m, no building on safe ground within 500 m, no street on safe ground near the cell, or safe streets that lead to no safe building. With plan v0 (sha256 `834655efca21`), most of these residents live in districts south-east of the city centre that the plan fills mainly with people moving in (D-14-14, D-13-15, D-12-14, D-12-15, D-14-13), where the safe streets form islands between flood zones. This is a hint for the next housing plan; `shelters.geojson` lists every gap cell with its cause for any plan version.

**Routes out.** From every 100 m cell of each counted zone type that holds a road node, the shortest way along any road (motorway and trunk included, since an evacuation may drive) to the nearest node of the safe walking network; from there the safe network leads on to a shelter. A zone cell is represented by its node nearest the cell centre. `route_out` holds the union of these ways per zone type; `exit_point` marks where at least 20 zone nodes arrive on safe ground (a display threshold). Liquefaction and landslide have no zone cells in Valencia. The roads export is clipped to the city boundary. Every network part of at least 1 km without a way out reaches the edge of the boundary (`shelters.no_way_out_parts_1km`), so its way out probably runs through neighbouring municipalities; these zone cells, mostly in the far south and north, show as "without way out".

<!-- shelters:start -->
Written by `scripts/systems/shelters.py`; comparison version, not registered in `data/numbers.d/`. Plan read: `plan/districts.geojson` (valencia_housing_v0_districts, 128 districts, 860025 residents, sha256 `834655efca21`).

| id | value | unit | what |
|---|---|---|---|
| `valencia.shelters.sites.count` | 405 | count | Number of shelter sites, each an existing building on safe ground. |
| `valencia.shelters.sites.footprint_1000m2_plus` | 258 | count | Number of shelter sites with a footprint of at least 1,000 m2, chosen in the first pass. |
| `valencia.shelters.sites.footprint_250_to_1000m2` | 97 | count | Number of shelter sites with a footprint from 250 to 1,000 m2, added in the second pass. |
| `valencia.shelters.sites.footprint_below_250m2` | 50 | count | Number of shelter sites with a footprint below 250 m2, added in the third pass. |
| `valencia.shelters.sites.footprint_m2` | 721,817 | m2 | Ground-floor footprint of all shelter buildings together. |
| `valencia.shelters.residents.total` | 860,025 | residents | Residents after the move in the housing plan that the shelters serve. |
| `valencia.shelters.capacity.m2_per_person` | 4.5 | m2 | Living space per person used for shelter capacity: the Sphere figure for urban settings with sanitation inside. |
| `valencia.shelters.capacity.m2_per_person_min` | 3.5 | m2 | Minimum living space per person in the Sphere standard, excluding cooking, bathing and sanitation. |
| `valencia.shelters.capacity.ground_floor` | 160,205 | residents | Shelter places on the ground floors of all sites at 4.5 m2 per person. |
| `valencia.shelters.capacity.share_of_residents` | 18.63 | % | Ground-floor shelter places per resident after the move. |
| `valencia.shelters.capacity.ground_floor_3_5m2` | 206,035 | residents | Shelter places on the ground floors of all sites at the Sphere minimum of 3.5 m2 per person. |
| `valencia.shelters.capacity.all_floors` | 489,994 | residents | Shelter places on all floors of all sites at 4.5 m2 per person, with Overture num_floors where given. |
| `valencia.shelters.walk_500m.residents` | 846,023 | residents | Residents after the move with a shelter within 500 m on foot over streets on safe ground. |
| `valencia.shelters.walk_500m.share` | 98.37 | % | Share of residents after the move with a shelter within 500 m on foot over streets on safe ground. |
| `valencia.shelters.straight_500m.share` | 99.44 | % | Share of residents after the move with a shelter within 500 m in a straight line. |
| `valencia.shelters.walk.longest_m` | 1,395 | m | Longest walk on safe streets from a lived-in 100 m cell to its nearest shelter. |
| `valencia.shelters.straight.longest_m` | 10,073 | m | Longest straight-line distance from a lived-in 100 m cell to its nearest shelter. |
| `valencia.shelters.walk.mean_m` | 285 | m | Mean walk on safe streets to the nearest shelter, weighted by residents. |
| `valencia.shelters.gap.residents` | 14,001 | residents | Residents whose nearest shelter is more than 500 m away on safe streets or not reachable on them. |
| `valencia.shelters.gap.residents_no_safe_route` | 8,046 | residents | Residents with no route on safe streets to any shelter. |
| `valencia.shelters.gap.residents_detour` | 5,254 | residents | Residents beyond 500 m on foot because of this cause: nearest shelter more than 500 m away on safe streets. |
| `valencia.shelters.gap.residents_no_safe_building` | 3,725 | residents | Residents beyond 500 m on foot because of this cause: no building on safe ground within 500 m. |
| `valencia.shelters.gap.residents_no_safe_street` | 1,959 | residents | Residents beyond 500 m on foot because of this cause: no street on safe ground within reach of the cell. |
| `valencia.shelters.gap.residents_street_island` | 3,063 | residents | Residents beyond 500 m on foot because of this cause: safe streets here do not lead to any building on safe ground. |
| `valencia.shelters.out_flood_river.zone_cells` | 3,777 | count | Number of 100 m cells in the flood_river zone that hold a road node. |
| `valencia.shelters.out_flood_river.share_within_500m` | 45.04 | % | Share of the flood_river zone cells with roads from which safe ground is within 500 m along roads. |
| `valencia.shelters.out_flood_river.longest_m` | 6,795 | m | Longest way along roads from a flood_river zone cell to safe ground. |
| `valencia.shelters.out_flood_river.without_way_out` | 391 | count | Number of flood_river zone cells whose roads do not connect to safe ground in the roads export. |
| `valencia.shelters.out_flood_river.mean_m` | 1,153 | m | Mean way along roads from a flood_river zone cell to safe ground. |
| `valencia.shelters.out_flood_coast.zone_cells` | 2,275 | count | Number of 100 m cells in the flood_coast zone that hold a road node. |
| `valencia.shelters.out_flood_coast.share_within_500m` | 22.59 | % | Share of the flood_coast zone cells with roads from which safe ground is within 500 m along roads. |
| `valencia.shelters.out_flood_coast.longest_m` | 6,795 | m | Longest way along roads from a flood_coast zone cell to safe ground. |
| `valencia.shelters.out_flood_coast.without_way_out` | 398 | count | Number of flood_coast zone cells whose roads do not connect to safe ground in the roads export. |
| `valencia.shelters.out_flood_coast.mean_m` | 1,901 | m | Mean way along roads from a flood_coast zone cell to safe ground. |
| `valencia.shelters.out_liquefaction.zone_cells` | 0 | count | Number of 100 m cells in the liquefaction zone that hold a road node. |
| `valencia.shelters.out_landslide.zone_cells` | 0 | count | Number of 100 m cells in the landslide zone that hold a road node. |
| `valencia.shelters.out_wildfire.zone_cells` | 2,290 | count | Number of 100 m cells in the wildfire zone that hold a road node. |
| `valencia.shelters.out_wildfire.share_within_500m` | 13.23 | % | Share of the wildfire zone cells with roads from which safe ground is within 500 m along roads. |
| `valencia.shelters.out_wildfire.longest_m` | 6,795 | m | Longest way along roads from a wildfire zone cell to safe ground. |
| `valencia.shelters.out_wildfire.without_way_out` | 64 | count | Number of wildfire zone cells whose roads do not connect to safe ground in the roads export. |
| `valencia.shelters.out_wildfire.mean_m` | 1,801 | m | Mean way along roads from a wildfire zone cell to safe ground. |
| `valencia.shelters.exits.count` | 6,224 | count | Number of road nodes where the ways out of a zone reach safe ground. |
| `valencia.shelters.exits.main_count` | 461 | count | Number of exit points that at least 20 road nodes in a zone lead to; these are drawn in the GeoJSON. |
| `valencia.shelters.out_network.parts_without_way_out_1km` | 25 | count | Number of road network parts of at least 1 km that have no link to safe ground in the roads export. |
| `valencia.shelters.flood_river.partial_cells` | 3,405 | count | Number of 100 m cells inside the boundary that lie only partly in the flood_river zone. |
| `valencia.shelters.flood_coast.partial_cells` | 1,973 | count | Number of 100 m cells inside the boundary that lie only partly in the flood_coast zone. |
| `valencia.shelters.buildings.safe_count` | 31,744 | count | Number of buildings whose surroundings within 30 m lie outside every counted zone. |
| `valencia.shelters.walk_network.edges_kept` | 123,732 | count | Number of street edges on safe ground used for the walks to shelters. |
<!-- shelters:end -->

## Not yet checked

- No feature has a `read_sites` receipt yet; all are `verified: false`.
- The heat proxy has not been compared with any measured street-level heat.
- Residents are spread evenly over each plan district, so cell-level residents are an approximation of the plan, not of today's population.
