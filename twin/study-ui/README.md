# Surface study for the Valencia twin

Johannes chose O2 "one bar" on 5 December 2026. It now runs in the twin itself: `twin/src/core/surface.js` and `surface.css`, switched on with `?skin=o2` (see `twin/README.md`). This folder keeps the study that led to the choice.

Design study, not for merge. It shows three surfaces for the twin over captures of the world, in the same five states, so that Johannes can choose one. The technology of the world behind it is open, so the surface is plain HTML and CSS without a framework and lies over any map. The chosen surface is then wired into the twin.

## Open it

```
python3 twin/serve.py 8823
```

Then open `http://localhost:8823/twin/study-ui/?o=2&state=case&bg=photo`.

| Parameter | Values |
|---|---|
| `o` | `1` floating cards, `2` one bar, `3` almost nothing |
| `state` | `start`, `case` (river flood on), `plan`, `detail` (a district with its receipt open), `flight` |
| `bg` | `light` (map ground), `photo` (PNOA orthophoto) |
| `about=1`, `more=1`, `fold=figures` | open the sheet "About the data", the layers menu, the figures of the selected object |

The page is a working prototype: the switches, the keys of the twin (`1` to `4`, `0`, `P`, `Space`, `Esc`), `A` for the aerial photo and `I` for "About the data" work. A click on a number opens its receipt.

## What is real and what is a stand-in

- Real: every number. Registry numbers come from `data/numbers.json` by id, district values from `plan/districts.geojson`, receipts from `data/calllog.jsonl`, flight captions and times from `twin/tour/tour.json`. No number is typed in `study.js`. A registry id that is missing shows "receipt missing" (in this checkout: `valencia.network.crossings.count` in the layers menu). A district value that the plan computes shows "computed by the plan" and says on click why it has no receipt.
- Real: the legend texts in "About the data". `legends.json` is dumped from the running twin with `tools/legends.js`.
- Stand-in: the world behind the surface. `bg/` holds captures of the deck.gl twin with `?theme=light` and `?theme=photo`, two themes that exist only on this branch (`twin/src/core/style.js`, `main.js`, `style.css`). `bg/` is not committed; `tools/world.js` makes the captures.
- Stand-in: the hazard colours (`--hz-*` in `tokens.css`). The session "Gefahren und Plan" sets them.

The orthophoto is the PNOA of the IGN (CC BY 4.0). The surface shows the attribution "Obra derivada de PNOA 2024 CC-BY 4.0 scne.es" whenever the photo is on.

## Files

| File | Content |
|---|---|
| `tokens.css` | font, ink, surface material, radii, hazard placeholders, type sizes |
| `study.css` | shared pieces (number, flag, receipt, comparison, folds, segmented switch, caption), then one block per surface |
| `study.js` | data loading, the topic (one statement for the current selection), the three render functions, input |
| `legends.json`, `picked.json`, `inventory-current.json`, `words.json` | legend texts of the twin, the card the twin returns for the click in the scene `district`, the lines and word count of the current panel, the word counts of the three surfaces |
| `tools/` | `world.js` (captures of the world), `shots.js` (screenshots of the study), `legends.js` (legend dump and inventory), `twin-shots.js` and `clip.js` (screenshots and a clip of the chosen surface in the running twin, `?skin=o2`). They need `playwright-core` and Chrome: `PLAYWRIGHT_CORE=<path to playwright-core> node twin/study-ui/tools/shots.js <outdir>` |

## Pieces to port

| Piece | In the study | Notes for the port |
|---|---|---|
| `Num` | `num()`, `fileNum()`, `delta()` | a button with the value; opens the receipt; states: verified, not verified yet, receipt missing, no receipt |
| `Receipt` | `receiptHTML()`, `callHTML()` | registry text, tool, data version, time, arguments, call id |
| `Topic` | `topic()`, `districtTopic()` | one statement per selection: city, one worst case, plan, object. Returns the sentence, the comparison of today and plan, more figures and a note |
| `Compare` | `compare()` | two bars, today and plan, widths from the two values; the difference as a chip |
| `Segmented`, `Folds`, `About`, `Caption` | `seg()`, `foldsHTML()`, `aboutHTML()`, `captionHTML()` | shared by all three surfaces |
| Surface | `renderO1()`, `renderO2()`, `renderO3()` | composition only; each is 30 to 40 lines here |

## Wiring it into the deck.gl twin

Counted on `twin` at `ba0fab7`.

- `twin/src/core/ui.js` (260 lines): about 230 lines are replaced (panel template, `sync()`, `card()`, `rowHTML()`, `showReceipt()`, caption, help). `slot()`, `toast()`, `status()`, `setHidden()` and the interface to `main.js` stay. About 350 lines come from `study.js`.
- `twin/src/core/style.css` (247 lines): all but about 25 lines are replaced by `tokens.css`, the shared part of `study.css` and the block of the chosen surface, about 250 lines together.
- `twin/src/tour.js` can stay as it is. The surface hides the slot `tour` and draws the flight button, pause and time from `ctx.shared.tour`.
- A card from a module has kicker, title, rows, note and source. For a statement with a comparison, as the district has in the study, a card needs two optional fields: the sentence and the comparison of today and plan. Without them the surface shows the title and the first row.
- A switch for the aerial photo at run time depends on the world. `?theme=photo` on this branch is chosen at load time and is a stand-in.
