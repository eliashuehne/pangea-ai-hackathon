# Design study: the world of the Valencia twin in React Three Fiber

Design study, not for merge. It shows one look ("model city", id `w3`) as a running three.js scene, so the team can compare it with the looks built into the deck.gl twin (`twin/?world=w1`, `w2`, `w3`).

## Run

```
cd design-study/world
npm install
mkdir -p public/city public/ortho
B=origin/claude/project-thread-u23cj6   # city parts from draft PR #46
for p in meta buildings roads trees grids; do git show "${B}:data/city/valencia/$p.json" > public/city/$p.json; done
cp ../../twin/assets/ortho/* public/ortho/
npm run dev    # http://127.0.0.1:8821/
```

`public/city/` and `public/ortho/` are not committed here: the city parts belong to PR #46, and the aerial photos are committed once under `twin/assets/ortho/`.

## URL parameters, keys and console

`?scene=today|riverbed|coast|oldtown`, `?view=lon,lat,zoom,pitch,bearing`, `?flood=river|coast|none`, `?sat=1` (aerial photo as ground), `?ui=0`, `?msaa=4`. Keys: `S` aerial photo, `F` flood (none, river, coast). The page sets `body[data-ready="1"]` when data, textures and geometry are ready and three frames are drawn.

In the console, in the terms of the deck.gl twin:

- `twin.view.get()` returns `{longitude, latitude, zoom, pitch, bearing}`; `twin.view.set(view)` jumps; `twin.view.flyTo(view, {duration_s})` moves on the requestAnimationFrame clock.
- `twin.set({sat: true, flood: 'river'})` switches the ground and the flood.
- `window.__orbit(degPerSecond)` turns the camera for a frame-rate test.

Mouse: drag pans, right drag (or ctrl drag) turns and tilts, the wheel zooms toward the cursor.

## Aerial photo tiles

On the aerial ground the saved photos (`public/ortho/`) are the ground that works without a network. In close views `src/tiles.js` adds tiles of the same service (IGN Spain, WMTS, PNOA, CC BY 4.0 scne.es, no account and no key) in a square around the point the camera looks at; the settings are in `SOURCES.photoTiles` in `src/looks.js`. A tile that fails to load is skipped. `?tiles=0` switches the tiles off. `body[data-tiles]` is `loading` while tiles of the current view are on their way and `ready` otherwise, so a recorder can wait for them.

## Sea and surroundings

The wide satellite images show the sea only near the coast; farther out they hold no data (white, flat grey). `src/world.js` therefore marks as open sea every pixel that is water or "no data" and connected to the east edge of the image. On the painted ground the open sea takes the water colour of the look and the land is faded; on the aerial ground the open sea takes one dark sea colour. This is a display rule on the photo's colours, not a data layer.

## Files

- `src/looks.js`: every look parameter as data (ground colours, building colours, light, sky, fog, post-processing).
- `src/world.js`: data loading, merged building geometry, roads, trees, ground, flood, light with shadows.
- `src/tiles.js`: aerial photo tiles for close views (a building block without React).
- `src/main.jsx`: page, camera, URL parameters.

## Sources

- City parts: PangeAI toolkit exports, prepared by the backend of PR #46 (`data/city/valencia/*.json`, receipts in each file).
- Aerial photos: PNOA, IGN Spain, WMS `https://www.ign.es/wms-inspire/pnoa-ma`, layer `OI.OrthoimageCoverage`. Licence CC BY 4.0 scne.es. The page shows "PNOA CC BY 4.0 scne.es" while a photo is visible.
