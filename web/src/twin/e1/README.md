# E1 "Area and edge" in the three.js twin

The look of the worst cases and of the plan, chosen by Johannes on 5 December 2026: calm flat areas with a clear edge, one hue per subject, and the form says what the data holds. The rules are those of `twin/e1/README.md` and of the deck.gl twin (`twin/src/layers/e1/`). This folder holds only the look. The layers that load the data, play the worst cases and answer clicks include it.

| File | What it is |
|---|---|
| `code.ts` | colours and forms: the light set (day, golden hour), the dark set (night), the dark casing of golden hour, depth classes, roof ramp of the plan |
| `fields.ts` | masks: `zoneMask(grid)` for an API grid, `polygonMask(polygons, extent)` for polygons (city boundary, freed land) |
| `zoneMaterial.ts` | one shader material for every zone on the ground: `createZoneMaterial(kind, inputs, time)`, `setZoneTime(material, kind, time)` |
| `E1Zone.tsx` | the material on a plane over its extent, as a component |

## Forms

| Kind | Data | Look |
|---|---|---|
| `river` | depth grid (`flood_river`, one per stage) | three classes of the water depth (under 1 m, 1 to 3 m, over 3 m), white depth lines at 1 m and 3 m, an edge in the river hue. The depth is a colour, not a height. |
| `coast` | zone grid (`flood_coast`) | faint tint, hatch at 45 degrees, edge. Never a water surface: the data give a zone and no depth. |
| `fire` | zone grid (`wildfire`) | faint tint, stipple, edge. |
| `landslide` | zone grid (`landslide`) | faint tint, rows of short dashes, edge, in rust brown. A zone without depth. |
| `liquefaction` | zone grid (`liquefaction`) | faint tint, cross-hatch, edge, in pink. A zone without depth. |
| `heat` | city boundary as polygons | outline around the city with a faint tint. |
| `freed` | `plan.freed_land` as polygons | one flat area in the light plan tone with an edge in the plan green. It lies below the worst cases. |

The shape of a zone is where its smoothed mask is at or above 0.4; the edge is drawn where the mask crosses 0.4, its width taken from the screen-space derivative. Hatch and stipple are drawn in screen pixels (12 px apart), so they keep their size at every distance. Nothing pulses or glows.

A city shows the hazards its grids carry: `GRID_KINDS` in `code.ts` maps the API grid keys (`flood_river`, `flood_coast`, `wildfire`, `landslide`, `liquefaction`) to their look, so a second city gets the same look without code for it.

## Times of day

`time` is the scene's `"day" | "golden" | "night"`. Night takes the dark set (deeper river steps, light lines). Golden hour keeps the day hues and adds a dark casing (`#1d1a17` at 60 %) under the heat outline, the wildfire edge and the wildfire stipple. `setZoneTime` switches a material without rebuilding it.

## Using it in a layer

```tsx
import { E1Zone } from "../e1/E1Zone";
import { zoneMask } from "../e1/fields";
import { byteTexture, worldExtent } from "../scene/textures";

const grid = grids.flood_river;
const mask = useMemo(() => zoneMask(grid), [grid]);
const depth = useMemo(() => byteTexture(grid), [grid]);
<E1Zone kind="river" mask={mask} depth={depth} depthScale={grid.encoding.scale ?? 1} extent={worldExtent(grid)}
        fade={() => twin.get().progress.river ?? 0} time={time} />
```

- `fade` (0 to 1) is read every frame: the layer's playback. Three river stages are three zones whose `fade` cross-fades.
- The coast plays from the sea: pass `reveal` (a 0..1 texture of the order per cell, as `coast-reveal.png` in `twin/e1/`) and `front={() => progress}`.
- A layer that builds its own mesh can use `createZoneMaterial` directly and drive `material.uniforms.uFade`.
- Draw order, bottom to top: freed land, heat, wildfire, river, coast.

## Data

The look needs no files from `twin/e1/`. Masks are made in the browser from the grids the scene already gets from `GET /api/v1/projects/<project>/city/grids`, smoothed once as in `twin/e1/`, and the colours are code. What the layers still need from the API: the three river stages as grids (1 in 10, 100 and 500 years), the city boundary as a polygon for heat (`city/meta` carries only its receipt, `boundary_ref`), the order of the coast reveal (from the coast grid and the elevation, as `twin/src/layers/hazards.js` computes it), and the plan as `layers/plan.freed_land` and `layers/plan.districts`, which exist.
