# Bonus model: what already stands in the city's hazard zones

The brief asks for "a model that spots what already stands in a hazard zone from satellite images alone: buildings, building sites, parks, liveable areas". This folder trains such a model on a Sentinel-2 scene of the city and reports only finds it is very sure of, each inside a counted worst-case zone of the PangeAI toolkit and each with a toolkit receipt. The team's city is Valencia; the code runs for any city with a file in `cities/`.

In short: a two-stage gradient-boosted classifier reads only the Sentinel-2 true-colour image of Valencia from 8 September 2026 and labels every 10 m pixel; its training labels come from Overture footprints, WorldCover 2021 and GHSL residents. Five-fold spatial cross-validation on 640 m blocks means every find was predicted by a model that never saw the labels of its own block. At a confidence of at least 0.9 the held-out precision is 94.7 % for buildings, 91.2 % for park vegetation and 99.1 % for liveable areas. Building sites come from change against a second scene of 28 June 2025. Ten finds inside the counted zones, each confirmed in its zone and inside the city boundary by `read_sites`, are in `data/bonus/valencia/finds/` with before, after and zone views. A series of eight scenes since September 2024 shows that one of them, F04, is a building site that started after the flood of October 2024, inside the 1-in-500 river zone, and that no map shows yet.

## Result for Valencia: ten finds for the jury

All ten on one sheet: [`data/bonus/valencia/finds/overview.jpg`](../../data/bonus/valencia/finds/overview.jpg). Every evidence point lies inside the claimed zone and inside the boundary according to `read_sites` (call `b9b210ba610e0c56`, layers `flood_river`, `wildfire`, `population`, boundary ref `e39384d8b7900f24`). Confidence is the model's mean probability over the patch; for the building site it is p(building) + p(paved) on the changed ground.

| Find | Class | Point (lat, lon) | Confidence | Area | Zone at the point (toolkit) | Card |
|---|---|---|---|---|---|---|
| F01 | Park | 39.47553, -0.36793 | 0.99 | 5.28 ha | river flood 1-in-500, 6.5 m deep | [card](../../data/bonus/valencia/finds/F01_park.png) |
| F02 | Building | 39.47797, -0.39838 | 0.98 | 0.46 ha | river flood, 0.9 m | [card](../../data/bonus/valencia/finds/F02_building.png) |
| F03 | Liveable area | 39.42976, -0.36514 | 1.00 | 17.74 ha | wildfire, WUI interface | [card](../../data/bonus/valencia/finds/F03_liveable_area.png) |
| F04 | Building site | 39.43469, -0.33785 | 0.81 | 0.78 ha | river flood, 0.9 m; wildfire, WUI interface | [card](../../data/bonus/valencia/finds/F04_building_site.png) |
| F05 | Park | 39.47860, -0.38923 | 0.98 | 2.54 ha | river flood, 7.1 m | [card](../../data/bonus/valencia/finds/F05_park.png) |
| F06 | Building | 39.45089, -0.33200 | 0.95 | 0.42 ha | river flood, 1.6 m | [card](../../data/bonus/valencia/finds/F06_building.png) |
| F07 | Liveable area | 39.48515, -0.36537 | 1.00 | 1.20 ha | river flood, 0.6 m | [card](../../data/bonus/valencia/finds/F07_liveable_area.png) |
| F08 | Park | 39.49212, -0.40442 | 0.98 | 3.32 ha | river flood, 4.8 m | [card](../../data/bonus/valencia/finds/F08_park.png) |
| F09 | Building | 39.42921, -0.33410 | 0.95 | 0.56 ha | wildfire, WUI interface | [card](../../data/bonus/valencia/finds/F09_building.png) |
| F10 | Liveable area | 39.44671, -0.33343 | 1.00 | 2.79 ha | river flood, 1.1 m | [card](../../data/bonus/valencia/finds/F10_liveable_area.png) |

F04 is a new structure on a plot that was bare ground in June 2025; the card shows both dates, and the time-lapse in the next section shows all eight scenes since September 2024. Ten reserves (R01 to R10: two building sites, two liveable areas, six parks) are confirmed the same way (`read_sites` call `2893bcc999c38f6f`) and have cards too. Outlines, points and receipts for all twenty: `data/bonus/valencia/finds.geojson` and `finds.csv`.

### How the ten were chosen

- The out-of-fold maps give 81 patches inside a counted zone: 41 parks, 25 buildings, 8 liveable areas, 7 building sites.
- 33 pass the rules below (confidence, size, evidence point at least 20 m inside, map labels agree on at least half the patch).
- 4 were rejected at the visual check, with the reason in `cities/valencia.vetting.json`: a football pitch with artificial turf and a green strip by a road (both taken for parks), a dark farm field (park), and greenhouse roofs among fields (building site).
- 10 jury finds and 10 reserves were spread over the four classes and the city; all 20 were confirmed by `read_sites`.

### New in the zone: built after the 2024 flood, missing from the maps

Eight cloud-free Sentinel-2 scenes from 26 September 2024, a month before the flood of 29 October 2024, to 27 November 2026 (`find_scenes` calls `52c0d823aecf814b`, `d1c5af926908f58a`, `dd9efb29af26b212`, `91475765981a8965`, `ddd7eaba90ba57d2`, `5e86f3794a32f8b5`, `ddcfed174bfed339`, `608c12326dea4868`). `new_in_zone.py` looks for patches inside a counted zone that the model calls built today, whose colour changed strongly against September 2024 on the model's scene and on the latest scene, whose change came as a step (stable before, stable at the end, unlike container yards and fields), and that Overture (release 2026-11-18.0, which includes OpenStreetMap) does not have on at least 90 % of their area.

Five candidates passed; a time-lapse of each was checked by eye (`cities/valencia.vetting.json`, section `new_in_zone`).

| Find | What the eight scenes show | Zone at the point (toolkit) | Not in Overture | Time-lapse |
|---|---|---|---|---|
| F04 (jury find) | plot levelled between 2025-01-24 and 2025-04-24; dark structures on it from 2025-11-25; the hall covers the patch on 2026-09-08 | river flood 1-in-500, 0.9 m; wildfire | 100 % of the patch | [card](../../data/bonus/valencia/new/F04_timelapse.png) |
| N01 | two round dark tanks until 2025-06-28; a flat white structure in their place from 2025-11-25 | wildfire, WUI interface (`read_sites` `950169264f06292e`) | 93 % | [card](../../data/bonus/valencia/new/N01_timelapse.png) |

Rejected at the visual check: cleared ground beside the F04 site, a junction in the port that was paved over, and a roof that turned dark (new roof or panels as likely as a new building). Outlines and receipts: `data/bonus/valencia/new_finds.geojson`.

So F04 is a building site that started after the flood inside the 1-in-500 river zone and that no map shows yet; the time-lapse makes it checkable at a glance.

### Model quality (Valencia, held-out blocks, 1,273,847 labelled pixels)

| Stage-1 class | Labelled pixels | Precision | Recall | Precision at confidence >= 0.9 |
|---|---|---|---|---|
| building | 149,577 | 0.77 | 0.74 | 0.947 |
| paved | 214,964 | 0.70 | 0.70 | 0.904 |
| trees | 113,062 | 0.69 | 0.73 | 0.922 |
| grass | 181,834 | 0.59 | 0.62 | 0.875 |
| trees or grass (park vegetation) | | | | 0.912 |
| crops | 169,123 | 0.70 | 0.65 | 0.867 |
| bare | 32,751 | 0.44 | 0.49 | 0.793 |
| water | 295,769 | 0.98 | 0.93 | 0.996 |
| wetland | 116,767 | 0.73 | 0.84 | 0.822 |

Overall stage-1 accuracy is 0.75 over eight classes. Stage 2 (liveable or not, 288,693 labelled built pixels): accuracy 0.967, liveable precision 0.986 and 0.991 at a confidence of at least 0.9. All numbers: `data/bonus/valencia/metrics.json`.

## Input: satellite images only

- The model's scene: the least cloudy Sentinel-2 scene of the last six months at the city centre, from `find_scenes` (true colour, 10 m, 8-bit RGB). `clip_scene.py` reads only the window over the city from the cloud-optimised GeoTIFF and writes it without resampling, in the scene's own UTM pixels.
- An earlier scene, about a year before, also from `find_scenes`, warped onto the same pixel grid. It feeds the building-site rule and the before view of the evidence cards.

The model sees these colour bands and nothing else. Every feature in `features.py` is computed from them: colour ratios per pixel, and means, spread and edge strength in windows of 30 m to 610 m.

## Labels: map data, used for training and checking only

Labels come from toolkit exports logged in `data/calllog.jsonl` and stored in `data/raw/` under their call_id. `build_labels.py` puts them on the pixel grid of the image.

| Class | Label rule |
|---|---|
| building | Overture footprints (`export_features` buildings) cover at least 60 % of the 10 m pixel |
| paved | WorldCover 2021 built-up, no Overture footprint (roads, squares, yards) |
| trees, grass, crops, bare, water, wetland | the WorldCover 2021 class covers at least 75 % of the 20 m cell (`export_grid` land_cover at 20 m) and no footprint touches the pixel |
| liveable area (stage 2) | built pixel where GHSL 2025 counts at least 120 residents per hectare (`export_grid` population at 100 m); "not liveable" is built land with at most 5 residents per hectare |

Pixels that fit no rule are left out. Only pixels inside the city boundary are used, because judging happens inside it.

## Model

`train_model.py` trains two gradient-boosted tree classifiers (scikit-learn `HistGradientBoostingClassifier`).

1. Stage 1 assigns each 10 m pixel to one of the eight classes above from the image features.
2. Stage 2 decides for built pixels whether they belong to a liveable (residential) area. Its inputs are the image features plus the stage-1 class shares around the pixel at 50 m to 410 m, so it also sees only the image.

Validation is spatial. The image is cut into 640 m blocks, each block falls into one of five folds at random, and each fold is predicted by a model trained on the other four. Every probability on the map therefore comes from a model that never saw the labels of its own block. The finds are taken from these out-of-fold maps, so a find is a prediction for ground the model was not trained on, not an echo of the training labels.

## From pixels to finds

`find_objects.py` turns the out-of-fold maps into patches and keeps the sure ones.

| Find class | Rule |
|---|---|
| Building | p(building) >= 0.85; the selection keeps compact patches of 0.4 to 2 ha with a mean of at least 0.93 |
| Park | p(trees) + p(grass) >= 0.9, inside the city fabric (at least 30 % built within 310 m on the model's own map); the selection keeps at least 0.8 ha with a mean of at least 0.95 |
| Building site | new structure on ground that was bare in the earlier scene: the pixel now looks built (p(building) + p(paved) >= 0.6), its colour changed strongly between the two scenes (top 3 % in the city, after matching the colour distributions), and the earlier pixel was light and not green; more than 150 m from open water; the selection keeps at least 0.4 ha |
| Liveable area | p(liveable) >= 0.95 on pixels with p(building) >= 0.6, cut to the counted zones; the selection keeps at least 1 ha |

Bare ground alone is not reported as a building site: in a first run nearly all such patches were beaches and quays.

Zones: a building, park or building site counts as in a zone when at least 90 % of its pixels lie in one counted zone on the toolkit grids, the five hazards of the today-versus-plan comparison: river flood 1-in-500 years, coastal flood 2100, liquefaction, landslide and wildfire. Heat and quake shaking are not counted and not used.

`select_finds.py prepare` also asks for an evidence point at least 20 m inside the patch and for at least half of the patch's pixels to be supported by the independent map labels (building sites excepted, since no map labels them). It spreads the ten jury finds over the four classes and keeps them at least 400 m apart, 800 m within one class. A person then looks at every selected find in both scenes; rejects go with their reason into `cities/<city>.vetting.json` and are listed in the selection output, so nothing is dropped silently. `select_finds.py attach` reads the toolkit's `read_sites` answer for each evidence point and drops any find whose point the toolkit does not put in the claimed zone. `make_evidence.py` draws one card per find.

## Files

Per city in `data/bonus/<city>/`:

- `finds.geojson`, `finds.csv`: the finds with outline, evidence point, class, confidence, zone and receipt.
- `finds/*.png`: one evidence card per find (before, after, zone), `finds/overview.jpg` with the ten jury finds.
- `metrics.json`: cross-validated precision and recall per class.
- `prediction_10m.tif`: the out-of-fold map (band 1 class, band 2 confidence x 100, band 3 liveable probability x 100) in the scene's UTM zone, for the twin.
- `s2_<date>_tci.tif`: the two image clips.
- `new_finds.geojson`, `new/*_timelapse.png`: structures new in the zones since September 2024, with eight-scene time-lapses.

## Run it for a city

The city's base data must exist first: boundary (`find_place`), the 100 m and 50 m grids and the buildings, as the data head start exported them.

```bash
python3.12 -m venv .venv && .venv/bin/pip install -r scripts/bonus/requirements.txt
.venv/bin/python scripts/bonus/plan_exports.py --grid100-call <call_id of the 100 m grid>
```

`plan_exports.py` prints the remaining toolkit calls: two `find_scenes` and one to a few `export_grid` tiles for land cover and the wildfire zone at 20 m. Make those calls, log them with `python3 -I scripts/calllog.py sync --transcript <session transcript>` (or the hook), and write `scripts/bonus/cities/<city>.json` with the call ids (see `cities/valencia.json`). Then:

```bash
export BONUS_CITY=<city>
.venv/bin/python scripts/bonus/clip_scene.py
.venv/bin/python scripts/bonus/clip_scene.py --before
.venv/bin/python scripts/bonus/build_labels.py
.venv/bin/python scripts/bonus/train_model.py        # about 9 minutes on an Apple M3 Pro
.venv/bin/python scripts/bonus/find_objects.py
.venv/bin/python scripts/bonus/select_finds.py prepare
# look at the selection, add rejects to cities/<city>.vetting.json, run prepare again
# read_sites on data/bonus/<city>/cache/sites_points.json, logged in data/calllog.jsonl
.venv/bin/python scripts/bonus/select_finds.py attach <read_sites call ids>
.venv/bin/python scripts/bonus/make_evidence.py
# new in the zone: time series in series_calls, then check by eye and record in the vetting file
.venv/bin/python scripts/bonus/clip_scene.py --series
.venv/bin/python scripts/bonus/new_in_zone.py
.venv/bin/python scripts/bonus/make_timelapse.py --candidates
.venv/bin/python scripts/bonus/select_new.py
.venv/bin/python scripts/bonus/make_timelapse.py
```

No GPU is needed.

## Limits

- One date and three colour bands at 10 m. Single small buildings are below what the image resolves; the model finds blocks, large buildings and areas.
- WorldCover is from 2021 and the scene is recent, so land that changed since then carries wrong labels. Cross-validation measures against these labels and understates the model where the city changed.
- "Liveable area" is learnt from GHSL residents per hectare, a modelled population grid, not from census blocks.
- Building sites have no map label. The rule rests on change between two dates, and the before and after views on the card are the check.
