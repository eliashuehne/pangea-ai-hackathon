# Utopia features

Four features of the plan go beyond the minimum that the brief asks for. Each one is placed by toolkit data and carries the same receipts as the mandatory part: a `read_sites` check of its location and zone shares, and the values that place it. Their numbers are in the register under `valencia.features.` (fragment `data/numbers.d/features.json`).

The features do not change the counted exposure. The toolkit's zones come from the hazard layers alone (`list_layers`: coastal defences are not modelled), so a bridge, a gate or a park moves nobody out of a zone. Each feature is an addition that the data places: the bridges lie above the worst-case water level, the control centre lies outside every zone, and the parks hold no homes.

Rebuild everything with one command from the repo root (Python standard library only):

```
python3 -I backend/twin_api/features/build.py
```

It reads `features/config.json` (inputs, rules and cited values) and writes `features/flood_park.geojson`, `features/bridges.geojson`, `features/metro.geojson`, `features/early_warning.geojson`, the merged `features/utopia.geojson` (served by the API as layer `features.utopia`), `features/meta.json` and the register fragment. `python3 -I backend/twin_api/features/build.py sites` lists the `read_sites` checks that are still missing in `features/receipt_sites.json`. A feature without a matching check in `data/calllog.jsonl` stays `verified: false`.

## Flood park

The land that the housing plan frees in the river zone (hazard key `flood_river`, use "river retention park" in `plan/freed_land_uses.json`) becomes a park in three stages, set by the toolkit's river flood depth for 1 in 10, 1 in 100 and 1 in 500 years. The park keeps one cell of distance from the city boundary.

| Stage | Wet from | Area | Water at 1 in 500 |
|---|---|---|---|
| 1 | the 1-in-10-year flood | `valencia.features.flood_park_stage1.area_km2` | `valencia.features.flood_park_stage1.water_rp500_m3` |
| 2 | the 1-in-100-year flood | `valencia.features.flood_park_stage2.area_km2` | `valencia.features.flood_park_stage2.water_rp500_m3` |
| 3 | the 1-in-500-year flood only | `valencia.features.flood_park_stage3.area_km2` | `valencia.features.flood_park_stage3.water_rp500_m3` |

| of which: old Turia bed | the 1-in-500-year flood, 4.49 m deep on average | `valencia.features.flood_park_old_bed.area_km2` | `valencia.features.flood_park_old_bed.water_rp500_m3` |

The park covers 12.95 km2 and holds 18,807,000 m3 of water in the 1-in-500-year flood (`valencia.features.flood_park.area_km2`, `valencia.features.flood_park.water_rp500_m3`). Both come from one `read_sites` check of the three stage polygons: area times mean depth per stage, summed. The polygons are saved as shapes ref `9b37dae76d588e01`.

The old Turia bed is the deepest part of the park. The network model built and checked its polygon (shapes ref `214d71ea28287dd5`, `read_sites` `377e448ca05db55d`): 1.08 km2, mean depth 4.49 m, 4,856,000 m3 in the 1-in-500-year flood. 99.6 % of its 50 m cells lie in stages 1 to 3 (`valencia.features.flood_park_old_bed.inside_park_share`), so its area and water are part of the totals above and are not added to them.

## Bridges above the flood level

Every river crossing of the network model (`network/crossings.geojson`; until that file is merged, the snapshot `features/inputs/network_crossings.geojson`) becomes a bridge whose soffit lies 0.6 m above the higher of two levels at the crossing's deepest point: the 1-in-500-year river level (ground plus flood depth from `read_sites`) and, where the crossing is in the coastal zone, the storm tide plus sea-level rise from `read_sites`.

- 12 bridges (`valencia.features.bridges.count`), 6 of them across the old Turia bed (`valencia.features.bridges.old_riverbed_count`). Example: crossing X4, Pont del Regne de Valencia, water level 10.42 m, soffit 11.02 m (`valencia.features.bridge_x4.soffit_level_m`).
- `read_sites` lists 1-in-500-year depths over 10 m as suspect and leaves them out of its statistics; the JRC readme warns of very high depths from DEM sinks. At X2 (Pont de les Arts) and X3 (Pont de l'Exposicio) the deepest value on the crossing is such a value, 10.06 m and 10.44 m (`read_sites` `55801570df085ec6`). The bridges are designed for it: their soffits lie at 27.66 m and 20.04 m, ground at the anchor plus the suspect depth plus the freeboard (`valencia.features.bridge_x2.soffit_level_m`, `valencia.features.bridge_x3.soffit_level_m`).
- Freeboard 0.6 m after Devon County Council's bridges guidance: "Road or rail bridge soffit levels and flood spans must normally be 600mm or more above the design flood level" (https://www.devon.gov.uk/floodriskmanagement/land-drainage-consent/bridges-guidance/). Devon designs for a 1 % annual event; the features use the rarer 1-in-500-year flood.
- Spanish law sets no freeboard. Article 126 ter of the Reglamento del Dominio Publico Hidraulico limits the rise of the water level caused by a bridge to under 10 centimetres where people or goods are at risk (https://www.boe.es/buscar/act.php?id=BOE-A-1986-10638). The bridges therefore span the whole zone without piers in the flow.

## Metro control centre and tunnel gates

On 29 October 2024 the flood destroyed the control room of Metrovalencia at Valencia Sud (Valencia Plaza, https://valenciaplaza.com/fgv-trabaja-replicar-puesto-mando-mientras-reconstruye-arrasado-dana). The plan adds a second control centre on safe ground and flood gates at rail tunnel portals.

- Site MC-01: of all safe built cells within 150 m of a metro or tram line and 1.5 km of a substation that is itself outside the zones, the cell farthest from the river and coastal zones. It lies 1,678 m from the nearest such zone cell, 144 m from the railway and 370 m from the substation ST Parque Central (`valencia.features.metro_control.*`, `read_sites` `155a288d6e32dd58`).
- 10 flood gates at rail tunnel portals within 300 m of the river zone (`valencia.features.tunnel_gates.count`); `read_sites` places 3 of them inside the river zone (`valencia.features.tunnel_gates.in_river_zone_count`).
- Valencia Sud itself lies outside every counted zone of the toolkit: the 1-in-500-year river depth there is 0 (`valencia.features.metro_valencia_sud.depth_rp500_m`). The toolkit models river floods only for catchments of 500 km2 and more (`list_layers` `e4ed8844b6adfe00`), so the flood that reached Valencia Sud does not appear in its zones.

## Early warning

- 2 river gauges where mapped rivers of the waterways export enter the city: the Turia and the Barranc de Carraixet (`valencia.features.early_warning.gauges_count`). The Carraixet gauge lies outside the toolkit's river zone, for the same reason as Valencia Sud.
- 16 sirens: one at the deepest point of every bridge and one in each larger part of the flood park, on cells wholly in the river zone (`valencia.features.early_warning.sirens_count`).
- The gauges send the warning to the sirens, the tunnel gates and both metro control centres. No warning time is stated, because no source for one was found.

## Limits of the data

- The river model (JRC GloFAS, 90 m) routes the 1-in-500-year flood through the old Turia bed, although the river was moved south of the city after the flood of 1957. The stages and depths hold for the model that the judges re-run.
- Heights come from GLO-30, a surface model that includes buildings and trees. At a bridge the ground height can include the present structure.

## Feature contract

The files follow `systems/README.md`: GeoJSON in WGS84; every feature has `id`, `feature` (`flood_park`, `bridges`, `metro_control`, `early_warning`), `system` (`feature`), `kind`, `title`, `text`, `why_here`, measures with the unit in the name, `numbers` (register ids), `call_ids` (inputs), `receipt` and `receipt_site` (the `read_sites` check) and `verified`.
