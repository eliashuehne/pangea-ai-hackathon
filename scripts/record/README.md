# Recording the twin frame by frame

`steprec.mjs` records a page into an MP4 at 60 frames per second in true time. It is meant for the R3F twin (`/projects/<id>/twin`) and works for any page that sets `<body data-ready="1">` when it is built.

## Why not demoreel's `webrec`

`webrec` slows the page clock tenfold and plans one screenshot every 167 ms. On the twin a screenshot takes longer (measured on 5 December 2026: 0.3 to 0.9 s on an Apple M3 Pro), so the page runs on between the pictures and the film plays several times too fast (five to seven times in the test). `steprec.mjs` owns the clock instead: time stands still, moves on by 1/60 s, the page draws, then the picture is taken. How long a screenshot takes no longer matters.

The result is an ordinary MP4 that demoreel takes as a clip (`hv.py clip`).

## Run

```
node scripts/record/steprec.mjs "<url>" out.mp4 13 1280x720 "" scripts/record/example-camera.js
```

| Argument | Meaning |
|---|---|
| url | the page, for example `http://localhost:5173/projects/valencia/twin?look=model&time=day&ui=0` |
| out.mp4 | the film |
| seconds | length of the film |
| WxH | size, default `1920x1080` |
| start condition | JavaScript that is true when the take should begin, for example `window.twin.shared.tour.state().scene_t > 0`; the recorder runs forward without pictures until then. Empty: begin at once |
| page script | a file with JavaScript that runs in the page before the take |

Needs: Node, ffmpeg, Google Chrome (or `CHROME_PATH`), and the `puppeteer-core` that demoreel installs in `~/.cache/demoreel`. Chrome runs headless in a process of its own; no window opens.

## How the clock works

Before any script of the page runs, the recorder replaces `performance.now`, `Date.now`, the timestamp of `requestAnimationFrame`, `setTimeout` and `setInterval` in every document of the page (frames included). While the page loads they follow real time. When the page is ready the clock is frozen. For every picture the recorder adds 1/60 s in every document, fires the timers that are due, moves CSS transitions and animations by the same step, waits four drawn frames and takes the screenshot.

What the page must do for this to work: animate from the frame's time (the `dt` of `useFrame`, the store's clock, `performance.now()`), never by a fixed step per drawn frame. `web/src/twin/core/README.md` has the rule for layers. Web Workers and the network are not slowed; a page must not change its picture after `data-ready` because late data arrives.

## A camera path

`example-camera.js` is a page script: key frames with a map view (`longitude`, `latitude`, `zoom`, `pitch`, `bearing`) and state changes (`window.twin.set`), played on the page clock through `window.twin.view.set`. A flight that lives in the twin replaces it: then the start condition waits for the flight and no page script is needed.

## Cost

Measured on 5 December 2026 (Apple M3 Pro, headless Chrome):

- 1.0 s per picture at 1280 x 720 for the R3F twin from the Vite development server, while other work loaded the machine: a clip of 13 s took 13 minutes.
- 0.48 s per picture at 1920 x 1080 from a built app, for the deck.gl twin with the R3F twin in a frame under it.

Plan 30 to 60 s of recording per second of film, and record from a built app (`npm --prefix web run build`, then `npm --prefix web run preview`) on a machine that does nothing else.
