# Bridge tools (design study)

Tools for running and recording the deck.gl twin with a three.js city under its canvas (`?under=<url>`, see "city under the canvas" in `twin/src/core/main.js`). The page under the canvas is the R3F twin with `?follow=1` (#112).

## One address for both pages

The deck.gl twin reads repo files, the R3F twin reads its API. `serve_both.py` serves both from one port without a backend: repo files from one checkout, the built web app and its API responses as files from another folder.

```
npm --prefix web run build                                   # in a checkout that has ?follow=1
python3 twin/tools/bridge/export_api_files.py http://localhost:8000 web/dist valencia   # the backend runs once for this
python3 twin/tools/bridge/serve_both.py <checkout with twin/> <checkout with web>/web/dist 8833
```

Then open `http://127.0.0.1:8833/twin/?world=w3&look=day&scene=riverbed&under=%2Fprojects%2Fvalencia%2Ftwin%3Flook%3Dmodel%26follow%3D1%26ui%3D0%26tilt%3D0%26time%3Dday`.

Measured on 5 December 2026 (Apple M3 Pro, headless Chrome, 1920 x 1080): the page asks only this one host; the first six scenes of the flight run at 23 to 46 frames per second, against 9 to 16 with the Vite development server on a second port.

## Recording frame by frame: `steprec.mjs`

demoreel's `webrec` slows the page clock tenfold and plans one screenshot every 167 ms. On this page a screenshot took 0.8 to 0.9 s, so the film would run five to seven times too fast. The slowed clock itself does reach the page in the frame.

`steprec.mjs` owns the clock of every document of the page instead: time stands still and moves on by 1/60 s per picture, in the parent and in the frame alike, CSS transitions included. How long a screenshot takes no longer matters.

```
node twin/tools/bridge/steprec.mjs "<url>" out.mp4 6 1920x1080 "window.twin.shared.tour.state().scene_t > 0.02" twin/tools/bridge/bridge_measure.js
```

Arguments: address, output file, seconds of film, size, a JavaScript condition that starts the take (the recorder runs forward without pictures until it holds), and a script to run in the page before the take. It uses the `puppeteer-core` that demoreel installs in `~/.cache/demoreel` and the Chrome in `CHROME_PATH`. The result is an MP4 at 60 frames per second for `hv.py clip`.

Measured: 0.48 s per picture from one address, 0.84 s with the development server, at 1920 x 1080. Six seconds of the scene `riverbed`: both page clocks and the three.js clock agree in every sampled picture, and the city and the layers show the same camera in every picture.

## Measuring: `bridge_measure.js`

Run it in the outer page (the last argument of `steprec.mjs`, or the console) and add `&clock=1` to the inner address. It shows the clock of the outer page, the clock of the page under the canvas and its three.js clock, and how far apart the camera of the layers and the camera of the city were in the same frame. `window.__bridge` holds the samples.
