# Cool refuges

System `shelters`, kind `cool_refuge`. The shelters of `twin_api.systems.shelters` stand outside every counted zone. In summer the same buildings can open as cool refuges for the residents of the heat spots that `twin_api.systems.shade` marks. One command rebuilds every file below:

```
uv run python -m twin_api.systems.cool_refuges (from backend/)
```

## Model

Barcelona runs a network of climate refuges (refugis climàtics). In summer 2026 it has more than 500 spaces, and more than 75 % of them are indoor public buildings such as libraries, civic centres, sports halls and museums. 99.2 % of Barcelona's residents have one less than 10 minutes on foot from home (Ajuntament de Barcelona, Info Barcelona, "Más de quinientos refugios climáticos para combatir el calor este verano", 16 June 2026, https://www.barcelona.cat/infobarcelona/es/tema/infancia/mas-de-quinientos-refugios-climaticos-para-combatir-el-calor-este-verano_1646071.html). Valencia's plan uses a stricter reach of 300 m on foot.

## Method

1. **Heat cells.** The 100 m cells whose centre lies in a `heat_spot` polygon of `systems/shade.geojson`. Each heat spot's `residents_after` is spread over its cells in proportion to the residents per cell of `twin_api.systems.shelters.spread_residents`, in whole people. These heat island cells are not the shade system's own count: its density rule (dense living, dense building, almost no tree canopy) gives 1,229 hot cells with 314,398 residents (`valencia.shade.total.heat_cells`, `valencia.shade.total.residents_in_heat_cells`), while the cells inside the 50 heat island polygons number 1,182 with 302,768 residents (`valencia.cool_refuges.heat_island_cells.count`, `valencia.cool_refuges.heat_island_cells.residents`).
2. **Walk.** Every street of the roads export except motorways and trunk roads. Heat does not close streets, so the counted zones do not cut this walk. A cell centre or a building joins the street network at its nearest node within 150 m in a straight line.
3. **Cool refuges from the shelters.** Every `existing_building` of `systems/shelters.geojson` whose walk to the nearest heat cell centre is at most 300 m. New shelters that are not built yet are left out.
4. **Reach.** For every heat cell, the walk to its nearest cool refuge. A cell counts as served when that walk is at most 300 m.
5. **Proposals.** For the heat cells beyond 300 m: existing buildings with at least 1,000 m2 of footprint whose footprint with 25 m to spare lies outside every counted zone in the 100 m and 50 m grids (the tier 1 rule of the shelters), and that are not shelters already. Greedy cover picks the building that brings the most unserved heat-cell residents within 300 m, until no building adds 100 residents.

All settings and the reason for each are in `systems/cool_refuges_meta.json` under `settings`. The figures are in the same file under `summary` and in the register under `valencia.cool_refuges.*`.

## Results on plan v0e

- The 50 heat spots hold 1,182 heat cells with 302,768 residents.
- 127 of the 330 existing shelter buildings lie within 300 m on foot of a heat cell. They serve 138,105 heat-cell residents within 300 m, 45.6 %. Within 500 m the shelters serve 285,797 heat-cell residents.
- The largest gaps before the proposals are in the heat spots of the city centre and its west: 06-10 (Carrer de Sant Vicent Màrtir, 20,852 residents, 9,919 within 300 m of a shelter), 06-11 (Carrer de Ciril Amorós, 16,117 and 6,836), 06-08 (Carrer de Pere Patrici Mey, 14,763 and 5,702) and 05-10 (Avinguda de l'Oest, 13,434 and 5,654).
- 171 further buildings, together 494,262 m2 of footprint, bring the share to 93.8 % (283,976 residents). 18,792 heat-cell residents stay beyond 300 m. The largest remaining gaps are heat spots 13-15 (2,581 residents beyond 300 m), 11-10 (Carrer del Progrés, 1,944), 12-14 (1,924), 11-14 (1,805) and 11-13 (1,701); four of them lie in the south-east, where plan v0e houses newcomers. There no existing building of at least 1,000 m2 on safe ground brings 100 or more of their residents within 300 m, so a cool refuge there has to be part of the new housing.
- The footprint threshold decides most of the result (`sensitivity_proposals` in the meta file). With buildings of at least 500 m2, 155 proposals reach 96.1 % of the heat-cell residents within 300 m; with at least 2,000 m2, 144 proposals reach 81.1 %. Lowering the minimum gain from 100 to 50 residents adds one proposal; raising it to 200 removes 16 and lowers the share to 92.9 %.

## Files

| File | Content |
|---|---|
| `cool_refuges.geojson` | One point per cool refuge. `role` is `shelter` (with `shelter_id`, the receipt and `verified` of that shelter) or `proposed` (footprint, floors, floor area; no receipt yet). `heat_residents_nearest` counts the heat-cell residents for whom it is the nearest cool refuge within 300 m |
| `cool_refuges_meta.json` | Plan read, inputs, settings, source of the model, summary, residents per heat spot and the ten largest gaps |

## Limits

- Buildings carry no use class in the Overture export, so a proposed cool refuge is a large building on safe ground, not a known library, school or hall, and whether it can be cooled is not known.
- The shelter receipts prove that a site lies outside every counted zone. The walk to the heat cells is computed, not read from the toolkit.
- Heat cells come from the shade system's stand-in for heat (dense living, dense building, almost no tree canopy), not from measured heat.
- The walk starts at the cell centre.
