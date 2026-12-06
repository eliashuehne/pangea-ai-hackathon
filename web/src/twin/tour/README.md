# The flight

The flight plays a list of scenes in the three.js scene: the three-minute flight of a city, and the single shots of the film. It is the flight of the deck.gl twin (`twin/src/tour.js` on the branch `twin`), with the same scene format, keys, addresses and `twin.shared.tour`.

| File | What it does | Who changes it |
|---|---|---|
| `projects/<project>/tour.json` | The flight of a project: scenes in order, texts, what each scene switches, steps, camera path | the flight session (content and wording) |
| `projects/<project>/tour.camera.json` | How the camera gets into each scene of `tour.json` | the motion session |
| `projects/<project>/film.json` | The shots of the film, one scene each, with their camera inside the file: `film` one camera through the city in 45 seconds, and the single shots `shot3`, `shot5`, `shot6` | the motion session |
| `engine.ts` | The player: scene clock, camera, steps, jumps, events. No DOM, no React, no city | |
| `sceneState.ts`, `captions.ts` | The switches of a scene, the text of a caption | the flight session |
| `Caption.tsx` | A caption component of the flight session; the layer does not use it, the surface draws the caption | the flight session |
| `Tour.tsx` | Inside the canvas: passes the frame's `dt`, shows dissolves, keys, start from the address | |
| `tours.ts` | Finds the lists of a project and picks the one the address asks for | |

It is mounted as a layer: `layers/tour/index.tsx` draws `<Tour>` inside the canvas and hands the sentence of the current scene to the surface (`ui.caption`, `surface/ui.ts`), which shows it as `#caption` above the bar. The flight has no panel of its own: the surface shows the player from `twin.shared.tour`.

## Flights from the planner

Open **Flight** to choose **Default** or **Smart**. Both play a 180-second comparison with the published baseline. The player holds the camera during the plan reveal, then follows a modeled resident move or shows another mapped intervention. **Moves of residents** can also animate the selected plan on the map.

The worker queues the Smart storyboard when the Smart planner publishes its ranked proposals. The worker caches the storyboard for the chosen baseline and proposal commits. A pending or unavailable Smart storyboard can use the deterministic story for the same plan. Valencia also has **Static**, which plays the authored pitch flight at its original pacing.

## A project brings its lists

Camera values, places and sentences are data of the project, not code of the player. A project gets a flight by adding the folder `projects/<project>/` with a `tour.json` (and, if wanted, a `tour.camera.json`); nothing else changes. A project without a folder has no flight, and neither has the scene as an underlay (`?follow=1`). A second city uses the same camera language by writing its `tour.camera.json` the same way: a wide view, a cut to a close view, a pull back as one move, dissolves between the other shots (`docs/twin-design.md`, section 4).

`?tour=<list>` plays another list of the project in place of `tour`. `?shot=<n>` plays the scene `shot<n>` of the list `film`.

## Keys

| Key | Action |
|---|---|
| `Space` | Play or pause. After a pause the flight continues where it stopped. |
| `→` `←` | Next or previous scene, shown with a short dissolve. |
| `Page Down` `Page Up` | Next or previous chapter. |
| `R` | Back to the first frame, paused. |

Before `Space` was pressed once, the arrow keys step through the scenes by hand: each scene plays and then holds with a slow orbit until the next key. After `Space`, scenes follow each other by themselves. Grabbing the camera pauses the flight; `Space` continues it, and the camera returns to the scene's path within a few seconds. Keys are ignored while a button or a field has the focus, and with a modifier key (Shift with an arrow turns the camera).

## Recording

| Address | What it does |
|---|---|
| `?autoplay=1` | Plays the whole list once. |
| `?scene=<id>` | Opens the scene in its end state: camera at the end of its path, every switch settled. |
| `?scene=<id>&play=1` | Plays this one scene. It starts on the last frame of the scene before it, so takes cut together. |
| `?shot=<n>` | Plays shot `<n>` of the film alone, from its own first frame. `?shot=film` plays the film's one long shot. |
| `&from=<seconds>` | With `?shot`: starts this far into the shot, with every switch and playback value as it stands at that time. For a take of one stretch of a long shot, for example the stretch at night. |
| `&lead=<seconds>` | Wait on the start frame before playing. Default: one second. |
| `&ui=0` | Hides the surface. Captions stay. |
| `&caption=0` | Hides the captions too, for clean plates. |

A take begins once `<body data-ready="1">` is set, the signal recorders wait for, and then after the lead time. The flight has one time source: the `dt` of the frame loop, the same the store steps with. A recorder that sets the page clock therefore records it at true speed, a frame drawn with `dt` 0 moves nothing, and a take started twice gives the same pictures.

The page fires the window event `twin:tour` with `detail.type` `start`, `scene`, `step`, `hold` (a single scene ended), `end` (the list ended), `pause`, `resume`, `restart`. The same list is in `twin.shared.tour.log`. `twin.shared.tour` has `scenes`, `total_s`, `start(id, { only, lead_s, own })`, `go(id)`, `showEnd(id)`, `play()`, `pause()`, `toggle()`, `next()`, `prev()`, `restart()` and `state()` (`{ phase, index, scene, scene_t, total_t, holding, auto, single }`), with the names of the deck.gl twin. For a recorder that waits for the take: `twin.shared.tour.log.some((e) => e.type === "start")`.

A list can set `rate`: it plays every scene, camera and layer playback that many times as fast as its seconds say, and the bar's clock shows real seconds. Valencia's flight (`tour.json`) plays at 1.25, so its 181 scene seconds take about 145 seconds. The film (`film.json`) has no rate and keeps its timings.

The jury link `?autoplay=1&jury=1` plays the full city tour in three minutes. It adjusts the playback rate to the sum of the scene durations.

## A scene

| Field | Meaning |
|---|---|
| `view`, `end` | The camera drifts at constant speed from `view` to `end` during the scene, and keeps orbiting slowly after it, so a take has material after its last second. `end` lists only what changes. Views are map views (`core/view.ts`). The zoom counts for a window `reference_width_px` wide; the flight adds log2(window width / reference width), so a scene shows the same stretch of the city from left to right in every window. |
| `duration_s`, `move_s` | Length of the scene, and the length of the blend onto its path with the transition `"move"`. |
| `set` | What the scene switches: `mode`, `on` (switches by id), `all` (every worst case). Switches stay until a later scene changes them, also when a scene is opened directly. A switch no layer has registered is left out, so the scene still runs. |
| `steps` | Things that happen inside the scene at `at_s`: `set`, a new `caption` and `sub`, `pick`, `"select": null` (closes the card). |
| `caption`, `sub`, `alt`, `needs`, `without`, `sub_needs` | The texts (`captions.ts`). No number is typed into a text: `{{id}}` is filled from the number register if the entry is backed. |
| `moves` | The moves of residents the scene tells: `[{ "from": [lon, lat], "to": [lon, lat], "ctrl": [lon, lat], "radius_m", "marks", "hazard" }]`. The layer `layers/moves/` draws them as circles and dots while the scene is on and its switch `moves` plays (`"set": { "on": { "moves": true } }`). |

## The way into a scene

`tour.camera.json` (or the block `camera` inside a list) says how the camera gets onto the scene's path. `default` applies to every scene that `scenes.<id>` does not list. Without it every scene is entered with `"move"`, as in the deck.gl twin.

| Field | Meaning |
|---|---|
| `in` | `"dissolve"`: the scene starts on its own path and the last picture of the scene before fades out over it during `in_s` seconds. `"wipe"`: the same, but the last picture leaves from left to right behind a thin white line, for a before and after of one view (the utopia flight ends on one). `"cut"`: the scene starts on its own path. `"move"`: the camera blends from where it is, with the speed it had, onto the path over the scene's `move_s`. |
| `view`, `end` | Camera values that replace those of the list for this scene (only the keys given). |
| `replay` | Switches whose playback starts again from zero when the scene starts, if the scene has them on. |
| `keys` | A path through several views in place of the drift: `[{ "t": 3.2, "zoom": 14 }, ...]`. Each key lists what changes against the view before; the camera passes every key at its time on a smooth curve. `start_speed` and `end_speed` scale the speed at the two ends: 1 keeps moving (a cut on the move), 0 starts from rest or comes to rest. |
| `tracks` | Playback values the scene sets by its own clock in place of the store's own rise: per switch id, or `"plan"` for the plan share, a list of `[seconds, value]`. A shot of the film sets how fast its flood rises this way. |

A jump with a key, the surface or `go(id)` is always a dissolve of `jump_s` seconds onto the state the flight has when it reaches that scene.

For a dissolve `Tour.tsx` copies the canvas after the frame is drawn into a second canvas above it and fades that out. The copy is taken during the last 0.3 seconds of the scene before, during the lead of a take, and for one frame before a jump.

## Steps that click

`"pick": true` clicks the middle of the screen, `"pick": { "longitude", "latitude", "layer" }` clicks that point. A layer that answers scripted clicks publishes a function `twin.shared.pickers[<id>] = ({ longitude, latitude }) => card | null`; the flight passes the card to `twin.select`. With `layer`, only that entry is asked. While no layer has published a picker, the step does nothing and the scene runs with camera and caption.

## The film's long shot

`film.json` holds the scene `film`: one camera that moves through Valencia for 41 seconds, as Johannes asked for the film on 6 December 2026 (one camera, no visible cuts, slow moves, the worst cases one after the other and large, the moves one by one with their origin and reason clear). The camera path is one list of `keys`; a key with `"speed": 0` lets the camera stand there for a moment. `steps` switch the layers at their seconds, and `tracks` set every playback value by the scene's clock, so the picture at any second is the same in every take. The top edge of the frame stays inside the data area in a window of 1920 by 1080 (checked for every tenth of a second; east of the data area lies the sea).

| Seconds | Light | What shows |
|---|---|---|
| 0 to 8.6 | night | The whole city, the camera stands. The grown network glows and grows: the front spreads over five seconds from a slow start, the tubes thin out over three seconds, then the network stands. The network shows only here. |
| 9 to 23 | golden hour, then day | One slow move south over the whole city. From 13 s the worst cases rise one after the other: the river flood over one and a half seconds, then the coastal flood at the port, then the wildfire zone in the south; the buildings each reaches take its colour |
| 23 to 29 | day | At the same height, two short moves one after the other: out of the wildfire zone, then out of the coastal zone. Only the hazard of the move's origin shows. |
| 29 to 36 | day | The camera goes down to the move out of the river flood and stays there: the circle at the origin, the line with its dots, the circle at the destination, the roofs there turning green; the buildings on freed land sink and the freed land turns green |
| 36 to 41 | day | The worst cases fade, the camera rises over the city: the zones are green freed land |

The three moves are the largest of `plan/moves.json` whose origin block has freed land of that hazard alone; origin is the centre of that freed land, destination the centre of the receiving district. A move can take its own stretch of the clock (`clock`), so the moves are told one by one with pauses for the camera.

The time of day is a setting of the page, so each light is a take of its own with the same camera, and the editor dissolves between them:

| Take | Address | Use |
|---|---|---|
| 1 | `?shot=film&ui=0&look=model&time=night&growth_glow=1` | 0 to 8.6 s |
| 2 | `?shot=film&from=8.6&ui=0&look=model&time=golden` | 8.6 to 13 s; its first frame held under the end of take 1 (the camera stands from 7.4 to 9 s, and the network is gone from 8.6 s) |
| 3 | `?shot=film&from=12.6&ui=0&look=model&time=day&tilt=0` | 13 to 41 s, dissolve 12.6 to 13.4 s |
