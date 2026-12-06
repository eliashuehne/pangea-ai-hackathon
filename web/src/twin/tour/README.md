# The flight

`tour.json` holds the scenes of the three-minute flight, as the deck.gl twin has them (`twin/tour/tour.json` on the branch `twin`). This folder plays them in the three.js scene. The flight is also the shot list of the film: every scene can be opened and recorded on its own.

| File | What it does | Who changes it |
|---|---|---|
| `tour.json` | Scenes: order, texts, what each scene switches, steps, camera path | the flight session (content and wording) |
| `camera.json` | How the camera gets into each scene | the motion session |
| `engine.ts` | The flight: scene clock, camera, steps, jumps, events. No DOM, no React | |
| `sceneState.ts`, `captions.ts` | Pure functions: the switches of a scene, the text of a caption | the flight session |
| `Tour.tsx` | Inside the canvas: passes the frame's `dt`, shows dissolves, keys, start from the URL | |
| `TourCaption.tsx`, `TourBar.tsx` | The sentence on screen, and the bar with play, scenes and time | |
| `tours.ts` | Which project has a flight (Valencia) | |

The flight is mounted as a layer: `layers/tour/index.tsx` draws `<Tour>` inside the canvas and `<TourCaption>` and `<TourBar>` over it (`LayerDef.Overlay`). A project without an entry in `tours.ts` has no flight, and neither has the scene as an underlay (`?follow=1`).

## Keys

| Key | Action |
|---|---|
| `Space` | Play or pause. After a pause the flight continues where it stopped. |
| `→` `←` | Next or previous scene, shown with a short dissolve. |
| `Page Down` `Page Up` | Next or previous chapter. |
| `R` | Back to the first frame, paused. |

Before `Space` was pressed once, the arrow keys step through the scenes by hand: each scene plays and then holds with a slow orbit until the next key. After `Space`, scenes follow each other by themselves. Grabbing the camera pauses the flight; `Space` continues it, and the camera returns to the scene's path within a few seconds. Keys are ignored while a button or a field has the focus.

Fixed ids for recorders and tests: `#tour-play`, `#tour-prev`, `#tour-next`, `#tour-restart`, `#tour-scene-<id>` for the segment of a scene, `#tour-caption` for the sentence.

## Recording

| URL | What it does |
|---|---|
| `?autoplay=1` | Plays the whole flight once. |
| `?scene=<id>` | Opens the scene in its end state: camera at the end of its path, every switch settled. |
| `?scene=<id>&play=1` | Plays this one scene. It starts on the last frame of the scene before it, so takes cut together. |
| `&lead=<seconds>` | Wait on the start frame before playing. Default: one second. |
| `&ui=0` | Hides the panels and the bar. Captions stay. |
| `&caption=0` | Hides the captions too, for clean plates. |

`?autoplay=1` and `&play=1` begin once `<body data-ready="1">` is set, the signal recorders wait for; the take then starts after the lead time. The flight has one time source: the `dt` of the frame loop, the same the store steps with. A recorder that sets the page clock therefore records it at the right speed, and a frame drawn with `dt` 0 moves nothing.

The page fires the window event `twin:tour` with `detail.type` `start`, `scene`, `step`, `hold` (a single scene ended), `end` (the flight ended), `pause`, `resume`, `restart`. The same list is in `twin.shared.tour.log`. `twin.shared.tour` has `scenes`, `total_s`, `start(id, { only, lead_s })`, `go(id)`, `showEnd(id)`, `play()`, `pause()`, `toggle()`, `next()`, `prev()`, `restart()` and `state()`, with the names of the deck.gl twin.

## The camera

Every scene has a path: the camera drifts at constant speed from `view` to `end` during the scene, and keeps orbiting slowly after it, so a take has material after its last second. Views are map views (`core/view.ts`). The zoom counts for a window `reference_width_px` wide; the flight adds log2(window width / reference width), so a scene shows the same stretch of the city from left to right in every window.

`camera.json` says how the camera gets onto that path when the scene starts:

| `in` | Meaning |
|---|---|
| `"dissolve"` | The scene starts on its own path. The last picture of the scene before fades out over it during `in_s` seconds. |
| `"cut"` | The scene starts on its own path. |
| `"move"` | The camera blends from where it is, with the speed it had, onto the path over the scene's `move_s`. |

`default` applies to every scene that `scenes.<id>` does not list. Without `camera.json` every scene is entered with `"move"`, as in the deck.gl twin. A scene entry can also replace camera values (`view`, `end`: only the keys given) and name switches whose playback starts again from zero when the scene starts (`replay`, only for switches the scene has on). A jump with a key, the bar or `go(id)` is always a dissolve of `jump_s` seconds onto the state the flight has when it reaches that scene.

For a dissolve `Tour.tsx` copies the canvas after the frame is drawn into a second canvas above it and fades that out. The copy is taken during the last 0.3 seconds of the scene before, during the lead of a take, and for one frame before a jump.

## Steps that click

`"pick": true` clicks the middle of the screen, `"pick": { "longitude", "latitude", "layer" }` clicks that point. A layer that answers scripted clicks publishes a function `twin.shared.pickers[<id>] = ({ longitude, latitude }) => card | null`; the flight passes the card to `twin.select`. With `layer`, only that entry is asked. While no layer has published a picker, the step does nothing and the scene runs with camera and caption.

## Texts, numbers and missing layers

No number is typed into a caption: `{{id}}` is filled from the number register if the entry is backed, `{{control:<id>.note}}` from a switch. A scene whose `needs` names a switch that no layer has registered shows its `without` text, or a sentence that says the layer is not in this twin yet. Switches that are not registered are left out of the state (`sceneState.ts`), so the scene runs with camera and caption. `tours.ts` warns in the console about a typed digit in a text and about a total length that differs from `target_s`.
