# Twin: Valencia, The Living City

A 3D twin of Valencia that runs in the browser. It shows the city today, plays the worst cases, switches between today and the plan, and opens the numbers and the receipt of whatever you click.

It needs no account, no API key, no build step and no map tiles from third parties. Everything it shows is read at run time from the files in this repo.

## Open it

```
python3 twin/serve.py
```

Then open http://localhost:8000/twin/ . Any static host works too (for example GitHub Pages serving the repo root). Opening `index.html` by double click does not work, because browsers block file access for modules.

## Keys

| Key | Action |
|---|---|
| `1` `2` `3` `4` | River flood, coastal flood, wildfire zone, extreme heat on or off |
| `0` | All worst cases on or off |
| `5` | The living network grows or disappears |
| `6` | City systems (power, transit, shade, shelters) on or off; each system also has its own switch in the panel |
| `7` | Finds of the satellite model (bonus) on or off; a click on a find shows its evidence card in the left panel |
| `8` | The grown network: the adaptive model of Tero et al. 2010 explores the safe streets and thins out to the network |
| `P` | Today or plan |
| `Space` | Flight: play or pause |
| `←` `→` | Flight: previous or next scene |
| `R` | Flight: back to the first scene |
| `H` | Hide or show the panels (for recording) |
| `C` | Copy the camera as JSON (for writing flight scenes) |
| `?` | List of keys |
| `Esc` | Close the card |

URL parameters: `?network=<folder>`, `?growth=<folder>`, `?systems=<folder>`, `?finds=<file>` and `?numbers=<file>` read the network files, the grown network, the systems files, the finds or the number registry from another place (for test data), `?ui=0` hides the panels, `?mode=plan`, `?on=river,coast`, `?view=lon,lat,zoom,pitch,bearing`, `?scene=<id>` opens one flight scene in its end state, `?autoplay=1` starts the flight, `?dpr=1` renders at lower resolution, `?look=day` opens the light day look (paper ground, daylight, colours checked for colour vision deficiency; the first look stays the default). `?e1=1` draws the layers in the look E1 on the night look as well, with its hues for a dark ground.

## The surface "one bar"

`?skin=o2` replaces the panel by the surface that Johannes chose on 5 December (design O2): one bar at the bottom with the worst cases, today and plan, the ground, the time of day and the flight, and one statement at the top that changes with the selection. Use it with a world look, for example `?skin=o2&world=w3`. Without the parameter the panel stays as it is.

- A click on a number opens its receipt. A missing registry id shows "receipt missing".
- The ground switch of the bar changes between the drawn world and the aerial photo (key `S`). A switch for the time of day appears as soon as a part of the twin offers times of day (`ctx.shared.time`).
- The button with three dots opens the other layers. "About the data" (key `I`) holds the legends of the modules and the list of keys.
- While the flight runs, the bar shows pause, the scenes and the time. `?cap=film` shows the caption without a box.
- `?ui=0`, the key `H` and the selectors below work as before. `#all` sits in the menu behind `#o2-more`; the key `0` does the same.

The surface is separate from the twin: `src/core/surface/` holds it and its interface (`src/core/surface/README.md`), `src/core/surface-twin.js` connects it to this twin. `src/core/ui.js` is unchanged.

## The surface "one bar"

`?skin=o2` replaces the panel by the surface that Johannes chose on 5 December (design O2): one bar at the bottom with the worst cases, today and plan, the ground, the time of day and the flight, and one statement at the top that changes with the selection. Use it with a world look, for example `?skin=o2&world=w3`. Without the parameter the panel stays as it is.

- A click on a number opens its receipt. A missing registry id shows "receipt missing".
- The ground switch of the bar changes between the drawn world and the aerial photo (key `S`). A switch for the time of day appears as soon as a part of the twin offers times of day (`ctx.shared.time`).
- The button with three dots opens the other layers. "About the data" (key `I`) holds the legends of the modules and the list of keys.
- While the flight runs, the bar shows pause, the scenes and the time. `?cap=film` shows the caption without a box.
- `?ui=0`, the key `H` and the selectors below work as before. `#all` sits in the menu behind `#o2-more`; the key `0` does the same.

The surface is separate from the twin: `src/core/surface/` holds it and its interface (`src/core/surface/README.md`), `src/core/surface-twin.js` connects it to this twin. `src/core/ui.js` is unchanged.

## Recording with demoreel

demoreel records frame by frame: it slows the page clock (`performance.now`, `Date.now`, the `requestAnimationFrame` timestamp, timers and CSS animations) tenfold and takes one screenshot per 1/60 s of page time. The twin runs on that clock, so the playback of the worst cases, the flight and deck.gl camera transitions record at the right speed.

- Wait for `body[data-ready="1"]`. The page sets it once every module and the tour have loaded.
- Use `?ui=0` to hide the panels, `?scene=<id>` or `?autoplay=1` for the flight.
- Stable selectors for clicks: `#mode-today`, `#mode-plan`, `#ctl-river`, `#ctl-coast`, `#ctl-fire`, `#ctl-heat`, `#ctl-power`, `#ctl-transit`, `#ctl-shade`, `#ctl-shelters`, `#ctl-finds`, `#all`, `#card-close`. The keys in the table above work as well.

## Where every layer comes from

`src/core/sources.js` lists every file the twin reads, with the toolkit call that produced it. The call id is in the file name and in `data/calllog.jsonl`. Clicking a receipt chip in the twin shows that logged call: tool, arguments, data version and time.

| What | File | Receipt (call id) |
|---|---|---|
| Buildings | `data/raw/1c93ea29099c3ea4_export-features-buildings.geojson` | `1c93ea29099c3ea4` |
| Roads | `data/raw/b0896891eb575025_export-features-roads.geojson` | `b0896891eb575025` |
| City boundary | `data/boundary.geojson`, the preview outline from the `find_place` answer (the toolkit gives no finer outline) | `6d3ee25abd3381f0` |
| People, built surface, all zones, river depth 1-in-500 (100 m) | `data/raw/6b9539797ece4388_…tif` | `6b9539797ece4388` |
| Coast zone, river depth 1-in-500, elevation (50 m) | `data/raw/b208de52e1b9ee72_…tif` | `b208de52e1b9ee72` |
| River depth 1-in-100 and 1-in-10 (100 m) | `data/raw/9c59901d217b616d_…tif` | `9c59901d217b616d` |
| Land cover, elevation, greenness (100 m) | `data/raw/28b471bd4bc88dc6_…tif` | `28b471bd4bc88dc6` |
| Building height per cell (100 m) | `data/raw/e54371a0c1e50938_…tif` | `e54371a0c1e50938` |
| Plan | `plan/districts.geojson`, `plan/freed_land.geojson`, `plan/moves.json` | per district: `receipt` |
| City systems | `systems/sites.geojson`, or the per-system files while the merged file is missing (contract in `systems/README.md`) | per site: `receipt` |
| Satellite finds (bonus) | `data/bonus/valencia/finds.geojson`, evidence cards in `data/bonus/valencia/finds/` | per find: `read_sites_call_id` |
| Network | `network/edges.geojson`, `network/crossings.geojson`, `network/cut.geojson`, `network/meta.json` (network format v1) | per crossing: `receipt` |
| Grown network | `network/growth/tubes.geojson`, `network/growth/frames.json`, `network/growth/crossings.geojson`, `network/growth/meta.json` (format living-city-growth/1) | inputs in `meta.json` |
| Numbers | `data/numbers.json` | per number: `source` |

## Rules for numbers

1. No number is typed into code, captions or scenes. A number on screen comes from `data/numbers.json` by its id, or from a data file read at run time.
2. Every number is shown with its receipt. A registry entry counts as verified only when `scripts/register.py` has checked it against the call log and set its `call_id`. Until then the twin shows "not verified yet" or "no receipt" in its place.
3. Display assumptions are constants at the top of a module and are named in the legend: storey height, default building height, vertical exaggeration of water.
4. The toolkit gives no water depth for the coastal flood and models no defences. The twin shows the coastal zone as an area and says so.
5. Scenario names from the brief ("1 in 500 years", "sea level of 2100") are labels.

## How it is built

```
twin/
  index.html
  serve.py                 local server, standard library only
  vendor/                  deck.gl 9.4.2 and geotiff.js 3.0.5 (MIT), copied from npm
  src/core/                boot, state, panels, keys, loading   (owner: core)
  src/layers/city.js       package 2: the city today
  src/layers/hazards.js    package 3: the worst cases
  src/layers/plan.js       package 5: the plan
  src/layers/network.js    package 6: the living network
  src/layers/growth.js     package 6b: the grown network (Tero et al. 2010)
  src/layers/systems.js    package 7: city systems and bonus-model finds
  src/tour.js, tour/       package 4: the flight
```

The core loads each module on its own. If one fails, the twin still opens and names the failure in the panel.

### State

The core owns one state object. Modules read it; only `ctx.set` changes it.

| Field | Meaning |
|---|---|
| `mode` | `'today'` or `'plan'` |
| `plan` | 0 to 1, follows `mode` over `ctx.config.plan_s` seconds: the transition from today to the plan |
| `on[id]` | whether a worst case is switched on |
| `progress[id]` | 0 to 1, follows `on[id]` over the control's `duration_s`: the playback of that worst case |
| `t` | seconds since load, for shimmer and flicker |

### A layer module

```js
import { PALETTE, rgb, mix, MATERIAL } from '../core/style.js';
import { SOURCES } from '../core/sources.js';

export default {
  id: 'hazards',                       // file name and prefix of every layer id
  controls: [                          // optional: switches in the panel
    { id: 'river', key: '1', label: 'River flood', note: '1 in 500 years',
      color: PALETTE.river, duration_s: 10,
      counter: { today: 'number id', plan: 'number id' } }   // optional, ids in data/numbers.json
  ],
  async load(ctx) {},                  // fetch and prepare data once
  layers(state, ctx) { return []; },   // deck.gl layers for the current state
  animated(state) { return false; },   // optional: true while the module needs frames (flicker, shimmer)
  onClick(info, ctx) { return null; }, // optional: a card for the clicked object
  legend(state, ctx) { return ''; }    // optional: HTML for the panel
};
```

What `ctx` offers:

| | |
|---|---|
| `ctx.deck` | the deck.gl namespace: `ctx.deck.SolidPolygonLayer`, `PathLayer`, `GeoJsonLayer`, `ColumnLayer`, `ArcLayer`, `TripsLayer`, `ScatterplotLayer`, `TextLayer`, … |
| `ctx.json(path)`, `ctx.text(path)`, `ctx.optionalJson(path, fallback)` | cached loading; paths are relative to the repo root |
| `ctx.grid(path)` | a GeoTIFF as a grid: `band(name)`, `index(lon, lat)`, `center(i)`, `rect(i)`, `cells(name)`, `width`, `height`, `names`, `metres` (see `src/core/io.js`) |
| `ctx.calllog.get(call_id)` | the logged toolkit call |
| `ctx.numbers.get(id)` | `{id, value, unit, text, source, data_version, verified, call_id}` from `data/numbers.json`, or null. Ids follow `<city>.<area>.<subject>.<measure>`, for example `valencia.today.flood_river.residents_in_zone`. |
| `ctx.numbers.verified(id)`, `ctx.numbers.receipt(id)` | the entry only if it is verified and has a value; its call id. Use `verified` before a number goes into a caption or a legend. |
| `ctx.set(patch, {instant})`, `ctx.toggle(id)`, `ctx.allWorstCases(on)` | change the state |
| `ctx.view.get()`, `ctx.view.set(view)`, `ctx.view.flyTo(view, {duration_s, linear})` | camera |
| `ctx.keys.on(key, fn, description)` | register a key |
| `ctx.onFrame(fn)`, `ctx.onInteraction(fn)` | per-frame hook, user-moved-the-camera hook |
| `ctx.ui.slot(name)`, `ctx.ui.caption(html)`, `ctx.ui.toast(text)` | a place in the panel, the caption bar |
| `ctx.ready(id)`, `ctx.allReady()` | wait for another module, or for all |
| `ctx.shared` | scratch space to publish data for other modules |

In the browser console the same object is `twin`, for example `twin.set({on: {river: true}})`.

### A card

`onClick` returns what the panel on the right shows:

```js
{
  kicker: 'Plan · housing district',
  title: 'D-09-10',
  rows: [
    { label: 'Residents in the plan', value: 21692, unit: 'residents', receipt: 'call id', status: 'not verified yet' },
    { label: 'Residents in the river zone today', number: 'id in data/numbers.json' }
  ],
  note: 'one sentence',
  source: 'plan/districts.geojson'
}
```

`receipt`: a call id shows a chip that opens the logged call. `null` shows "no receipt yet". Leave it out for plain facts such as a land use. `number`: value, unit and receipt come from the registry; a missing id shows "receipt missing".

### A flight scene

`tour/tour.json` holds the scenes. The last scene has every worst case on.

```json
{ "id": "river", "title": "River flood", "caption": "…", "duration_s": 14, "move_s": 5,
  "view": { "longitude": -0.392, "latitude": 39.476, "zoom": 13.4, "pitch": 60, "bearing": 24 },
  "set": { "mode": "today", "on": { "river": true } } }
```

### Rules for module authors

- Touch only your own files. Layer ids start with your module id and a dash (`hazards-river`), so the core can route clicks.
- Take colours from `src/core/style.js`. If a colour is missing, ask the core owner to add it.
- `layers()` runs on every frame while something animates. Prepare data once in `load()`, keep the `data` arrays identical between frames, and animate with layer props such as `opacity`, `elevationScale` or `visible`. If an accessor must depend on the state, give it an `updateTriggers` value that changes in a few steps, never every frame. 44,000 buildings must not be rebuilt per frame.
- Set `pickable` only on layers whose click returns a card.
- No DOM access outside a slot from `ctx.ui.slot(name)`.
- Text on screen is English. Every sentence states what is the case: who, what, how much, from which source. No slogans, no punchlines, no personification, no sentence fragments for effect. Short labels on switches and cards are fine.
- Animate from the `dt` that `ctx.onFrame` passes, from `state.t` or with deck.gl transitions. These follow the page clock that demoreel slows for recording. Do not time animations with a clock of your own.

## World looks (design study)

`?world=w1` (map by day), `?world=w2` (aerial photo) or `?world=w3` (model city) replaces the night look with a daylight world: palette, land-cover colours, sunlight with shadows between buildings, sky and haze. Without the parameter nothing changes. `S` or `?sat=1` switches every world to the aerial photo; `?tiles=0` uses only the photos saved in `twin/assets/ortho/` (no network). The worlds run without the shadow pass of deck.gl, because line layers are not drawn under it; `?shadow=1` switches it on for comparisons.

- `src/core/world.js` holds the three worlds as data. `src/core/style.js` applies the palette before the layer modules load.
- `src/layers/ground.js` draws the ground: the 20 m land cover painted in the colours of the world, or the aerial photo.
- Aerial photo: PNOA, IGN Spain, licence CC BY 4.0 scne.es. Saved images come from the WMS `https://www.ign.es/wms-inspire/pnoa-ma` (requests in `assets/ortho/ortho.json`); with a network the WMTS `https://www.ign.es/wmts/pnoa-ma` sharpens them. The twin shows "PNOA CC BY 4.0 scne.es" while a photo is visible.
- A second version of the model city runs in three.js with React Three Fiber: `design-study/world/`.

## Known gaps

- `data/numbers.json` does not exist yet. Counters in the panel stay empty and say so.
- The districts in `plan/districts.geojson` have no `read_sites` receipt yet; the twin marks their numbers "not verified yet".
- Heat is city-wide in the data (cells of about 28 km), so the twin tints the whole city.
- The files in `network/` come from the network model and are not in this branch yet. Until they are, the network switch draws nothing.
