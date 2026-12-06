# E1 "Area and edge" as data

The geometry of the layer language E1, written out as files so that any renderer can draw it: the deck.gl twin in `twin/`, a three.js scene, or a still picture. Johannes chose E1 on 5 December 2026. The look: calm flat areas with a clear edge, one hue per subject, and the form says what the data holds.

The files are made by `twin/src/layers/e1/export.js` from what `twin/src/layers/e1/hazards.js` draws, so they are the same geometry the twin shows. `manifest.json` lists every layer with its files, colours, widths and its rule.

## Coordinates

Longitude and latitude, EPSG:4326. A raster (PNG) covers the `bounds` given in the manifest with one pixel per grid cell, north up. A field PNG is 8-bit grey; its value is `pixel * value_per_unit`. Sample it with linear filtering: the fields are smoothed, and the shape of a zone is where the mask is at or above `outline_level` (0.4).

## Layers

| Layer | Form | Rasters | Lines and points |
|---|---|---|---|
| River flood, three stages (`river-rp10`, `river-rp100`, `river-rp500`) | steps | `-mask.png`, `-depth.png` (metres), `-steps.png` (the painted fill, ready to drape) | `-edge.geojson`, `-depth-1m.geojson`, `-depth-3m.geojson` |
| Coastal flood (`coast`) | hatch | `coast-mask.png`, `coast-reveal.png` (order from the sea, 0 to 1) | `coast-edge.geojson`, `coast-hatch-<spacing>m.geojson` |
| Wildfire zone (`fire`) | stipple | `fire-mask.png` | `fire-edge.geojson`, `fire-stipple-<spacing>m.geojson` |
| Heat | outline around the city | none | `data/boundary.geojson` |
| Freed land of the plan (`freed`) | area and edge | `freed-mask.png` | `freed-edge.geojson` |

The plan's buildings, the moves, the network and the city systems need no new geometry. The manifest names their source files in the repo and the rule for drawing them.

## Rules

- **River flood.** The colour is the class of the water depth: under 1 m `#c4dbf5`, 1 to 3 m `#92bbeb`, over 3 m `#5c93dc`, at 85 % opacity, with white depth lines and an edge in the river hue `#1f66c9`. The depth is a colour, not a height. The three stages cross-fade.
- **Coastal flood.** The data give a zone and no water depth. The zone is a tint in `#56b4e9` at 20 % opacity, a hatch at 45 degrees and an edge in `#268bcc`. It is never a water surface.
- **Wildfire zone.** A tint in `#d24a1e` at 17 % opacity, a stipple of dots on a staggered lattice and an edge. No flicker.
- **Heat.** An outline in `#eaa41a` around the city boundary with a faint tint. No pulsing.
- **Landslide and liquefaction** (other cities, `hazard_looks` in the manifest). Zones without depth, each with a faint tint, an edge and its own pattern: landslide in rust brown `#883300` (dark ground `#995533`) with rows of short dashes, liquefaction in pink `#dd77aa` (dark ground `#aa5599`) with a cross-hatch.
- **Golden hour.** The hues stay as by day. The heat outline, the wildfire edge and the wildfire stipple get a dark casing in `#1d1a17` at 60 % opacity: under a line 1.5 pixels wider on each side, under a dot 1 pixel larger in radius (`golden` in the manifest). Against the orange city of golden hour the warm lines of heat and wildfire are hard to see without it; blue and violet hold.
- **Freed land.** One flat area in `#bde6db` with an edge in the plan hue `#009e73`. It lies below the worst cases.
- **Hatch and stipple** come in five nested sets (`spacings_m`: 480, 240, 120, 60, 30). Use the set whose spacing is 8 to 16 pixels on screen. A shader can skip the sets and draw the pattern in screen space instead.
- **Playing the coast.** Every line of `coast-edge.geojson` and of a hatch file has a value in the array `reveal` (same order as the lines), from 0 at the sea to 1. Show the lines whose value is below the playback position. `coast-reveal.png` holds the same order per cell. The order is a drawing order, not a modelled flood.

## In a three.js scene

A scene that draws its hazards from grids with a shader (a plane over the city, a mask texture and its world extent) can take the field PNGs as textures and apply E1 in the fragment shader:

- inside the zone: `smoothstep(0.37, 0.43, mask)` instead of a threshold near zero;
- edge: where `abs(mask - 0.4)` is below a few `fwidth(mask)`, in the line colour;
- river: the class colour from the depth texture; depth lines where the depth crosses 1 m and 3 m;
- coast: hatch in screen space, for example `mod(gl_FragCoord.x + gl_FragCoord.y, 11.0) < 2.6`;
- wildfire: stipple in screen space, the distance to the nearest point of a staggered lattice below 2.3 pixels;
- no pulse and no glow.

A scene that raises the flood as a water surface keeps its surface and takes from E1 the three depth classes and the edge. A scene without its own shaders drapes `-steps.png` and draws the GeoJSON files as lines and points.

## Making the files again

```
python3 twin/study/layers/serve.py 8822
```

Then open `http://localhost:8822/twin/?look=day&e1export=1` once. The page posts the files to the server, which writes them into this folder.

## Sources

The rasters come from the toolkit exports named in `manifest.json` under `sources` (call ids `b208de52e1b9ee72`, `6b9539797ece4388`, `9c59901d217b616d`). Display assumptions: the class limits of the depth (1 m and 3 m), the smoothing of the cell masks (single isolated cells drop out of an outline) and the spacings of hatch and stipple.
