# The flight

`tour.json` holds the scenes of the three-minute flight. `../src/tour.js` plays them. The flight is also the shot list of the one-minute film: every scene can be opened and recorded on its own.

## Keys

| Key | Action |
|---|---|
| `Space` | Play or pause. After a pause the flight continues where it stopped. |
| `→` `←` | Next or previous scene. The camera flies there from wherever it is. |
| `Page Down` `Page Up` | Next or previous chapter (the blocks of the script). |
| `R` | Back to the first frame, paused. |

Dragging, rotating or zooming the map by hand pauses the flight. `Space` continues it: the camera returns to the scene's path within a few seconds.

Before `Space` was pressed once, the arrow keys step through the scenes by hand: each scene plays and then holds with a slow orbit until the next key. After `Space`, scenes follow each other by themselves.

The panel shows the scene, the time left in it and the time of the whole flight. A click on a segment of the bar jumps to that scene.

## Recording

| URL | What it does |
|---|---|
| `?autoplay=1` | Plays the whole flight once. |
| `?scene=<id>` | Opens the scene in its end state: camera at the end of its path, every layer settled. |
| `?scene=<id>&play=1` | Plays this one scene. It starts on the last frame of the scene before it, with the same camera speed as in the full flight, so takes cut together. |
| `&lead=<seconds>` | Wait on the start frame before playing. Default: one second. |
| `&ui=0` | Hides the panels. Captions stay. |
| `&caption=0` | Hides the captions too, for clean plates. |
| `&dpr=1` | Renders at lower resolution. |

The scene ids are the `id` fields in `tour.json`. After a scene or the flight has ended, the camera keeps orbiting slowly, so a take has material after its last second.

For a tool that needs to know when a take is over: the page fires the window event `twin:tour` with `detail.type` `start`, `scene`, `hold` (a single scene ended) and `end` (the flight ended). The same list is in `twin.shared.tour.log`. `twin.shared.tour` also has `start(id)`, `go(id)`, `showEnd(id)`, `pause()`, `state()`.

The flight runs on the wall clock. On a slow machine it drops frames and still takes exactly the scripted time.

## A scene

```json
{
  "id": "riverbed",
  "chapter": "today",
  "title": "The old riverbed of the Turia",
  "caption": "The old riverbed of the Turia floods {{valencia.today.flood_river.riverbed_depth_m}} metres deep.",
  "sub": "River flood, {{control:river.note}}",
  "duration_s": 9,
  "move_s": 5,
  "view": { "longitude": -0.355, "latitude": 39.461, "zoom": 13.8, "pitch": 64, "bearing": -40 },
  "end": { "longitude": -0.361, "latitude": 39.467, "bearing": -30 },
  "set": { "on": { "river": true } },
  "steps": [ { "at_s": 5, "caption": "…" } ]
}
```

| Field | Meaning |
|---|---|
| `view`, `end` | The camera drifts at constant speed from `view` to `end` during the whole scene. `end` lists only what changes. Press `C` in the twin to copy the current camera. |
| `move_s` | How long the camera takes to blend from the scene before onto this path. `0` cuts. |
| `duration_s` | Length of the scene. `target_s` at the top of the file is the length of the whole flight; the panel reports a difference. |
| `set` | What the scene switches: `mode` (`today` or `plan`), `on` (single worst cases by id), `all` (`true` or `false` for every worst case). Switches stay until a later scene changes them, also when a scene is opened directly. |
| `steps` | Things that happen inside the scene at `at_s`: `set`, a new `caption` and `sub`, `"pick": true` (clicks the object in the middle of the screen and opens its card), `"pick": {"longitude": …, "latitude": …}`, `"select": null` (closes the card). |
| `caption`, `sub` | The line on screen and the small line under it. |

Keep bearings close between neighbouring scenes. The camera turns the short way, and a turn of more than about 40 degrees within one `move_s` reads as a swing. Bearings may run past 180 or below minus 180 to keep an orbit going in one direction.

## Texts and numbers

No number is typed into a caption. The module reports a typed digit in the panel.

- `{{<id>}}` is filled from `data/numbers.json` and the receipt of that number is added to the small line. If the id is not in the registry, the caption shows "receipt missing" in its place.
- `{{control:<id>.note}}` is the scenario label of a worst-case switch, taken from the hazards module (for example the return period of the river flood).

Ids the captions use today:

| Id | Meaning | Source named in the script |
|---|---|---|
| `valencia.today.residents` | residents of Valencia | `check_city` |
| `valencia.today.flood_river.residents_in_zone` | residents in the river flood zone | `check_city` |
| `valencia.today.flood_coast.residents_in_zone` | residents in the coastal flood zone | `check_city` |
| `valencia.today.wildfire.residents_in_zone` | residents in the wildfire zone | `check_city` |
| `valencia.today.flood_river.riverbed_depth_m` | water depth in the old riverbed, metres | `read_sites` |
| `valencia.today.network.parts` | parts the city splits into when streets in the zones are closed | `scripts/network_check.py` |
| `valencia.plan.residents_moved` | residents who move in the plan | checked plan |
| `valencia.plan.mean_move_m` | mean distance of a move, metres | checked plan |
| `valencia.plan.network.riverbed_crossings` | crossings of the network over the old riverbed | network model |
| `valencia.plan.residents_in_zone` | residents in any hazard zone after the plan | `read_sites` on all housing |
| `valencia.plan.districts_cut_off` | districts cut off after the plan | network check |

If the registry uses other ids, change them in `tour.json`; nothing else depends on them.
