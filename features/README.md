# Utopia features

Features of the plan beyond the minimum that the brief asks for. Each feature is placed by toolkit data and carries the same receipts as the mandatory systems: a `read_sites` check of its location and zone shares, and the values that place it. Work in progress on branch `utopia`.

## Candidates

| Feature | Placed by | Status |
|---|---|---|
| Flood park on the river zone | river flood depth for 1-in-10, 1-in-100 and 1-in-500 years, cleared land of the housing plan | in progress |
| Bridges above the flood level | crossings of the network model, 1-in-500 water level, freeboard from a cited standard | in progress |
| Metro control centre and depot on safe ground | zone shares 0, distance to railways and substations | in progress |
| Early warning on the river | points where the river zone enters the city, cleared land at the zone edge | data check |
| Fire belt at the wildfire zone | wildfire zone edge next to housing, belt width from a cited rule | data check |
| Coastal dune park | cleared land in the coastal zone | data check |

The selection is decided at the 21:00 sync.

## Files (planned)

- `features/<feature>.geojson`: one FeatureCollection per feature.
- `features/utopia.geojson`: all features merged, served to the twin as layer `features.utopia`.
- `data/numbers.d/features.json`: the totals of every feature as register entries (schema v1, area `features`).
- `backend/twin_api/features/`: the module that rebuilds every file above with one command (standard library only).

## Feature contract

The contract follows `systems/README.md`, so the twin can show features and systems the same way.

- GeoJSON FeatureCollection, WGS84 longitude and latitude.
- Properties: `id` (unique string), `feature` (one of `flood_park`, `bridges`, `metro_control`, `early_warning`, `fire_belt`, `coastal_park`), `kind`, `title` and `text` (English, factual), `why_here` (English: the values that place it), measures in snake_case with the unit in the name, `numbers` (register ids for the twin), `call_ids` (inputs), `receipt` (call id of the `read_sites` check or `null`), `receipt_site` (site id in that check) and `verified`.
