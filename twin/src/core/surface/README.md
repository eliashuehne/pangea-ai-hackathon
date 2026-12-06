# The surface "one bar"

One bar at the bottom and one statement at the top (design O2, chosen by Johannes on 5 December 2026). The surface is plain HTML and CSS without a framework. It knows nothing about the map behind it: it reads and changes the twin only through a host object. So the same surface lies over the deck.gl twin and over a three.js scene.

```js
import { createSurface } from './surface/index.js';

const surface = createSurface(rootElement, host);   // rootElement covers the map
host.onChange(surface.update);                       // or call surface.update() yourself after every change
```

Load `surface.css` next to it. Every rule is scoped to the class `o2`, which `createSurface` puts on the root element, and every class and CSS variable starts with `o2`.

In the deck.gl twin, `../surface-twin.js` builds the host from what `main.js` hands to `createUI`, and `?skin=o2` switches the surface on.

## The host

What the surface asks of the twin. Only `state`, `controls`, `setMode`, `toggle`, `setAll` and `numbers` are required.

| Member | Meaning |
|---|---|
| `state()` | `{ mode, on, progress, ground, time, flight }`, see below |
| `controls()` | the switches: `[{ id, label, note, color, key, group, counter }]`. `group` is `'worst'` (default, shown in the bar) or anything else (shown in the menu). `counter` is `{ today, plan }` with ids of the number registry |
| `grounds()` | the grounds to choose from: `[{ id, label, icon, title, key }]`, for example a drawn model and the aerial photo. Fewer than two entries hide the switch. Icons: `model`, `map`, `aerial`, `city3d` |
| `times()` | the times of day: `[{ id, label, icon }]` with the icons `day`, `golden`, `night`. Fewer than two entries hide the switch |
| `setMode(mode)`, `toggle(id)`, `setAll(on?)` | today or plan, one switch, all worst cases |
| `setGround(id)`, `setTime(id)` | change the ground, the time of day |
| `toggleFlight()`, `goToScene(index)` | play or pause the flight, jump to a scene |
| `select(card)` | `select(null)` closes the open object |
| `onChange(fn)` | optional: the host calls `fn` after every change of its state |
| `numbers.get(id)` | an entry of `data/numbers.json`: `{ value, unit, text, verified, call_id, source }`, or null |
| `receipt(callId)` | a promise of the logged toolkit call from `data/calllog.jsonl`: `{ tool, data_version, ts_utc, args, response }` |
| `legends()` | HTML paragraphs with the assumptions and data limits of what is on screen |
| `keys()` | `[{ key, description }]` for the list of keys |
| `notices()` | `[{ text, tone }]`, tone `loading`, `bad`, `warn` or empty: loading and failures |
| `cityName`, `figures` | the name of the city, and other registry ids for the statements than those in `statement.js` |

`state()` returns:

| Field | Meaning |
|---|---|
| `mode` | `'today'` or `'plan'` |
| `on[id]` | whether a switch is on |
| `progress[id]` | 0 to 1: how far a worst case has played |
| `ground` | the id of the ground that shows, or null |
| `time` | the id of the time of day, or null |
| `flight` | null, or `{ running, index, scene_t, total_t, total_s, scenes: [{ title, duration_s }] }` |

## What the twin pushes into the surface

`createSurface` returns:

| Call | Meaning |
|---|---|
| `update()` | the state of the host changed |
| `frame()` | once per drawn frame: the playback under the worst cases and the clock of the flight |
| `object(card)` | a clicked object: `{ kicker, title, rows, note, source, lead?, compare? }`, the card contract of `twin/README.md`. `object(null)` closes it. `lead` is the sentence of the object: a string, or a list of strings and pointers at rows `{ row: label, unit }`; a pointer becomes the value of that row with its receipt. `compare` is `{ rows: [{ label, row, plan }], delta: { row, sign, words } }` and draws two bars and a chip. Without `lead` the object shows its title and its first five rows. In the deck.gl twin `../surface-leads.js` adds both to the cards of the modules |
| `caption(html)` | the caption of the flight |
| `toast(text)` | a short message |
| `slot(name, { hidden })` | an element where a part of the twin puts its own buttons or pictures. They appear under the statement |
| `setHidden(hidden?)` | hide everything but the caption, for recording |
| `about(show?)`, `closeTransient()` | the sheet "About the data"; close menu, receipt and sheet |

Set `data-cap="film"` on the root element to show the caption without a box.

## Pieces

| File | Piece |
|---|---|
| `index.js`, `dom.js` | mounting, the update cycle, helpers and icons |
| `bar.js` | the bar, the menu of the other layers, the ground and time switches, the player of the flight, notices |
| `receipts.js`, `statement.js` | numbers with their receipts; the statement for city, worst case and plan with the comparison of today and plan |
| `detail.js`, `about.js` | a clicked object with its figures; the sheet "About the data" |
| `surface.css` | the styles of all pieces |

The surface imports `formatValue`, `receiptOf`, `isUnverified`, `sourceText` and `externalUrl` from `../numbers.js`. That file has no dependency of its own.

## Rules the surface keeps

- No number is typed in the surface. A number comes from the registry by its id or from a row of a card, and it opens its receipt on click.
- A registry id that is missing shows "receipt missing". An entry that is not verified shows "not verified yet".
- The colours of the worst cases come from the switches of the host. The surface defines none.
- Selectors for recordings: `#mode-today`, `#mode-plan`, `#ctl-<id>`, `#all` (in the menu behind `#o2-more`), `#card-close`, `#o2-flight`.
