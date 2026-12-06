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

The panel shows the scene, the time left in it and the time of the whole flight. A click on a segment of the bar jumps to that scene. The buttons under the bar do the same as the keys.

Fixed selectors for recorders and tests: `#tour-play`, `#tour-prev`, `#tour-next`, `#tour-restart`, and `#tour-scene-<id>` for the segment of a scene.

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

The flight has one time source: the `dt` of the core's frame loop, which comes from the `requestAnimationFrame` timestamp. A recorder that slows the page clock, as demoreel does, records it at the right speed. The core caps `dt` at a quarter of a second, so the flight keeps its scripted length down to four frames per second and runs longer below that. A recorder can wait for `body[data-ready="1"]`, which the core sets after loading; the take then starts after the lead time.

## A scene

```json
{
  "id": "riverbed",
  "chapter": "today",
  "title": "The old riverbed of the Turia",
  "caption": "The river flood fills the old bed of the Turia {{valencia.today.ciutat_arts.flood_river_depth_m}} metres deep beside the Ciutat de les Arts i les Ciències.",
  "sub": "The data show the river flood for this scenario: {{control:river.note}}.",
  "duration_s": 8,
  "move_s": 5,
  "view": { "longitude": -0.355, "latitude": 39.461, "zoom": 13.8, "pitch": 64, "bearing": -40 },
  "end": { "longitude": -0.361, "latitude": 39.467, "bearing": -30 },
  "set": { "on": { "river": true } },
  "steps": [ { "at_s": 5, "caption": "…" } ]
}
```

| Field | Meaning |
|---|---|
| `view`, `end` | The camera drifts at constant speed from `view` to `end` during the whole scene. `end` lists only what changes. Press `C` in the twin to copy the current camera. The zoom is the zoom in a window that is `reference_width_px` wide (see below). |
| `move_s` | How long the camera takes to blend from the scene before onto this path. `0` cuts. |
| `duration_s` | Length of the scene. `target_s` at the top of the file is the length of the whole flight; the panel reports a difference. |
| `set` | What the scene switches: `mode` (`today` or `plan`), `on` (single worst cases by id), `all` (`true` or `false` for every worst case). Switches stay until a later scene changes them, also when a scene is opened directly. `on` also takes switches that are not worst cases: the scene `network` sets `network`, which starts the growth of the network, and the scene `power` sets `systems`, which shows the sites of the city systems. The network stays on until the end of the flight; the scene `cut` switches the city systems off again, so the last pictures show water, freed land and the network. `all` leaves such switches untouched. |
| `steps` | Things that happen inside the scene at `at_s`: `set`, a new `caption` and `sub`, `"pick": true` (clicks the object in the middle of the screen and opens its card), `"pick": {"longitude": …, "latitude": …, "layer": "network"}` (clicks that point; with `layer`, only an object of that module answers), `"select": null` (closes the card). |
| `caption`, `sub` | The line on screen and the small line under it. |
| `alt` | The caption without its number. It is shown while a number of the caption has no verified entry in the registry, so a finished sentence never reads "receipt missing". Without `alt` the placeholder shows "receipt missing". |
| `needs` | The id of a layer module the scene depends on (`network`, `systems`), or a list of ids. While that module has no data, the caption says that the files for the layer are not in this checkout yet, in place of the scene's own text. |

**Window width.** The same zoom level shows twice as much ground in a window twice as wide. `reference_width_px` at the top of `tour.json` is the window width the cameras were framed at. The flight adds the difference, so every scene shows the same stretch of the city from left to right on a laptop, on a projector and in the film at 1600 by 900. In a wider format the picture loses a strip at the top and at the bottom. When you copy a camera with `C` in a window of another width, subtract log2(window width / reference width) from its zoom.

**Data edges.** With a flat camera the upper part of the picture reaches far. Aim such a camera into the city, never across the city boundary, and check the scene at 1600 by 900.

Keep bearings close between neighbouring scenes. The camera turns the short way, and a turn of more than about 40 degrees within one `move_s` reads as a swing. Bearings may run past 180 or below minus 180 to keep an orbit going in one direction.

## Texts and numbers

Every caption is a full sentence that says what the picture shows and, where it holds a number, where the number comes from. No slogans, no fragments. Scene titles in the panel may be short.

A caption claims only what is built. Sources the captions were checked against: the method of the network in `network/meta.json` and the notes of the network model (today's streets outside every counted zone, shortest safe paths between the districts weighted by residents), the uses of the cleared land in `new_use` of `plan/freed_land.geojson`, and the kinds and `text` of the sites in `systems/sites.geojson` (solar on roofs and paved yards, substations and their replacements, heat spots, tree rows, wetlands, shelters). The power sites have no ids in the registry yet, so their caption holds no number. The twin has no layer yet for the finds of the satellite model, so the flight has no scene for them.

No number is typed into a caption. The module reports a typed digit in the panel.

- `{{<id>}}` is filled from `data/numbers.json` through `ctx.numbers.verified(id)`, and the receipt of that number is added to the small line. If the id is not in the registry, or its entry is not verified yet, the caption shows "receipt missing" in its place.
- `{{control:<id>.note}}` is the scenario label of a worst-case switch, taken from the hazards module (for example the return period of the river flood).

Ids the captions use:

| Scene | Id | In the registry |
|---|---|---|
| `today` | `valencia.city.population.residents` | yes |
| `riverbed` | `valencia.today.ciutat_arts.flood_river_depth_m` | yes |
| `river` | `valencia.today.flood_river.residents_in_zone` | yes |
| `coast` | `valencia.today.flood_coast.residents_in_zone` | yes |
| `fire` | `valencia.today.wildfire.residents_in_zone` | yes |
| `split` | `valencia.today.any_zone.residents_about`, `valencia.limits.hot_days.grain_km`, `valencia.today.network_split.north_pct`, `valencia.today.network_split.south_pct` | yes |
| `plan` | `valencia.plan.population.residents`, `valencia.plan.moves.residents`, `valencia.plan.moves.mean_distance_m`, `valencia.plan.freed_land.area_km2` | yes |
| `district` | `valencia.plan.districts.count` | yes |
| `crossings` | `valencia.network.crossings.count` | not yet |
| `shelters` | `valencia.shelters.all.sites`, `valencia.shelters.residents.share_within_limit`, `valencia.shelters.walk.limit_m` | yes |
| `all` | `valencia.plan.flood_river.residents_in_zone`, `valencia.plan.flood_coast.residents_in_zone`, `valencia.plan.wildfire.residents_in_zone` | yes |

"In the registry" refers to `data/numbers.json`. If an id is renamed there, change it in `tour.json`; nothing else depends on it. A placeholder whose id is missing shows "receipt missing".
