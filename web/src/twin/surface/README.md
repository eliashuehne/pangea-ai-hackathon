# The surface "one bar" over the three.js scene (draft)

Johannes chose this surface for the twin on 5 December 2026: one bar at the bottom and one statement at the top that changes with the selection. It is plain HTML and CSS without a framework and talks to the scene only through a host object, so the same surface lies over the deck.gl twin (branch `twin-design`, `twin/src/core/surface/`) and over this scene.

This folder is a draft. `Twin.tsx` is not changed and does not render the surface yet. The folder prepares the connection and lists what the scene already offers and what it lacks.

## Files

| File | Content |
|---|---|
| `index.js`, `dom.js`, `bar.js`, `statement.js`, `receipts.js`, `detail.js`, `about.js`, `surface.css` | the surface, copied from `twin-design` at `1b5c950`. Two differences: the number helpers are in `registry.js` here, and `createSurface` returns `destroy()` so that a React component can unmount it |
| `registry.js` | the five helpers for registry entries, copied from `twin/src/core/numbers.js` |
| `index.d.ts`, `host.d.ts` | the types of the surface, of its host and of the scene state |
| `host.js` | `sceneHost(scene)`: the host for this scene, built from the state of `Twin.tsx` |
| `Surface.tsx` | the React component that mounts the surface and hands it the state |
| `demo/` | a page that runs the surface over a stand-in for the state of `Twin.tsx`, without the React app |

## What the scene has, and what the surface does with it

Read from `Twin.tsx` at `origin/main` `ec579bf`.

| In `Twin.tsx` | Setter | In the surface |
|---|---|---|
| `scenario`: `"today"` or `"proposal"` | `setScenario` | the switch Today and Plan. The surface says "Plan", the scene says "Proposal" |
| `hazards`: `flood_river`, `flood_coast`, `wildfire` | `setHazards` | three worst cases in the bar, with their numbers of today and plan from the registry |
| `view.time`: `"day"`, `"golden"`, `"night"` | `changeView` | the time switch, three icons without text |
| `view.model`: `"generated"` or `"photoreal"` | `changeView` | the ground "3D city". It shows only when a Cesium ion token is set |
| `groundMode`: `"map"` or `"photo"` | `setGroundMode` | the grounds "Model" and "Aerial" |
| `activeKind`, `photoGround` (derived) | none | the ground the bar marks is the one that shows. With a worst case on, the scene falls back from the 3D tiles to the generated city, and the bar follows |
| `data.numbers` from `getNumbers()` | none | every number of a statement, with value, unit, text and call id |
| `/api/v1/projects/{id}/receipts` (`listReceipts`) | none | the receipt of a number: tool, data version, time, arguments, summary |
| `loading`, `error` | none | notices in the lower left corner |

## What the scene lacks for the whole surface

| The surface has a place for | Missing in the scene |
|---|---|
| The flight: play and pause, the scenes, the time, the caption | a flight. The scene has named viewpoints (`setGoal`) and no sequence of scenes. Without one the bar shows no flight button |
| The playback of a worst case under its switch | a progress value from 0 to 1 per worst case. The host reports 1 or 0 |
| A clicked object with its sentence and its figures | picking. No mesh of the scene answers a click |
| Extreme heat as a fourth worst case | a heat layer |
| The other layers in the menu (network, city systems, satellite finds) | those layers |
| "About the data": legends with the assumptions and data limits of what is on screen | legends. `contracts/examples/` on `main` holds no payload for them |
| The list of keys | keys. The scene has no keyboard control of its switches |
| `traffic` (cars and people) | nothing is missing: the scene has the switch, the surface has no place for it yet. It would fit the menu as a layer |

## How `Twin.tsx` would render it

Not applied. Inside the `Twin` component, next to the present panels:

```tsx
<Surface
  project={project}
  cityName={name}
  state={{ scenario, hazards, view, groundMode, activeKind, photoGround, photorealAvailable: !!ionToken, loading, error }}
  setScenario={setScenario}
  setHazards={setHazards}
  changeView={changeView}
  setGroundMode={setGroundMode}
  numbers={data.numbers}
  receipts={() => api.listReceipts(project).then((r) => r.receipts)}
/>
```

The component mounts the surface once per project, reads the latest props through a ref, and calls `update()` after every render. The present header, panel and viewer settings of `Twin.tsx` would give way to it; that is a decision for whoever owns the scene.

## Checked

- `npm run typecheck` of the web app passes with these files.
- `demo/index.html`, served from the repo root, with the numbers of `data/numbers.json` and the calls of `data/calllog.jsonl`: every control of the bar changes the stand-in state (a worst case, today and plan, the time of day, the three grounds), the statement follows, and a click on a number shows its receipt.
- Not checked: `Surface.tsx` inside the running app, because `Twin.tsx` does not render it.

## Open

- One source for the surface. It lives twice now, here and in `twin/src/core/surface/`.
- The surface is plain DOM inside a React app. If the app wants React components instead, the pieces are small: bar, statement, receipts, detail, about.
- The colours of the worst cases are those the scene draws (`#8a7650`, `#2f5560`, `#ff5a1f`), repeated in `host.js`. They belong in one place that the scene and the host both read.
