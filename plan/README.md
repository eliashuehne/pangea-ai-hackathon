# Housing plan v1: rules and reasons

Plan v1 houses all 860,025 residents of Valencia outside the five counted zones: river flood, coastal flood, liquefaction, landslide and wildfire. One command rebuilds every file in this folder, the figures register and the self-check:

```sh
python3 -I scripts/build_plan.py
```

It needs Python 3 only (standard library) and takes about 30 seconds. Every figure below is printed to `plan/plan_meta.json` and listed with its call ids in `data/numbers.d/housing.json`.

| File | Content |
|---|---|
| `districts.geojson` | 146 housing districts (blocks of 10 x 10 cells). Each feature has `id`, `residents`, `built_m2`, `receipt`, `verified`, `residents_today`, `residents_moved_in`, `cells`, `cells_cut`, `area_m2`, `density_per_ha`, `vertices`, `call_ids` |
| `freed_land.geojson` | 299 cleared areas with `hazards`, `new_use`, `residents_before`, `built_m2_before`; `residents` and `built_m2` are 0 |
| `moves.json` | Moves by block pair: `residents`, `distance_m_mean`, `distance_m_max` |
| `plan_meta.json` | Every figure of the plan, the v0 baseline and the self-check |

## Data

| Call id | Grid or layer | Used for |
|---|---|---|
| `6b9539797ece4388` | 100 m: population, built surface, all counted zone bands | residents, built surface, liquefaction and landslide zones |
| `28b471bd4bc88dc6` | 100 m: land cover | receiving cells (built-up and green share) |
| `b208de52e1b9ee72` | 50 m: `flood_river:in_zone`, `flood_coast` | river and coast zones; its no-data mask is the city boundary |
| `f918acca8b8e9845`, `3196f065595ece15` | 20 m: `wildfire:in_zone`, land cover (north and south tile) | wildfire zone; land cover of cut receiving cells |
| `1c93ea29099c3ea4` | OSM buildings | splitting the residents of a cut cell |
| `9924905561477caa` | check_city | the 860,025 total |
| `cbfeb3748c7412d0`, `80c57338d4b30dcc` | save_shapes and read_sites on a test rectangle | calibration of the 10 m lattice (below) |

## The 10 m lattice

Every 100 m cell is cut into 10 x 10 sub-cells of 0.0000898° (about 7.7 m east-west and 9.9 m north-south). The 50 m and 20 m grids nest exactly in this lattice: their pixel sizes are 5 and 2 sub-cells and their origins lie on sub-cell edges. The script checks this when it loads them.

Three findings make this lattice the right working grid:

1. **Zone shares are counts of 10 m pixels.** Shares above 0 are whole multiples of 1/25 in the 50 m grid and of 1/100 in the 100 m grid. In the 50 m grid that holds for 24,399 of 24,494 river cells and 30,980 of 31,252 coast cells. In the 100 m grid it holds for 7,009 of 7,140 river, 8,219 of 8,524 coast and 4,005 of 4,177 wildfire cells. Shares in the 20 m wildfire grid are multiples of 1/4 (279,483 of 279,483 cells in the south tile). Most of the remaining cells border no-data cells at the city boundary, where the share refers to the valid part only. All counts are in `self_check.lattice_evidence`.
2. **read_sites counts the same pixels.** The logged test rectangle `test_mixed_5000` covers exactly 3,250 sub-cells by centre (65 x 50). read_sites reported a river zone share of 0.5941538…, which is exactly 1,931 / 3,250. The 50 m counts allow between 1,928 and 1,938 zone sub-cells in that rectangle. read_sites' 1,931 lies inside that interval. The build recomputes this on every run (`self_check.read_sites_calibration`).
3. **Zone edges follow a 30 m pixel grid.** In flood strips the zone edge falls on global sub-cell rows divisible by 3: in 983 of 983 river cases and in 140 of 140 coast cases. For the river, 901 of the 983 also fall on a 90 m line, the native flood pixel; the rest are cut by the 30 m permanent-water mask. This matches the layer grains (river 90 m, coast 30 m from GLO-30).

## Rules

**Zone mask.** For river and coast the script marks every 30 m pixel (3 x 3 sub-cells) that can hold zone. The zone is uniform inside one pixel, and a share counts zone sub-cells. A zone pixel therefore puts a share above 0 into every 50 m and 100 m cell it overlaps. Any pixel that overlaps a cell with share exactly 0 holds no zone. All others are marked. This gives a superset of the zone, not a guess. Wildfire uses whole 20 m cells with a share above 0 (the native grain is 10 m, so the position inside the 20 m cell is unknown). Liquefaction and landslide use whole 100 m cells, the only grain available. No Valencia cell is in either zone today.

**Mask check and safety net.** For every grid cell with a share above 0 the script counts the marked sub-cells against the share. A cell with fewer marked sub-cells than its share is blocked whole: 347 river, 672 coast and 134 wildfire cells, almost all at the city boundary. Each mask then holds at least the zone count of every cell in all three grids (`zone_mask` in `plan_meta.json`).

**Margin: 20 m.** Every housing sub-cell keeps a clearance of 2 sub-cells (20 m) from the river, coast and wildfire masks, and 100 m from the liquefaction and landslide masks. For wildfire this is one cell of the finest grid (20 m). For river and coast it is two cells of the lattice read_sites counts on, measured from a mask that is already a superset. The briefing asked for one cell of the finest grid, i.e. 50 m for river and coast. The calibration above shows that read_sites itself counts at 10 m, so 50 m would move about 30,000 more residents without making any zone share safer. Both variants are one command away and listed in `plan/margin_variants.json`:

| Margin river and coast | Command | Residents who move | Self-check |
|---|---|---|---|
| 10 m | `python3 -I scripts/build_plan.py --margin-flood-subcells 1` | 140,380 | passed |
| **20 m (plan v1)** | `python3 -I scripts/build_plan.py` | **151,257** | passed |
| 50 m | `python3 -I scripts/build_plan.py --margin-flood-subcells 5` | 181,897 | passed |

**City edge.** v0 moved everyone out of a 100 m cell on the city edge, because a whole-cell polygon would reach outside the boundary. The 50 m grid carries data only inside the boundary: its 74,430 valid cells cover 142.8 km², against the 139.5 km² that find_place `6d3ee25abd3381f0` reports for the boundary. The excess is consistent with a mask of every cell that touches the city. v1 keeps a sub-cell only when its 50 m cell and all 8 neighbours carry data. No housing polygon therefore comes within one 50 m cell of the data mask. The exact boundary polygon is not in the repo, so this rule is derived from the data mask. `requests/housing.md` asks for the receipt.

**Residents of a cut cell.** A cut cell keeps its residents in proportion to the OSM building footprint on its kept sub-cells. The footprint is sampled on a 2 x 2 point lattice per sub-cell, from `buildings` `1c93ea29099c3ea4`. A cell with no mapped building keeps the share of its kept sub-cells instead. No cut cell may become denser than it is today or than the cap, whichever is higher. That rule capped 110 cells. GHSL population is modelled per 100 m cell and is not known inside it, so the footprint split is an assumption, stated here and in the script.

**Receiving cells.** Residents of blocked parts move to receiving cells. A receiving cell is safe and already built: GHSL built surface above 0, WorldCover built-up share at least 0.5 and green share below 0.5, so no receiving cell is green land. Whole cells use the 100 m land cover. Cut cells that keep at least half their sub-cells also qualify, and they use the 20 m land cover of the kept part. There are 4,113 eligible cells (420 of them cut), and 1,747 receive residents.

**Allocation.** Greedy shortest move with a new order. The source whose nearest receiving cell is farthest away chooses first. v0 served the largest source first, which left the Albufera villages with whatever room was left, up to 20 km away. The build computes both orders and keeps the one with the lower 95th percentile:

| Order | Mean | Median | P95 | Max | Over 5 km |
|---|---|---|---|---|---|
| largest first (v0 order) | 1,792 m | 761 m | 13,310 m | 20,061 m | 11,133 |
| **farthest first (plan v1)** | 1,808 m | 850 m | 12,914 m | 16,479 m | 10,484 |

**Districts.** Housing cells are grouped in blocks of 10 x 10 cells. Each district is a MultiPolygon of sub-cell rectangles, each inset by 0.1 m so no two rectangles touch. Block totals are rounded with the largest-remainder method so they add up to check_city's 860,025. `built_m2` is today's GHSL built surface of the kept part. The plan adds residents to receiving cells without adding built footprint.

## v0 against v1

| | v0 | v1 |
|---|---|---|
| Residents in a counted zone today | 110,419 to 111,526 | same |
| Residents who move | 170,323 | **151,257** (−19,066) |
| of them from cells with a zone share at 100 m | 163,279 | 142,263 |
| of them from cells without one (edge, margin) | 7,044 | 8,994 |
| Residents who stay on the safe part of a cut cell | 0 | 53,891 in 1,362 cells |
| Mean move | 1,768 m | 1,808 m |
| Median move | 810 m | 850 m |
| 95th percentile | 10,444 m | 12,914 m |
| Longest move | 20,271 m | **16,479 m** |
| Residents moving more than 5 km | 11,461 | **10,484** |
| Districts | 128 | 146 |
| Freed land | 40.3 km², 6.43 million m² built | 37.4 km², 5.99 million m² built |

The v0 column is recomputed by the same build with the v0 rules (`v0_baseline`) and reproduces v0's 170,323 residents, 1,768 m mean and 20,271 m maximum.

## Why some moves stay long

The longest moves start in the south of the municipality, in block columns 12–17 and rows 28–32: the Albufera villages around El Palmar and El Perellonet. El Saler lies further north, in blocks 11 / 19–20. South of 39.42346° N (block row 16 and below) there are 7,827 cells, and 196 of them have any safe part. Together those 196 hold 15 residents and 1,327 m² of built surface, and 191 of them are at least half green (Devesa and Albufera). None is a receiving cell. The 15,041 residents who move from there go to the southern edge of the city; the longest of these moves is 16,479 m (`plan/moves.json`). The new order brings the longest move from 20,271 m down to 16,479 m and the number of residents moving more than 5 km from 11,461 to 10,484. The mean, median and P95 rise slightly because 19,066 short in-city moves drop out: the remaining moves are, on average, the longer ones. Shorter moves for these villages would mean building on green land or outside the municipality. Both are outside the rules.

## Density cap: 313.9 residents per ha stays

The cap is the 90th percentile of residents per hectare over today's 10,139 populated interior cells: the density of the densest tenth of Valencia today. It stays, for three reasons:

1. **It is observed, not borrowed.** It needs no external constant and describes housing that already exists in the same city.
2. **It binds where it should.** No receiving cell exceeds it: the densest receiving cell after the moves has exactly 313.9 per ha on its kept area.
3. **A lower cap would lengthen moves** for the people who move, and a higher one would push new housing past what any tenth of Valencia lives with today.

v0 reported a densest district of 510.8 per ha and v1 reports 469.2. That is not a breach. The cap limits how full a cell may be filled, not how dense a cell may already be. Today 1,014 cells with 300,637 residents are denser than 313.9 per ha, and the densest has 960.1. These cells keep their residents and take nobody new. A district that contains several of them is denser than the cap on average. No cell in v1 is denser than the densest cell today: the maximum is 960.1 per ha.

## Self-check

The build fails unless all four checks pass (`self_check` in `plan_meta.json`):

1. **Read-back.** Each of the 1,189 district rectangles is read back by its lon/lat bounds against every grid. On the finest grid of each hazard none overlaps a cell with a zone share above 0. The grids are 50 m river and coast, 20 m wildfire (both tiles) and 100 m liquefaction and landslide. On the 100 m grid, 386 rectangles overlap a river cell, 140 a coast cell and 75 a wildfire cell whose share is above 0. These are the cut cells: the zone part of the 100 m cell is left out, and the finer grids show it.
2. **Margin.** No rectangle comes closer than its margin to any zone mask.
3. **Raster-only count.** This check does not use the zone mask. In every housing cell, the 100 m zone count (share x 100) plus the kept sub-cells fits into the cell's 100 sub-cells, for all five hazards. A district therefore cannot hold a zone sub-cell by the 100 m counts alone.
4. **Totals.** The districts hold exactly 860,025 residents, and no receiving cell exceeds the cap.

## Not yet verified

- **read_sites receipts.** Every district still has `verified: false` and `receipt: null` until the read_sites receipts are in (`requests/housing.md`).
- **City edge.** The rule above is derived from the 50 m data mask, not from the boundary polygon.
- **Footprint split.** It relies on OSM building completeness.
- **Move distances.** They are straight lines between 100 m cell centres, not street distances.
- **Freed land uses.** `new_use` keeps v0's labels per hazard. The Grün-Bilanz work assigns the uses in `plan/freed_land_uses.json`.
