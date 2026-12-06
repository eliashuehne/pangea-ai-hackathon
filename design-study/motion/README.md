# Design study: a playback camera for React Three Fiber

Design study, not for merge. It plays the motion scores of the design session "camera and animation" in a three.js scene. The scores are data in `twin/motion/playback.json` (written by `twin/motion/playback_export.py`).

## The building block

`src/playback.js` reads the playback data and answers for any time: where the camera stands and looks, which dissolve is running, the state of every layer and the caption. It depends on nothing.

`src/PlaybackCamera.jsx` is a component for React Three Fiber that leads the camera of the scene along a score. It knows nothing about the scene. The scene gives it one function that turns longitude, latitude and height into scene coordinates:

```jsx
import { PlaybackCamera } from './PlaybackCamera.jsx';
import file from '../../../twin/motion/playback.json';

const toScene = (lon, lat, h) => [(lon - o.lon) * o.m_per_deg_lon, h, -(lat - o.lat) * o.m_per_deg_lat];

<Canvas>
  <YourScene />
  <PlaybackCamera file={file} score="B2" toScene={toScene} playing onFrame={({ t, distance, layers, caption, transition }) => { /* scene glue */ }} control={ref} />
</Canvas>
```

| Prop | Meaning |
|---|---|
| `file`, `score` | The parsed playback data and the id of a score (`B1`, `B2`, `B3`, `U1`, ...). |
| `toScene` | `(longitude, latitude, height_m) => [x, y, z]`. |
| `playing`, `loop` | Start when mounted; start again at the end. |
| `range` | `[from_s, to_s]`: play only this stretch, for example one run. Every run can be repeated on its own. |
| `lens` | `true`: use the lens a run names (the close shot of B2 names 60 mm). `false`: keep the perspective of a map view. |
| `onFrame` | Called every frame with the time, the camera and target in scene coordinates, their distance, the running transition, the next dissolve, the layer values and the caption. Near and far plane, fog, shadows, layers and text are the scene's business and belong here. |
| `control` | A ref that receives `play(from_s)`, `pause()`, `seek(t)`, `step(t)`, `time()`. |

Time: the score time advances by the difference of the `requestAnimationFrame` timestamps, so a recorder that slows the page clock records the right speed. `control.step(t)` shows one moment and resolves when the picture is drawn; a recorder that sets the time of every frame uses it.

Inside a run the camera follows a Hermite spline through the samples of the run. Across a cut nothing is interpolated. A dissolve is reported to `onFrame`; the scene decides how to draw it.

## The trial

`src/main.jsx` tries the camera on the model city of the world study (`../world`). It reads that study and does not change it. Everything specific to that scene is in this file: the conversion of coordinates, near and far plane, fog, shadows, the river flood (driven by the track `water`), the caption and the dissolve (the last picture of the outgoing shot fades out over the new shot).

```
cd design-study/world && npm install      # and fill public/ as its README says
cd ../motion && npm install
npm run dev                               # http://127.0.0.1:8824/?dir=B2&autoplay=1
```

`?dir=<score>`, `?autoplay=1`, `?loop=1`, `?lens=0`, `?caption=0`, `?post=0`. `Space` plays. The page sets `body[data-ready="1"]` when the scene is built and three frames are drawn, and offers `window.study.step(t)`, `play()` and `seek(t)`, the same handles as the deck.gl study in `twin/motion/`, so `twin/motion/record.mjs` records both (`BASE=http://127.0.0.1:8824/ node twin/motion/record.mjs B2 out.mp4`).

What the model city does not have yet: the plan, the moves and the network. The trial therefore shows the camera, the flood and the captions of a score, and nothing of the tracks `vacate`, `green`, `moves`, `receive` and `network`.
