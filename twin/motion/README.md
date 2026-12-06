# Motion study: camera and animation

A study of the design session "camera and animation" (directions B1 to B3). It is not part of the twin. It shows the same sequence three times, each in another motion language: the approach to the old bed of the Turia, the river flood rising, and the change to the plan.

Two more scores, U1 and U2, came from Johannes' feedback on the first round (the moves were hard to read, too fast, too much at once). They show the change to the plan one step at a time over 25 seconds: the flood, the buildings in the flood zone, four moves one after another, the park. U1 moves dots along a line, U2 flies blocks over the city. Johannes chose U1. It uses the colour code of the chosen layer design E1 (`"palette": "e1"`: river blue for the origin, plan green for the destination). `U1F` is a cut of 8.5 seconds for the film: the flood stands, the buildings are marked, two moves, the park.

Johannes chose the camera of B2 with the second flood of B3. `SEL` puts everything chosen into one score of 34 seconds: the wide shot, the close shot in which the flood spreads and marks the houses it reaches, a zoom out, the moves of U1, and a dissolve to the view from above, where the same flood rises again over the plan.

The world is a light stand-in (light ground, light buildings, light sky) so that the motion can be judged apart from the colours. The data are the Valencia files of the repo: buildings, roads, land cover, the river flood depth of the 1-in-500-year scenario, the plan and the network.

## Open it

```
python3 twin/serve.py 8824
```

Then open http://localhost:8824/twin/motion/ .

| URL | What it does |
|---|---|
| `?dir=B1`, `?dir=B2`, `?dir=B3`, `?dir=U1`, `?dir=U2`, `?dir=U1F`, `?dir=SEL` | Which score. |
| `&t=<seconds>` | A still of that moment. |
| `&autoplay=1`, `&loop=1` | Play once, or again and again. |
| `&hud=1` | Score time and frames per second. |
| `&caption=0` | No caption. |
| `&nav=twin`, `&nav=tuned` | Free navigation with the twin's controller settings, or with the settings this study proposes. `&inertia=<ms>` and `&zoomspeed=<n>` try other values. |
| `&dpr=1` | Render at lower resolution. |

Keys: `Space` plays the current score, `1` `2` `3` play B1 to B3, `F` hands the camera to the mouse.

For a recorder: wait for `body[data-ready="1"]`. Then either call `study.play()` (the page runs on its clock), or set the time of every frame yourself with `await study.step(t)` and take one screenshot after each call. The page fires the window event `study` with `detail.type` `start` and `end`. `study.seek(t, dir)` shows a still.

## Recording: what was measured

demoreel `webrec` slows the page clock tenfold and expects one screenshot every 167 ms. On this page at 2560 x 1440 one screenshot took 214 to 350 ms (headless Chrome 158 on an M3 Pro, measured on 5 December). The recorder then runs late, the page clock runs on, and the film plays up to twice as fast as the score in those passages. A panel with `backdrop-filter` alone added about 120 ms per screenshot, so the caption here has none.

The clips of this study were therefore taken frame by frame with `study.step(n / 60)` (`node twin/motion/record.mjs B1 out.mp4`): the recorder sets the time, waits for the picture and takes the screenshot. The length of a take then does not depend on the speed of the machine. 14 seconds of film took 93 to 117 seconds to capture with three takes running at once.

## Time

Everything on screen is a pure function of the score time `t`. While a score plays, `t` advances by the delta of the `requestAnimationFrame` timestamp. The page uses no timer, no frame counter and no deck.gl transition. A recorder that slows the page clock therefore records the right speed, and every take is repeatable.

## A score

`scores.json` holds the three scores. A score is data that any renderer can play: camera keys, tracks from 0 to 1 over time, and curves as cubic-bezier control points.

```json
{
  "title": "Flyover",
  "duration_s": 14,
  "camera": { "mode": "spline", "start_speed": 0.6, "end_speed": 0.3,
    "keys": [ { "t": 0, "longitude": -0.3478, "latitude": 39.45, "zoom": 12.95, "pitch": 50, "bearing": -46 } ] },
  "wave": { "type": "directional", "origin": [-0.35, 39.455], "bearing": -42, "length_m": 5200, "soft": 0.16 },
  "moves_style": { "kind": "arcs", "height": 0.22, "trail": 0.28 },
  "tracks": { "water": [ { "t": 2, "v": 0 }, { "t": 7.5, "v": 1, "ease": "inOut" } ] },
  "captions": [ { "from": 2.4, "to": 8.4, "scene": "river", "follow": "water", "count": "continuous", "in_s": 0.5, "out_s": 0.4 } ]
}
```

| Field | Meaning |
|---|---|
| `camera.mode: "spline"` | One continuous path. The camera passes every key at its time `t`; speed is continuous at every key (Hermite spline, tangents from the neighbouring keys). `start_speed` and `end_speed` are the share of the natural speed at the first and the last key: 0 starts or ends at rest, 1 keeps moving. |
| `camera.mode: "shots"` | A list of shots. Each has `from`, `to`, a `start` view, an `end` that lists what changes, an `ease` and `in`: `"cut"` or `"dissolve"` with `in_s`. In a dissolve the last picture of the shot before fades out over the new shot. |
| `tracks` | Each track is a list of keys `{t, v, ease}` with `v` from 0 to 1. `ease` shapes the way from the key before to this key and names a curve from `curves`. |
| `tracks.water` | Level of the river flood. The water spreads from the deepest cells to the shallowest, and each cell rises from 30 percent of its depth to its full depth. |
| `tracks.water_alpha` | Opacity of the water. |
| `tracks.vacate` | Buildings on land that the plan clears disappear. |
| `tracks.green` | The cleared land turns into parkland. |
| `tracks.moves`, `tracks.moves_lines` | The moves of residents as travelling marks, or as still lines for the largest moves. |
| `tracks.receive` | Buildings in districts where at least 20 percent of the plan residents move in get a warm tone and grow by 22 percent. Both are display assumptions of this study. |
| `tracks.network` | Growth of the network, in order of the distance along the network. |
| `tracks.affected` | Buildings on land that the plan clears take the colour of the origin, all at once, and a circle appears at each origin of a featured flow. |
| `mark: "water"` | Instead of `affected`: a building on cleared land takes the colour of the zone at the moment the flood reaches it, that is when `tracks.water` passes the depth rank of the water cell under it. Buildings with no river water under them are not marked. |
| `tracks.origins` | With `mark: "water"`: the circles at the origins of the featured flows appear. |
| `flows` | Moves that play one after another, with `tracks.moves` as their clock. The `count` largest flows whose two ends lie within `radius_m` of `centre` and whose length is between `min_m` and `max_m` are featured, one per block at each end, in the order given by `sweep_bearing`. They share the first `featured_share` of the clock in turn. In its turn a flow shows its line, then its marks leave one by one (`marks`: `"dots"` on the line or `"blocks"` through the air, one mark per `residents_per_mark`), then they arrive. The circle at the origin shrinks with the residents who have left, the circle at the destination grows with those who have arrived; the area of a circle follows the residents of the flow. The line ends in an arrowhead at the landing point. Buildings that leave follow the flow of their block. Around each landing point the buildings of the receiving districts change with the arrivals, nearest first: almost every building near the point, fewer and fewer towards the edge of a radius that follows the residents of the flow, each tinted to its own degree. So the tint forms an irregular patch around the point where the marks land, and nothing is tinted where no flow is shown. Every other flow follows together in the rest of the clock, without a line and without a tint. A flow runs from where the leaving buildings of its block stand to where the buildings of the receiving districts in its block stand (`plan/moves.json` names blocks of 1 km). |
| `wave` | The order in which `vacate`, `green` and the start of each move pass over the city: `"none"` (all at once), `"radial"` (outwards from `origin` over `radius_m`) or `"directional"` (along `bearing` from `origin` over `length_m`). `soft` is the width of the soft edge. |
| `moves_style` | `"arcs"` with a peak height as a share of the length and a travelling mark of length `trail`, or `"tokens"`: one dot per move slides over the ground. |
| `captions` | Text from `twin/tour/tour.json`: `scene` is the scene id, `step` an index into its `steps`. The texts are not changed. `count` says how the first number of the caption appears: `"continuous"` follows the track named in `follow`, `"steps"` follows it in that many steps, `"none"` shows the final number at once. Numbers come from `data/numbers.json`. |
| `curves` | Name to cubic-bezier control points `[x1, y1, x2, y2]`, as in CSS. |

## What keeps the picture calm

- Everything flat on the ground (ground, streets, cleared land, flood) is drawn in a fixed order without a depth test. With a depth test, layers at the same height fight for each pixel and the streets flicker while the camera moves.
- Streets are never thinner than one pixel. A thinner line appears and disappears from frame to frame.
- With the palette `e1`, the cleared land and the flood are pictures, not cells: the cells are blurred and cut off at a threshold that wanders a little, so the edges are round and irregular and no single square shows. The flood has ten such pictures for its spread and fades from one to the next.

## Playback data for other renderers

`playback.json` holds each score in a form that needs none of the study's code. Write it with `python3 twin/motion/playback_export.py`.

- Four times per second: the camera `position` and the look-at `target` as `[longitude, latitude, height in metres]`, the same two in metres from an origin (`position_m`, `target_m`: x east, y north, z up), the value of every track under `layers`, and the caption that is shown (`scene`, `step`, and `number_share` for the first number).
- `sections`: the shots, or the stretches between the keys of a spline, each with `from_s`, `to_s`, `duration_s`, its curve and the camera at its start and end.
- `runs`: the stretches in which the camera moves without a cut, each with `in` (`cut` or `dissolve`), `in_s` and its own samples of `position` and `target`, including both ends exactly. A player interpolates inside a run and never across a cut. A shot may name `lens_mm` in `scores.json`: then the run carries `lens_mm` and `fov_vertical_deg`, and its camera stands further back so that the target keeps its size. A map view cannot show a lens; the grid under `samples` always holds the camera of the map view.
- `fov_vertical_deg` is 36.87, which is a focal length of 36 mm on full frame. A deck.gl map view has this one perspective. A renderer with a free camera can change it per shot.
- The conversion was checked against deck.gl: the ray through the middle of the picture meets the target, and the angles to the ground points under the edges of the picture differ by less than 0.2 degrees from the field of view.

## The moves as data

`moves.json` holds the moves for other renderers. Write it with `node twin/motion/moves_export.mjs` while the study is served; the script asks the study, so both agree.

- `water`: the 50 m cells of the river flood and their rank by depth, for marking that follows the water (`scores.<id>.mark` is `"water"`).
- `grid`, `freed_cells`, `intake_cells`: the 100 m grid, the cells the plan clears and the cells of districts that take residents in. A building whose centre lies on a freed cell leaves.
- `scores.<id>.flows`: the featured flows with `from`, `to` and `ctrl` (a quadratic curve), `radius_m` of their circles, their turn on the clock (`t0`, `t1`), the growth of the line (`line_from`, `line_to`), `head_at`, and for each mark `dep` and `arr`. The clock is the layer track `moves` in `playback.json`.
- `scores.<id>.rest`: the window in which every other building on cleared land leaves.
- `tint_radius_m`, `tint_districts_only` and `rules`: how buildings around a landing point are tinted.
- `palette`: the colours of the score.

## Files

```
twin/motion/
  index.html
  study.css     the stand-in look
  study.js      data, layers, player
  scores.json   the three scores
  playback.json the scores as plain playback data (written by playback_export.py)
  record.mjs    takes a score frame by frame with a set time
  moves.json    the moves as plain data (written by moves_export.mjs)
```

The study reuses `twin/src/core/io.js`, `sources.js` and `numbers.js` and the vendored libraries. It changes no file of the twin.
