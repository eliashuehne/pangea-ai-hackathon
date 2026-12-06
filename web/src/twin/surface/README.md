# The surface "one bar"

One bar at the bottom and one statement at the top that changes with the selection. Johannes chose this surface (design O2) on 5 December 2026. `Twin.tsx` renders `mount.tsx` over the canvas; the scene's own header, panel and footer give way (`../core/surface.ts`).

The surface is plain HTML and CSS without a framework (`index.js`). It knows nothing about the scene: it reads and changes the twin only through a host object. `host.ts` builds that host from the store of the twin (`../core/store.ts`) and from the props of the scene.

## What it shows

| Part | Content | From |
|---|---|---|
| The bar | one switch per worst case with its playback, Today and Plan, the ground, the time of day, the flight, a menu | `twin.controls()`, `twin.get()`, the props of the scene, `shared.tour` |
| The menu | the switches of every other group, "All worst cases", "About the data", the links "Data overview" and "All projects" | `twin.controls()` |
| The statement | one sentence for the city, for one worst case, for several, for the plan, with the numbers of today and plan as two bars | the number register (`GET /numbers`) |
| A number | verified: a button with a check that opens its receipt (the tool, the data version, the call id, and where the API has them the time, the arguments and the answer of the call). Not verified: plain text without a mark | the register entry, `GET /receipts` |
| A clicked object | its sentence and its figures, each with its receipt | `twin.select(card)` |
| About the data | the legends of what is on screen in three sections (this scene, worst cases and hazards, the plan), how to check a number, the keys as key caps. A fact ends in a button "Verified" that opens the logged calls behind it | `legends.ts`, `keys.ts` |
| Notices | what is still loading, and a failure | the props `loading` and `error` |
| A credit line | the attribution of the aerial photo while it shows | `GET /city/ortho` |

## What a layer hands to the surface

A layer needs no file of this folder to appear in the bar: a switch it declares in its `controls` shows by itself, in the bar for the group `"worst"` and in the menu for any other group. `counter: { today, plan }` names the register ids of its residents; the statement of the switch reads them.

| A layer wants | It does |
|---|---|
| a card for a clicked object | `twin.select({ kicker, title, rows, note, source })`. A row is `{ label, value, unit, receipt }` or `{ label, number }`. `lead` and `compare` are optional; `leads.js` adds them for the object kinds of the deck.gl twin |
| a legend | `import { legend, legends, receipt } from "../../surface/legends"` and `legends.set("<layer id>", () => legend(title, [facts]), [ids of the switches it speaks for], "scene" \| "hazards" \| "plan")`. A fact ends in `receipt([call ids])`, never in typed call ids. Return `""` while the layer shows nothing. A switch without a legend gets one from its label, its note and the register texts of its counters |
| a key | a `key` on its control. A worst case without one gets the next free digit. For anything else: `import { keys } from "../../surface/keys"` and `keys.on("space", fn, "what it does")` |
| a caption, a message | `import { ui } from "../../surface/ui"`: `ui.caption(html)` shows the caption as `#caption` above the bar and the statement steps back; `ui.caption("")` removes it. `ui.toast(text)` shows a short message |
| the player of the flight | publish `shared.tour = { scenes: [{ title, duration_s }], total_s, toggle(), go(index), state() }` with `state()` returning `{ phase, index, scene_t, total_t }`, as the deck.gl twin does. The bar then shows the button "Flight" and, while `phase` is `"run"`, the scenes and the clock. Dispatch the window event `twin:tour` when the phase changes |

`keys`, `legends` and `ui` are also on `window.twin.shared`.

## Keys

`1` to `9` switch the worst cases in the order of the bar. `0` all worst cases, `P` today and plan, `S` the next ground, `I` or `?` the sheet "About the data", `H` hides and shows the surface, `Esc` closes what is open, `C` copies the camera as JSON.

## For recording

The selectors of the deck.gl twin hold: `#mode-today`, `#mode-plan`, `#ctl-<id>` (a switch of the menu after a click on `#o2-more`), `#all`, `#card-close`, `#o2-flight`, `#caption`. `?ui=0` hides everything but the caption. `?cap=film` shows the caption without a box.

## Files

| File | Content |
|---|---|
| `mount.tsx` | the React component: mounts the surface, follows the store, binds the keys |
| `host.ts` | the host for this scene |
| `keys.ts`, `legends.ts`, `ui.ts` | what the layers can reach: keys, legends, caption and messages |
| `leads.js` | the sentence for each kind of object, from the rows of its card |
| `index.js`, `dom.js` | mounting, the update cycle, helpers and icons |
| `bar.js` | the bar, the menu, the ground and time switches, the player of the flight, notices, credits. It measures the bar and keeps it clear of the controls the scene keeps at the right (`--o2-side-bottom`, `--o2-side-top`, set in `mount.tsx`) |
| `receipts.js`, `statement.js` | numbers with their receipts; the statement with the comparison of today and plan |
| `detail.js`, `about.js` | a clicked object; the sheet "About the data" |
| `registry.js` | helpers for register entries; the rule for a backed number comes from `../core/numbers.ts` |
| `index.d.ts`, `leads.d.ts` | the types of the surface and of its host |
| `surface.css` | the styles. Every rule is scoped to the class `o2`, every class and variable starts with `o2` |

## Rules the surface keeps

- No number is typed in the surface. A number comes from the register by its id or from a row of a card. A verified number carries a check and opens its receipt on click.
- A number without a verified receipt shows as plain text without a label (Elias decided on 6 December 2026). A register id that is missing or has no value shows "–".
- The colours of the worst cases come from the switches (`color` of the control). The surface defines none.
- A switch whose control names a `grid` shows only for a project that has this grid. The aerial ground shows only where the project has aerial photos, the button "Flight" only when a part publishes `shared.tour`.
- Until the numbers and the grids are loaded, the surface shows only its notices.
- The bar marks the ground that shows. With a worst case on, the scene can fall back from the 3D tiles to the generated city, and the bar follows.

## Open

- With the fixture data source the API serves no logged calls (`GET /receipts` answers 409). A receipt then shows the tool, the data version and the call id from the register entry, without the time, the arguments and the answer of the call. An endpoint that serves the calls of `data/calllog.jsonl` by call id would close this for both data sources.
- The named viewpoints of the old panel ("Fly to") and its switch "Cars and people" have no place in the bar. The flight brings its scenes into the player; cars and people become a switch of the menu once they are a layer with a control.
- No layer of this scene answers a click yet, so no object opens. The surface is ready for `twin.select(card)`.
