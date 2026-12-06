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

## Results on plan v0f

The 46 heat spots cover 1,139 heat cells with 294,441 residents under the cooling-refuge allocation. Of 328 existing shelter buildings, 135 are within 300 m on foot of a heat-cell centre. They would serve 140,451 residents, or 47.7 %.

A further 171 proposed buildings would bring 285,774 residents within that walking distance, or 97.1 %. Another 8,667 residents would remain farther away. The largest gap before adding the proposals is heat spot SH-H-06-10, where 12,649 residents live beyond 300 m from a shelter. The location checks on the shelter buildings and the proposals are recorded per feature. The proposals have grid evidence and require confirmation that the buildings can serve as public cool refuges.

The [model output](cool_refuges_meta.json) includes coverage by walking distance, the effect of changing the minimum building footprint and the remaining gaps by heat spot.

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
