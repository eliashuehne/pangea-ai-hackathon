# Shelters and routes out

System `shelters`. The brief asks for shelters and routes out on safe ground, close to the people who need them. One command rebuilds every file below:

```
uv run python -m twin_api.systems.shelters (from backend/)
```

All settings, with the reason for each choice, are in `systems/shelters_config.json`. The current figures are in `systems/shelters_meta.json` under `kpi`, and in the register under `valencia.shelters.*`.

## Inputs

| Input | Source |
|---|---|
| Residents after the move | `plan/districts.geojson` (declared residents per district) |
| Parks on freed land | `plan/freed_land.geojson` |
| Population, built surface, counted zone bands, 100 m | `export_grid` `6b9539797ece4388` |
| River and coast zones and elevation, 50 m | `export_grid` `b208de52e1b9ee72` |
| Streets | `export_features` `b0896891eb575025` (Overture 2026-11-18.0) |
| Buildings with floors | `export_features` `1c93ea29099c3ea4` (Overture 2026-11-18.0) |

## Method

1. **Safe ground.** A point is on safe ground when its 100 m cell lies inside the city and every counted zone band is 0 (river, coast, liquefaction, landslide, wildfire), and its 50 m cell has a river and coast zone share of 0. Heat and quake shaking are city-wide and not counted.
2. **Streets on safe ground.** Every street except motorways and trunk roads, split at its vertices. A street edge is safe when points every 10 m along it lie on safe ground. Residents walk on safe edges only.
3. **Residents per cell.** Each district's declared residents are spread over its 100 m cells (today's residents where they live today, residents who move in by built surface), in whole people that add up to the district total. They start at the cell centre and walk in a straight line over safe cells to the nearest safe street, at most 150 m.
4. **Candidate sites.** In every safe cell away from the city edge, the existing building with the most floor area (footprint times floors), if its footprint with 25 m to spare lies on safe ground in both grids. Where no such building exists, a smaller building on safe ground. Where neither exists, a new shelter inside the home block.
5. **Selection.** Greedy cover: the candidate that brings the most residents not yet within the walk limit is taken, existing large buildings first, smaller buildings next, new shelters last. Sites whose residents all have another site within the limit are dropped.
6. **Catchment and size.** Every home cell belongs to its nearest site by walk. A site holds every resident of its catchment at once, at 3.5 m2 of covered space per person (UNHCR Emergency Handbook, emergency shelter standard for warm climates, based on the Sphere standards 2018: https://emergency.unhcr.org/emergency-assistance/shelter-camp-and-settlement/shelter/emergency-shelter-standard).
7. **Routes out.** For every district, the walk from its most populated cell to its site. For every park on freed land in a river or coastal flood zone, the shortest walk out to safe ground from which safe streets lead to a shelter, from the park's street point farthest from safety and from its centre, and the onward walk to the nearest shelter.
8. **Receipts.** `backend/twin_api/systems/shelter_receipts.py` reads the sites with `read_sites` in groups of ten points (MultiPoint). For a MultiPoint, `read_sites` returns the share of its points inside each zone, so a zone share of 0 means that every site of the group lies outside that zone. The receipts are kept in `systems/shelter_receipts.json` and copied into each site as `receipt`.

## Files

| File | Content |
|---|---|
| `shelters.geojson` | One point per site. `kind` is `existing_building` or `new_shelter`; measures: `residents_served`, `capacity_people`, `floor_area_needed_m2`, `walk_max_m`, `walk_mean_m`, `residents_within_limit`, building footprint and floors, `elevation_m`, zone shares from the grids and from the receipt |
| `shelter_buildings.geojson` | Footprints of the buildings used as shelters, with floors and height for extrusion |
| `shelter_routes.geojson` | `district_to_shelter`, `park_exit` and `park_to_shelter` lines with `length_m` |
| `shelters_meta.json` | Inputs with checksums, settings, key figures, sites needed per walk limit, results per district and per park |
| `shelters_config.json` | Settings and their reasons |
| `shelter_receipts.json` | `read_sites` receipts per site, written by `shelter_receipts.py` |

## Limits

- Floors come from Overture `num_floors`, else `height_m` divided by 3 m, else one floor. Buildings carry no use class, so a site is the largest building on safe ground, not a known school or hall.
- Residents per cell are an estimate from the declared district totals; the walk is measured from the cell centre.
- The safe street network breaks into separate parts where zones cut it. Small safe islands therefore get their own small site, because a route that crosses a zone does not count.
- Most river-zone parks whose walk out to safe ground is longer than 3 km lie in the south of the city, south of 39.43 degrees north (59 of 63 on plan v0e). Their visitors depend on early warning. The walk out of every park is in `shelter_routes.geojson`; parks without a street link to safe ground are listed in `shelters_meta.json` with `exit_m` null.
- The liquefaction layer has no data at some sites in the south of the city. `read_sites` reports this per receipt group ("not modelled for 20% of its points"), and the site carries `liquefaction_data: false` from the 100 m grid. A zone share of 0 there means no data, not a measured absence of the hazard.
