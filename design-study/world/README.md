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

## URL parameters

`?scene=today|riverbed|coast|oldtown`, `?view=lon,lat,zoom,pitch,bearing`, `?flood=river|coast|none`, `?sat=1` (aerial photo as ground), `?ui=0`, `?msaa=4`. The page sets `body[data-ready="1"]` when data, textures and geometry are ready and three frames are drawn. `window.__orbit(degPerSecond)` turns the camera for a frame-rate test.

## Files

- `src/looks.js`: every look parameter as data (ground colours, building colours, light, sky, fog, post-processing).
- `src/world.js`: data loading, merged building geometry, roads, trees, ground, flood, light with shadows, post-processing.
- `src/main.jsx`: page, camera, URL parameters.

## Sources

- City parts: PangeAI toolkit exports, prepared by the backend of PR #46 (`data/city/valencia/*.json`, receipts in each file).
- Aerial photos: PNOA, IGN Spain, WMS `https://www.ign.es/wms-inspire/pnoa-ma`, layer `OI.OrthoimageCoverage`. Licence CC BY 4.0 scne.es. The page shows "PNOA CC BY 4.0 scne.es" while a photo is visible.
