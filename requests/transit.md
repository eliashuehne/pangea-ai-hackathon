# Toolkit requests: transit

From the transit work (`backend/twin_api/systems/transit.py`, `systems/transit.md`). All calls go through Johannes' account; please put the receipt files in `data/raw/` and the calls in `data/calllog.jsonl` as usual.

## 1. Verify the north-south crossings (needed)

- **Tool:** `read_sites`
- **Sites:** the 18 features of `systems/crossings.geojson` whose `side_a` and `side_b` are `north` and `south` (14 road, 4 rail). Use each feature's `id` as the site id and its LineString as the geometry. If `read_sites` does not accept lines, send each feature's `zone_mid_lonlat` as a Point instead, with the same id.
- **Layers:** `flood_river`, `flood_river_rp100`, `flood_river_rp10`, `flood_coast`
- **Boundary:** `boundary_ref` `e39384d8b7900f24`
- **Why:** every crossing carries `verified: false` until a receipt confirms the maximum flood depth along it. Our maxima come from the 50 m grid `b208de52e1b9ee72` (RP500) and the 100 m grids `6b9539797ece4388` and `9c59901d217b616d`. The receipt's `max` and `suspect` fields also answer an open question: in some cells the 1-in-100 and 1-in-10-year depths exceed the 1-in-500-year depth at 100 m (for example `X-road-f2e0d767`, Pont de les Arts), and we do not know whether the RP500 band leaves out suspect depths that the other two keep.

The 18 ids: `X-rail-1f21467f`, `X-rail-e3389fb1`, `X-rail-23fb8e32`, `X-rail-542208da`, `X-road-a301db3c`, `X-road-5be2cb42`, `X-road-5c83308c`, `X-road-2ced2dae`, `X-road-f2e0d767`, `X-road-c51bdc35`, `X-road-95d5009c`, `X-road-fb05b534`, `X-road-9774c263`, `X-road-73536a54`, `X-road-533ed1cb`, `X-road-bec6204b`, `X-road-32a89756`, `X-road-c1c1d8df`.

The ids are hashes of the geometry and stay the same when the plan changes. They change only if the roads, railways or zone grids change.

## 2. Stations (question, optional)

- **Tool:** `list_layers` (call `e4ed8844b6adfe00`) lists no station or transit-stop layer.
- **Question to PangeAI:** can `export_features` deliver railway stations or transit stops for the boundary `e39384d8b7900f24`?
- **Why:** reach is measured to the line, not to stations, so the metro and tram shares are an upper bound. With stations the 400 m figure would measure access.

## 3. Later: the network model's lines

When Elias' lines are in the repo, no toolkit call is needed for reach (`(cd backend && uv run python -m twin_api.systems.transit) --lines <file>`). If the new lines include new crossings of the river zone, those crossings need the same `read_sites` check as in 1.
