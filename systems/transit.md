# Transit: demand points, river crossings and reach

The brief asks for "transit and roads where people actually live". This folder gives the network model its inputs (where the residents of the housing plan live, and where the street and rail network can cross the river zone) and measures how many residents live within 400 m of a line.

Rebuild everything with one command (standard library only, about 20 to 40 s):

```bash
(cd backend && uv run python -m twin_api.systems.transit)
```

With the network model's lines (any number of files):

```bash
(cd backend && uv run python -m twin_api.systems.transit --lines systems/<lines>.geojson)
```

Options: `--plan <districts.geojson>` reads another plan in the format of `plan/districts.geojson` (default: that file); `--radius <m>` changes the 400 m radius. Relative paths are read from the repository root. The module prints which plan version it read (name and sha256) and writes it into every output. After a rebuild, `(cd backend && uv run python -m twin_api.systems.sites)` merges the two GeoJSON files into `systems/sites.geojson`.

## Files

| File | What |
|---|---|
| `systems/demand_points.geojson` | Plan residents pooled into points, one per bin of about 400 m and road part |
| `systems/crossings.geojson` | Candidate crossings between populated road parts, with length in the zone, flood depth and residents linked |
| `systems/transit_coverage.json` | Residents within 400 m (and 800 m) of today's railways and of any `--lines` file; network parts and why residents fall outside the two halves |
| `data/numbers.d/transit.json` | Registry fragment (area `transit`) with the headline numbers; each entry points to `summary` in `systems/transit_coverage.json`, so `scripts/register.py` can check the value |
| `requests/transit.md` | Toolkit calls needed to verify the crossings |

All GeoJSON is a FeatureCollection in WGS84 (lon, lat) and follows the feature contract in `systems/README.md`. Every feature has a stable `id`, `system: "transit"`, a `kind` (`demand_point` or `crossing`), `call_ids`, `receipt: null` and `verified: false` until a `read_sites` receipt exists. The collection carries `plan` (file, version, sha256), `generated_by`, `data_version` and `boundary_ref`.

### `demand_points.geojson` (Point)

| Property | Unit | Meaning |
|---|---|---|
| `id` | text | `DP-<row>-<col>-<component>`: bin row and column on the 100 m grid of `6b9539797ece4388` (bins of 4 x 5 cells), plus the road part. Stable while the grid and the road network stay the same |
| `residents` | people | Plan residents in this bin and road part; all points add up to the plan total (860,025 for plan v0e) |
| `component` | text | Road part the residents reach without using a zone segment: `north`, `south`, `part_NN` (smaller parts, numbered by today's residents), `part_z…` (parts with no residents today), `no_road` (no kept road in the cell or a neighbouring cell) |
| `housing_area_m2` | m² | Housing area of the plan's districts inside the bin and part |
| `district_ids` | list | Plan districts that contribute |
| `metro_tram_distance_m` | m | Straight-line distance from the point to the nearest metro or tram line in today's railway data (`b7d392255c5ea965`, classes `subway` and `tram`), rounded to 10 m; `null` beyond 20 km |
| `rail_any_distance_m` | m | Same for metro, tram or rail (class `standard_gauge`) |
| `residents_near_metro_tram` | people | Residents of this point whose 50 m sample lies within 400 m (the `--radius`) of a metro or tram line. The point's own distance can exceed 400 m while some of its residents are near a line |
| `residents_near_rail_any` | people | Same for metro, tram or rail |

The collection holds `near_lines`: the radius, the classes per group, the sum of `residents_near_*` over all points and the city figure from `transit_coverage.json` for comparison. The two can differ by a few residents, from bins whose residents round to zero and therefore have no point. `residents - residents_near_metro_tram` is the number of residents of a point without a metro or tram line within the radius, the gap the network model has to close.

### `crossings.geojson` (LineString)

Each line runs from the last node of one populated road part (`side_a`) through the zone to the first node of another (`side_b`); the first coordinate is on `side_a`.

| Property | Unit | Meaning |
|---|---|---|
| `id` | text | `X-<mode>-<hash>`: hash of the geometry, independent of the plan |
| `mode` | text | `road` (all roads except footways, paths, steps, cycleways, pedestrian ways, bridleways, tracks) or `rail` |
| `rank` | count | Order by `benefit_residents_per_m`, over all crossings |
| `crosses_river_zone` | true or false | At least one 25 m sample in the river zone of the 50 m grid |
| `side_a`, `side_b` | text | Road parts joined |
| `residents_side_a`, `residents_side_b` | people | Plan residents of each part |
| `residents_joined` | people | Smaller of the two |
| `residents_catchment_a`, `residents_catchment_b` | people | Plan residents of each part whose nearest crossing end on their side, among crossings of the same mode and pair of parts, is this one (50 m samples, straight-line distance) |
| `residents_linked` | people | Smaller of the two catchments: a crossing links no more people than its smaller side brings |
| `benefit_residents_per_m` | people per m | `residents_linked / length_in_zone_m` |
| `length_m` | m | Length of the line |
| `length_in_zone_m` | m | Length in any counted zone: river and coast from the 50 m grid, liquefaction, landslide and wildfire from the 100 m grid, any share above 0 |
| `length_in_<hazard>_m` | m | Same, per zone |
| `length_in_cut_cells_m` | m | Length in 100 m cells whose largest zone share is at least 0.5 (the rule that cuts the road network) |
| `max_depth_rp500_m` | m | Deepest 1-in-500-year river flood depth over the 50 m cells in the river zone along the line |
| `max_depth_rp500_100m_m`, `max_depth_rp100_m`, `max_depth_rp10_m` | m | Same at 100 m for 1-in-500, 1-in-100 and 1-in-10 years, on the same samples, for a like-for-like comparison |
| `depth_suspect` | true or false | RP500 depth above 10 m, which the layer marks as suspect |
| `names`, `bridge_names`, `classes` | list | Street or line names and classes on the in-zone stretch |
| `tunnel_in_zone_m`, `bridge_in_zone_m` | m | Rail only: in-zone length flagged as tunnel or bridge in the railway data |
| `zone_mid_lonlat` | lon, lat | Midpoint of the in-zone stretch |

The collection also holds `connectivity_by_rank`: the residents in the largest connected part as crossings are added in rank order.

### Line files for `--lines`

A GeoJSON FeatureCollection of LineString or MultiLineString features in WGS84. An optional property `mode` (or `kind`, `class`, `type`) splits the result by mode. The result lands under `proposals` in `systems/transit_coverage.json`, with the share of plan residents and of today's residents within the radius.

## Method

1. **Demand points.** Each district of the plan is sampled on a 50 m lattice (the centres of the 50 m sub-cells of the 100 m grid). The plan declares residents per district only, so a district's residents are spread evenly over its samples. Samples are pooled into bins of 4 x 5 cells of the 100 m grid (about 400 m north-south by 390 m east-west) and split by road part. Each point sits at the centroid of its residents; residents are rounded with the largest-remainder method so they add up to the plan total.
2. **Road parts.** The street network without the segments that run through a counted zone, built exactly as `scripts/network_check.py` builds its variant `without_paths_bridge_at_0.5`. Footways, paths, steps, cycleways, pedestrian ways, bridleways and tracks are left out. A segment is cut when a 25 m sample falls in a 100 m cell whose largest counted zone share is at least 0.5, unless both ends lie outside and at most 250 m run inside. A cell belongs to the part of the first kept segment that touches it or a neighbouring cell. The script stops unless it reproduces that variant's figures in `data/derived/valencia_network_check.json` for today's residents (355,624 north, 312,692 south, 2,016 without road, 696,433 on safe cells).
3. **Crossings.** From every node where a populated part meets the rest of the network, a shortest-path search (at most 3 km) over the cut road segments, or along the railways, finds the nearest node of each other populated part. A rail node takes the part of the road network around its 100 m cell, or none if the cell's largest zone share is at least 0.5. Ways between the same two parts are duplicates when they share an in-zone edge, their in-zone midpoints are less than 120 m apart, they carry the same bridge name, or they share at least 30 % of their 50 m zone cells; the way with less length in the zones stays.
4. **Reach.** Share of residents (plan: 50 m samples of the districts; today: four samples per 100 m cell of the population band) within 400 m of a line, measured in a local metric projection. The 400 m radius is the team's proposal in the briefing; 800 m is shown as a sensitivity. The same samples give each demand point its residents near a line; they are rounded with the largest-remainder method over the points.

## Data, units and return periods

| Input | Call ID | Used for |
|---|---|---|
| 100 m grid: population, built surface, counted zone shares, river flood depth | `6b9539797ece4388` | Today's residents, zone cut, 100 m RP500 depth |
| 50 m grid: `flood_river` (m), `flood_river:in_zone` (share), `flood_coast` (share) | `b208de52e1b9ee72` | Length in the river and coast zones, RP500 depth on crossings |
| 100 m grid: `flood_river_rp100`, `flood_river_rp10` (m) | `9c59901d217b616d` | Depth at more frequent floods |
| Roads (Overture 2026-11-18.0) | `b0896891eb575025` | Road network and road crossings |
| Railways (Overture) | `b7d392255c5ea965` | Rail crossings and today's lines |
| Plan districts | sources listed in the file (`6b9539797ece4388`, `28b471bd4bc88dc6`, `9924905561477caa`, `e39384d8b7900f24`) | Residents after the moves |

River flood depth is water depth in metres, the mean over each cell, from the JRC global river flood hazard maps v2.1 (GloFAS, 1979 to 2016 baseline). `flood_river` is the 1-in-500-year flood, which defines the counted river zone (`data/layers.json`: depth above 0 and not permanent water). `flood_river_rp100` and `flood_river_rp10` are value layers for 1-in-100 and 1-in-10 years.

## Limits

- **The flood model shows the old riverbed as a river.** After the flood of 1957 Valencia moved the Turia to a new channel south of the city (team briefing); the old bed is now a park. The model gives the old bed depths of several metres even at 1-in-10 years (see the crossing table), which matches a model that does not know the diversion rather than observed floods. The crossings are where the counted zone cuts the network, not a forecast of where water will flow.
- In some cells the 1-in-100 and 1-in-10-year depths exceed the 1-in-500-year depth at 100 m (for example `X-road-f2e0d767`, Pont de les Arts). The cause is not confirmed; `requests/transit.md` asks for a `read_sites` check, which also returns the toolkit's suspect flags.
- Distance is measured to the line, not to stations: the toolkit has no station layer. For metro and tram this overstates access; long-distance and freight tracks are counted under `rail` although trains do not stop there. Railway class `unknown` (for example "Túnel passant") is left out of the reach figures because its status is not in the data; it still appears as a crossing.
- Residents are spread evenly within each plan district, since the plan declares residents per district only.
- Pedestrian-only bridges (for example Pont de Sant Josep, Pont dels Serrans, Pont de la Mar) are footways or pedestrian ways and therefore outside the road network; they would add walking crossings.
- A crossing's catchment depends on the other candidates: where two crossings share an access point (Pont de Campanar and Pont del Nou d'Octubre on the north bank), one of them gets most of that side.
- The 3 km search limit and the duplicate rules are choices of this script; changing them changes the candidate list, not the network parts.

## Why some residents are in neither half

Today, 4 % of the residents on safe cells are in neither the north nor the south half. The generated block below breaks this down: residents with no kept road nearby, a handful of parts with 1,000 or more residents (most cut off by the river or coast zone; one is touched by no cut segment and reaches the city boundary), and many small fragments. Most residents of the small fragments sit in parts that no cut segment touches: they are separated because the network leaves out footways and tracks, or because their link runs outside the city boundary where the roads export stops, not because of a zone. With footways and tracks kept, the share in neither half falls (figure below). In the plan the number of residents in neither half rises, because the plan moves people into some of these parts; the housing plan session can use `component` in `demand_points.geojson` to steer new homes into the two halves.

## Results

<!-- BEGIN GENERATED BY backend/twin_api/systems/transit.py -->

Plan read: `plan/districts.geojson`, version `valencia_housing_v0`, sha256 `9ea6dc900f54f7b6`, 128 districts, 860,025 residents. Rebuild: `cd backend && uv run python -m twin_api.systems.transit`.

### Network halves

| | today (safe cells) | plan |
|---|---:|---:|
| north | 355,624 | 427,003 |
| south | 312,692 | 362,350 |
| neither half | 28,117 (4.0%) | 70,672 |
| of which no road nearby | 2,016 | 6,852 |

Parts with 1,000 or more residents today besides the two halves, and the zones on the cut road segments that touch them (metres of cut segment in cells where that zone's share is at least 0.5):

| part | centre (lon, lat) | residents today | plan | cut by |
|---|---|---:|---:|---|
| part_03 | -0.3667, 39.4438 | 2,911 | 6,696 | flood_river 100% |
| part_04 | -0.4033, 39.4784 | 1,823 | 2,060 | flood_river 100% |
| part_05 | -0.4115, 39.4411 | 1,608 | 1,108 | no zone; reaches the city boundary |
| part_06 | -0.3341, 39.45 | 1,533 | 3,090 | flood_river 96%, flood_coast 4% |
| part_07 | -0.4058, 39.4956 | 1,108 | 1,396 | flood_river 100% |
| part_08 | -0.3233, 39.4434 | 1,049 | 3,367 | flood_coast 66%, flood_river 34%; reaches the city boundary |

With footways, paths, steps, cycleways, pedestrian ways and tracks kept (variant all_ways_bridge_at_0.5 in `data/derived/valencia_network_check.json`), 18,956 of today's safe residents are in neither half.

Smaller parts today: 124 with 16,068 residents; by the zone with the most metres on the cut segments that touch them: none 9,286, boundary_edge 2,115, flood_coast 1,914, flood_river 1,909, wildfire 845.

### North-south crossings over the river zone, ranked by linked residents per metre in a zone

| rank | id | mode | names | in zone m | max depth RP500 50 m | RP500 / RP100 / RP10 100 m | catchment N / S | linked per m |
|---:|---|---|---|---:|---:|---|---|---:|
| 1 | `X-rail-1f21467f` | rail (metro; tunnel 442 m) | no name | 442 | 6.18 | 5.8 / 5.16 / 3.96 | 158,929 / 172,701 | 359.9 |
| 2 | `X-rail-e3389fb1` | rail (unknown; tunnel 438 m) | Túnel passant | 438 | 6.98 | 6.55 / 6.09 / 5.24 | 76,647 / 75,261 | 171.6 |
| 3 | `X-rail-23fb8e32` | rail (metro; tunnel 302 m) | no name | 284 | 3.87 | 3.62 / 3.32 / 7.57 | 88,849 / 31,809 | 111.9 |
| 4 | `X-rail-542208da` | rail (unknown, tram; tunnel 0 m) | no name | 1,007 | 3.01 | 2.45 / 2.25 / 1.88 | 102,575 / 82,579 | 82.0 |
| 6 | `X-road-a301db3c` | road | Pont de les Flors Alcaldessa Rita Barberá; Passeig de l'Albereda | 410 | 8.03 | 7.44 / 7.06 / 6.41 | 26,606 / 35,155 | 64.9 |
| 7 | `X-road-5be2cb42` | road | Avinguda de Pius XII; Pont de les Glòries Valencianes | 431 | 6.19 | 3.74 / 3.24 / 2.4 | 67,955 / 25,099 | 58.3 |
| 8 | `X-road-5c83308c` | road | Pont d'Aragó; Plaça de Saragossa | 345 | 6.94 | 6.55 / 6.09 / 5.24 | 58,706 / 15,200 | 44.0 |
| 9 | `X-road-2ced2dae` | road | Pont de Montolivet; Plaça d'Europa | 402 | 3.85 | 3.57 / 3.35 / 2.96 | 16,470 / 33,475 | 40.9 |
| 10 | `X-road-f2e0d767` | road | Pont de les Arts; Carrer del Pare Ferris | 425 | 2.96 | 2.61 / 8.23 / 7.16 | 59,277 / 13,335 | 31.4 |
| 13 | `X-road-c51bdc35` | road | Pont de l'Assut de l'Or; Avinguda del Professor López Piñero (Historiador de la Medicina) | 686 | 3.01 | 2.45 / 2.25 / 1.88 | 76,821 / 17,724 | 25.8 |
| 15 | `X-road-95d5009c` | road | Pont de l'Àngel Custodi; Carrer de l'Alcalde Reig | 327 | 6.43 | 5.6 / 5.23 / 4.53 | 7,990 / 64,739 | 24.4 |
| 17 | `X-road-fb05b534` | road | Pont de Fusta; Carrer del Cronista Rivelles | 402 | 8.87 | 7.76 / 7.36 / 6.62 | 40,757 / 8,081 | 20.1 |
| 18 | `X-road-9774c263` | road | Carrer d'Alboraia; Pont de la Trinitat | 289 | 6.57 | 6.75 / 6.4 / 5.76 | 42,672 / 4,753 | 16.4 |
| 21 | `X-road-73536a54` | road | Pont del Real; Carrer del Pla del Real | 482 | 7.43 | 6.38 / 6.03 / 5.33 | 25,328 / 5,411 | 11.2 |
| 36 | `X-road-533ed1cb` | road | Pont del Regne de València; Passeig de l'Albereda | 211 | 6.42 | 5.93 / 5.62 / 5.08 | 1,083 / 2,563 | 5.1 |
| 51 | `X-road-bec6204b` | road | Pont de Campanar; Avinguda de Pérez Galdós | 297 | 8.0 | 7.59 / 7.2 / 6.5 | 682 / 71,680 | 2.3 |
| 101 | `X-road-32a89756` | road | Avinguda de Manuel de Falla; Pont del Nou d'Octubre | 826 | 5.74 | 4.43 / 3.98 / 3.19 | 641 / 65,001 | 0.8 |
| 128 | `X-road-c1c1d8df` | road | Pont de l'Exposició; Carrer d'Armando Palacio Valdés | 304 | 3.87 | 3.62 / 3.32 / 5.91 | 2,013 / 135 | 0.4 |

Besides these, `systems/crossings.geojson` holds 209 crossings to or between the smaller parts: 4 rail to north, 16 rail to parts, 5 rail to south, 36 road to north, 106 road to parts, 42 road to south.

Largest connected part once road crossings are hardened in rank order: 5: 427,003, 6: 789,353, 7: 789,353, 8: 789,353, 9: 789,353, 10: 789,353.

### Reach: residents within 400 m of a line

Track km sums every line feature inside the boundary, so parallel tracks count more than once.

| lines | track km | plan 400 m | today 400 m | plan 800 m | today 800 m |
|---|---:|---:|---:|---:|---:|
| metro (today's railways) | 97.3 | 38.8% | 37.2% | 65.9% | 64.0% |
| tram (today's railways) | 49.8 | 34.0% | 32.3% | 59.4% | 56.7% |
| metro and tram (today's railways) | 147.1 | 61.6% | 58.8% | 86.4% | 85.5% |
| rail (today's railways) | 302.5 | 21.0% | 19.3% | 39.6% | 37.5% |
| metro tram rail (today's railways) | 449.6 | 72.4% | 69.2% | 97.0% | 94.6% |

Per demand point (`metro_tram_distance_m`, `residents_near_metro_tram`): 330,158 plan residents have no metro or tram line within 400 m. 347 points have none of their residents near such a line; together they hold 177,188 residents. The ten points with the most residents beyond the radius:

| point | road part | residents | of them beyond the radius | distance of the point to metro or tram (m) |
|---|---|---:|---:|---:|
| `DP-028-017-north` | north | 5,095 | 5,095 | 690 |
| `DP-031-012-south` | south | 4,678 | 4,678 | 840 |
| `DP-031-013-south` | south | 4,678 | 4,678 | 820 |
| `DP-028-018-north` | north | 5,167 | 4,650 | 550 |
| `DP-029-018-north` | north | 4,650 | 4,650 | 800 |
| `DP-030-013-south` | south | 4,678 | 4,620 | 630 |
| `DP-025-012-south` | south | 4,487 | 4,487 | 710 |
| `DP-025-011-south` | south | 4,908 | 4,479 | 560 |
| `DP-029-019-north` | north | 4,650 | 4,456 | 580 |
| `DP-025-013-south` | south | 5,015 | 4,421 | 520 |

<!-- END GENERATED -->

## Crossings by flood event, and the moved residents

`twin_api.systems.transit_events` (`backend/twin_api/systems/transit_events.py`) reads the outputs above and writes `systems/crossings_events.json` and `systems/transit_moves.json`. Run it after `twin_api.systems.transit`:

```bash
(cd backend && uv run python -m twin_api.systems.transit_events)
```

**Crossings by flood event.** For each of the 18 north-south crossings, samples every 10 m along the line are classed as deck, tunnel or at grade:
- **Deck:** a road segment whose name says it is a bridge (`pont`, `puente`, `pasarel`), or a railway segment flagged `is_bridge`. Overture names only part of most spans, so the deck also covers the contiguous bed next to it where the 1-in-500-year depth on the 50 m grid is at least 1 m.
- **Tunnel:** a railway segment flagged `is_tunnel`.
- **At grade:** everything else.

Decks are assumed to clear the water and tunnels to stay dry, because the toolkit has no deck heights, tunnel portals or station entrances. A crossing is open for a vehicle in an event when the deepest water on its at-grade samples inside the river zone (the approach depth) is at or below that vehicle's limit:

| Vehicle | Limit | Source |
|---|---:|---|
| Car | 0.30 m | Pregnolato, Ford, Wilkinson and Dawson (2017), Transportation Research Part D 55, 67-81, [doi:10.1016/j.trd.2017.06.020](https://doi.org/10.1016/j.trd.2017.06.020): a road counts as impassable once standing water reaches 30 cm, the depth at which passenger cars start to float |
| Bus | 0.50 m | Australian Institute for Disaster Resilience (2017), [Guideline 7-3 Flood Hazard](https://knowledge.aidr.org.au/media/3518/adr-guideline-7-3.pdf), Table 2: class H2 (unsafe for small vehicles) ends at 0.5 m still water depth; above it class H3 is unsafe for vehicles. The guideline's 2 m/s velocity limit is not checked, because the toolkit has no flow velocity |
| Train, tram | 0.17 m | GB Rule Book as summarised by [RSSB project T1052](https://www.rssb.co.uk/research-catalogue/CatalogueItem/T1052): with water above the rail head a train needs permission from operational control. 0.17 m is the height of rail profile 60E1 (EN 13674-1), with the sleeper top taken at ground level |

The three events (1-in-10, 1-in-100 and 1-in-500 years) are read from the 100 m grids so that they compare like for like. The 1-in-500-year depth on the 50 m grid is shown as a check, because a 100 m cell mixes the deep bed with the banks; where the two disagree, the 100 m result is the conservative one and the hardening uses it. A crossing is marked `open_question` when the 1-in-10 or 1-in-100-year depth exceeds the 1-in-500-year depth on the same sample; the cause is asked of Johannes in PR #20 (question T4).

Per event the file gives:
- the open crossings per vehicle;
- the residents of each half who lose every crossing of a mode;
- the plan residents whose nearest crossing closes (the catchments in `systems/crossings.geojson`);
- how many crossings, taken in order of benefit, must be hardened so that each half keeps at least two open crossings per mode in the 1-in-500-year flood. Every north-south crossing serves both halves, so the count is the same for north and south.

**Moved residents.** `plan/cells.csv` gives today's residents of the cells the plan empties (`role` `move_zone` or `move_edge`) and the residents moved into each cell (`moved_in`). Each cell is sampled at four points, as today's residents are above. The file compares the share within 400 m of a metro or tram line before and after the move with the residents who stay and with the whole city (the same cells method). The 61.6 % city figure of `transit_coverage.json` spreads each district's residents evenly over the district (district method), so it differs slightly from the cells method.

**Limits.**
- The flood model keeps the old Turia bed as a river (see Limits above). The deck and tunnel assumptions decide most results: without them every road crossing would close in every event.
- Bridge names in the road data mark the deck only approximately.
- Distances are to the line, not to stations.

<!-- BEGIN GENERATED BY twin_api.systems.transit_events -->

Plan `valencia_housing_v0`, sha256 `9ea6dc900f54f7b6`. Rebuild: `cd backend && uv run python -m twin_api.systems.transit_events` (after `twin_api.systems.transit`).

Limits used: car 0.3 m; bus 0.5 m; rail 0.17 m (sources in the section above and in `systems/crossings_events.json`).

Approach depth is the deepest water on the at-grade samples inside the river zone. Columns per event: 1-in-10, 1-in-100 and 1-in-500 years on the 100 m grids, then 1-in-500 years on the 50 m grid as a check.

| crossing | mode | rank | at grade in zone (m) | deck or tunnel in zone (m) | approach depth 10 / 100 / 500 / 500 at 50 m (m) | open 10 / 100 / 500 / 500 at 50 m | open question |
|---|---|---:|---:|---:|---|---|---|
| `X-rail-1f21467f`  | rail | 1 | 0 | 453 | 0.00 / 0.00 / 0.00 / 0.00 | rail: open / open / open / open | no |
| `X-rail-e3389fb1` Túnel passant | rail | 2 | 0 | 445 | 0.00 / 0.00 / 0.00 / 0.00 | rail: open / open / open / open | no |
| `X-rail-23fb8e32`  | rail | 3 | 0 | 297 | 0.00 / 0.00 / 0.00 / 0.00 | rail: open / open / open / open | yes: rp10 +5.02 m |
| `X-rail-542208da`  | rail | 4 | 717 | 289 | 1.88 / 2.25 / 2.45 / 3.01 | rail: closed / closed / closed / closed | no |
| `X-road-a301db3c` Pont de les Flors | road | 6 | 81 | 397 | 1.32 / 0.33 / 0.38 / 0.10 | car: closed / closed / closed / open; bus: closed / open / open / open | yes: rp10 +1.32 m |
| `X-road-5be2cb42` Pont de les Glòries Valencianes | road | 7 | 218 | 235 | 0.00 / 0.44 / 0.85 / 0.89 | car: open / closed / closed / closed; bus: open / open / closed / closed | no |
| `X-road-5c83308c` Pont d'Aragó | road | 8 | 46 | 301 | 1.89 / 2.39 / 2.66 / 0.69 | car: closed / closed / closed / closed; bus: closed / closed / closed / closed | no |
| `X-road-2ced2dae` Pont de Montolivet | road | 9 | 59 | 377 | 0.22 / 0.43 / 0.55 / 1.00 | car: open / closed / closed / closed; bus: open / open / closed / closed | no |
| `X-road-f2e0d767` Pont de les Arts | road | 10 | 134 | 314 | 0.48 / 1.02 / 1.35 / 1.04 | car: closed / closed / closed / closed; bus: open / closed / closed / closed | yes: rp10 +4.90 m, rp100 +5.97 m |
| `X-road-c51bdc35` Pont de l'Assut de l'Or | road | 13 | 389 | 382 | 0.43 / 0.76 / 0.92 / 1.00 | car: closed / closed / closed / closed; bus: open / closed / closed / closed | no |
| `X-road-95d5009c` Pont de l'Àngel Custodi | road | 15 | 163 | 200 | 1.85 / 2.21 / 2.56 / 0.59 | car: closed / closed / closed / closed; bus: closed / closed / closed / closed | no |
| `X-road-fb05b534` Pont de Fusta | road | 17 | 141 | 363 | 2.88 / 3.49 / 3.82 / 0.79 | car: closed / closed / closed / closed; bus: closed / closed / closed / closed | no |
| `X-road-9774c263` Pont de la Trinitat | road | 18 | 58 | 299 | 0.72 / 1.20 / 1.46 / 0.80 | car: closed / closed / closed / closed; bus: closed / closed / closed / closed | no |
| `X-road-73536a54` Pont del Real | road | 21 | 47 | 435 | 0.21 / 0.28 / 0.31 / 0.40 | car: open / open / closed / closed; bus: open / open / open / open | no |
| `X-road-533ed1cb` Pont del Regne de València | road | 36 | 0 | 259 | 0.00 / 0.00 / 0.00 / 0.00 | car: open / open / open / open; bus: open / open / open / open | no |
| `X-road-bec6204b` Pont de Campanar | road | 51 | 95 | 222 | 1.91 / 2.48 / 2.84 / 0.76 | car: closed / closed / closed / closed; bus: closed / closed / closed / closed | no |
| `X-road-32a89756` Pont del Nou d'Octubre | road | 101 | 364 | 578 | 1.02 / 1.49 / 1.83 / 3.06 | car: closed / closed / closed / closed; bus: closed / closed / closed / closed | no |
| `X-road-c1c1d8df` Pont de l'Exposició | road | 128 | 69 | 308 | 1.60 / 1.98 / 2.17 / 0.00 | car: closed / closed / closed / open; bus: closed / closed / closed / open | yes: rp10 +2.29 m |

| event | vehicle | open | plan residents losing their nearest crossing (north / south) | plan residents cut off from the other bank (north / south) | today's residents cut off (north / south) |
|---|---|---:|---|---|---|
| 1-in-10-year | car | 4 of 14 | 316,165 / 295,803 | 0 / 0 | 0 / 0 |
| 1-in-10-year | bus | 6 of 14 | 180,067 / 264,744 | 0 / 0 | 0 / 0 |
| 1-in-10-year | rail | 3 of 4 | 102,575 / 82,579 | 0 / 0 | 0 / 0 |
| 1-in-100-year | car | 2 of 14 | 400,590 / 354,377 | 0 / 0 | 0 / 0 |
| 1-in-100-year | bus | 5 of 14 | 289,559 / 260,648 | 0 / 0 | 0 / 0 |
| 1-in-100-year | rail | 3 of 4 | 102,575 / 82,579 | 0 / 0 | 0 / 0 |
| 1-in-500-year | car | 1 of 14 | 425,918 / 359,788 | 0 / 0 | 0 / 0 |
| 1-in-500-year | bus | 3 of 14 | 373,984 / 319,222 | 0 / 0 | 0 / 0 |
| 1-in-500-year | rail | 3 of 4 | 102,575 / 82,579 | 0 / 0 | 0 / 0 |
| 1-in-500-year (50 m grid) | car | 3 of 14 | 397,299 / 324,498 | 0 / 0 | 0 / 0 |
| 1-in-500-year (50 m grid) | bus | 4 of 14 | 371,971 / 319,087 | 0 / 0 | 0 / 0 |
| 1-in-500-year (50 m grid) | rail | 3 of 4 | 102,575 / 82,579 | 0 / 0 | 0 / 0 |

Hardening for the 1-in-500-year flood, at least 2 open crossings per mode for each half (every north-south crossing serves both halves):

- car: 1 open without hardening; harden 1: `X-road-a301db3c` Pont de les Flors (26,606 residents linked).
- bus: 3 open without hardening; harden 0: none.
- rail: 3 open without hardening; harden 0: none.

### Moved residents and metro or tram within 400 m

| group | residents | within 400 m | share | median distance (m) |
|---|---:|---:|---:|---:|
| moved residents, before (old homes) | 169,936 | 61,041 | 35.9% | 570 |
| moved residents, after (new homes) | 169,936 | 91,984 | 54.1% | 360 |
| residents who stay | 690,089 | 444,887 | 64.5% | 270 |
| whole city after the plan (cells method) | 860,025 | 536,871 | 62.4% | 290 |
| whole city after the plan (district method, `transit_coverage.json`) | | | 61.6% | |

Before the move, by the zone that empties the home:

| origin | residents | share within 400 m |
|---|---:|---:|
| boundary edge | 6,657 | 47.4% |
| flood coast | 12,248 | 4.7% |
| flood river | 138,283 | 41.4% |
| wildfire | 12,749 | 0.3% |

<!-- END GENERATED BY twin_api.systems.transit_events -->
