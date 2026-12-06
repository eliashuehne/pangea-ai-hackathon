# Core of the twin: state, clock, camera, numbers

Johannes decided on 5 December 2026 that every layer of the deck.gl twin moves into this scene. This folder is the contract the layers are ported against. It is the contract of the deck.gl twin (`twin/src/core/` on the branch `twin`), so its scene list, its switch ids and its recorders carry over.

## State (`store.ts`)

One store per page: `twin`.

| Field | Meaning |
|---|---|
| `mode` | `"today"` or `"plan"` |
| `plan` | 0 to 1. Follows `mode`: 5 s up, 3 s down |
| `on` | one boolean per switch id |
| `progress` | 0 to 1 per switch id: how far its playback has come. Rises over the switch's `duration_s` (default 6), falls over `fade_s` (default 1.5) |
| `t` | seconds since load |
| `selection` | the card of the clicked object, or null |

Changing it: `twin.set({ mode, on, progress, plan }, { instant })`, `twin.toggle(id)`, `twin.allWorstCases(on?)`, `twin.select(card)`. `instant` jumps every playback to its end; a value set through `progress` or `plan` stays until the switch or the mode is set again.

Reading it:

- In a component, for what changes rarely: `const mode = useTwin((s) => s.mode)`.
- Per frame, for what moves: `useFrame(() => { const p = twin.get().progress.river ?? 0; ... })`. `plan`, `progress` and `t` change in place and do not re-render.

## Where a layer goes

A layer is a folder `web/src/twin/layers/<id>/` whose `index.tsx` default-exports a `LayerDef` (`layers/types.ts`):

```tsx
const layer: LayerDef = {
  id: "heat",
  order: 30,
  controls: [{ id: "heat", label: "Extreme heat", note: "city-wide, 2041 to 2060", duration_s: 3 }],
  Scene, // a component drawn inside the canvas; it gets { project, meta, grids, numbers, target, time, generated }
};
export default layer;
```

That is all: `layers/registry.ts` finds the folder, registers the switches and `Twin.tsx` draws `Scene` after the base world. No other file changes, so two sessions that port two layers never touch the same file. `layers/hazards/` is the first one: the scene's own floods and wildfire zone, moved there unchanged; the port of the worst cases replaces that folder.

Data a layer needs and the API does not serve yet (a heat grid, the river stages, the network) is added in `backend/twin_api/` and reaches the layer through `/api/v1/...`; a layer fetches its own data.

## Where the surface goes

The surface is the file `web/src/twin/surface/mount.tsx`: its default export is a component that takes `SurfaceMountProps` (`core/surface.ts`). When the file exists, `Twin.tsx` renders it over the canvas (marked `SURFACE` there) and the scene's own header, panel and footer give way. Mode, switches, playback and the selection the surface reads from the store; the props carry what only the scene knows (time of day, city model, ground, loading, numbers).

## A layer in detail

A layer's `Scene` is a component inside the canvas. It

1. declares its switches in `controls`. Use the ids of the deck.gl twin: `river`, `coast`, `fire`, `heat`, `network`, `power`, `transit`, `shade`, `shelters`, `finds`, `growth`. Group `"worst"` (the default) puts the switch into the bar and under "all"; any other group is a layer in the menu. `grid` names the grid the switch draws: the surface shows the switch only for a project that has this grid, so a city without a landslide grid gets no landslide switch.
2. reads `progress[id]` in `useFrame` and drives uniforms, scales and opacities from it. `smooth(t)` is the ease of the deck.gl twin.
3. keeps no clock of its own: no `Date.now()`, no `setTimeout`, no step per drawn frame. The store's clock is the frame's `dt`, and a recorder that sets the page clock moves the twin with it.
4. on a click calls `twin.select(card)` with `{ kicker, title, rows, note, source }`. A row is `{ label, value, unit, receipt }` (receipt = call id, `null` shows "no receipt yet") or `{ label, number }` (an id of the register).

Three things that are easy to lose in a port:

- **Numbers.** No number is typed into code. `numbers.verified(id)` (`numbers.ts`) returns an entry only if it has a value and is backed: `verified` is not false and it has a `call_id` or an external source with a URL. A counter of a switch needs the `call_id`. Without it the text is written without the number.
- **Recording.** `<body data-ready="1">` is set once everything is built and 20 frames are drawn. Recorders wait for it. A layer that loads data late must not change the picture after that signal without a switch.
- **Buildings.** The city systems need the buildings of the scene with footprint and height (roof plates, shelter buildings). They are built in `geometry.worker.ts`; a layer that needs them asks the worker, it does not load the building file a second time.

## Camera (`view.ts`)

`view.set({ longitude, latitude, zoom, pitch, bearing })` takes the camera, in the terms of deck.gl's MapView, so the views of `twin/tour/tour.json` and the camera data of the motion study work unchanged. Call it every frame from a flight. `view.release()` gives the camera back; the scene calls it when the user grabs the camera. `view.get()` is what the camera shows now.

## URL and window

`?mode=plan`, `?on=river,coast,fire`, `?view=lon,lat,zoom,pitch,bearing` set the start state (`expose.ts`), with playback at its end. `window.twin` has `state`, `set`, `toggle`, `allWorstCases`, `select`, `controls`, `view` and `shared`; a part that offers something to the others publishes it in `shared` (a flight: `shared.tour`).

## What this scene has so far

`layers/hazards/` with `river`, `coast`, `fire` and `heat` (the worst cases ported from the deck.gl twin, `scene/Hazards.tsx`) and `layers/plan/` (the plan ported from the deck.gl twin: freed land with planting, districts, green roofs and cards, played by the plan share). The cars and people and the planner are still drawn in `Twin.tsx`.
