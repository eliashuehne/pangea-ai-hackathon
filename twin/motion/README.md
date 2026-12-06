# Motion study: camera and animation

A study of the design session "camera and animation" (directions B1 to B3). It is not part of the twin. It shows the same sequence three times, each in another motion language: the approach to the old bed of the Turia, the river flood rising, and the change to the plan.

The world is a light stand-in (light ground, light buildings, light sky) so that the motion can be judged apart from the colours. The data are the Valencia files of the repo: buildings, roads, land cover, the river flood depth of the 1-in-500-year scenario, the plan and the network.

## Open it

```
python3 twin/serve.py 8824
```

Then open http://localhost:8824/twin/motion/ .

| URL | What it does |
|---|---|
| `?dir=B1`, `?dir=B2`, `?dir=B3` | Which score. |
| `&t=<seconds>` | A still of that moment. |
| `&autoplay=1`, `&loop=1` | Play once, or again and again. |
| `&hud=1` | Score time and frames per second. |
| `&caption=0` | No caption. |
| `&nav=twin`, `&nav=tuned` | Free navigation with the twin's controller settings, or with the settings this study proposes. |
| `&dpr=1` | Render at lower resolution. |

Keys: `Space` plays the current score, `1` `2` `3` play B1 to B3, `F` hands the camera to the mouse.

For a recorder: wait for `body[data-ready="1"]`, then call `study.play()`. The page fires the window event `study` with `detail.type` `start` and `end`. `study.seek(t, dir)` shows a still.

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
| `wave` | The order in which `vacate`, `green` and the start of each move pass over the city: `"none"` (all at once), `"radial"` (outwards from `origin` over `radius_m`) or `"directional"` (along `bearing` from `origin` over `length_m`). `soft` is the width of the soft edge. |
| `moves_style` | `"arcs"` with a peak height as a share of the length, or `"tokens"` that slide over the ground. `trail` is the length of the mark. |
| `captions` | Text from `twin/tour/tour.json`: `scene` is the scene id, `step` an index into its `steps`. The texts are not changed. `count` says how the first number of the caption appears: `"continuous"` follows the track named in `follow`, `"steps"` follows it in that many steps, `"none"` shows the final number at once. Numbers come from `data/numbers.json`. |
| `curves` | Name to cubic-bezier control points `[x1, y1, x2, y2]`, as in CSS. |

## Files

```
twin/motion/
  index.html
  study.css     the stand-in look
  study.js      data, layers, player
  scores.json   the three scores
```

The study reuses `twin/src/core/io.js`, `sources.js` and `numbers.js` and the vendored libraries. It changes no file of the twin.
