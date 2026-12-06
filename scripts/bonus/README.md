# Bonus model: what already stands in the city's hazard zones

The brief asks for "a model that spots what already stands in a hazard zone from satellite images alone: buildings, building sites, parks, liveable areas". This folder trains such a model on a Sentinel-2 scene of the city and reports only finds it is very sure of, each inside a counted worst-case zone of the PangeAI toolkit and each with a toolkit receipt.

RESULTS_PLACEHOLDER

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
- `finds/*.png`: one evidence card per find (before, after, zone), `finds/overview.png` with all of them.
- `metrics.json`: cross-validated precision and recall per class.
- `prediction_10m.tif`: the out-of-fold map (band 1 class, band 2 confidence x 100, band 3 liveable probability x 100) in the scene's UTM zone, for the twin.
- `s2_<date>_tci.tif`: the two image clips.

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
.venv/bin/python scripts/bonus/train_model.py        # about 8 minutes on an Apple M3 Pro
.venv/bin/python scripts/bonus/find_objects.py
.venv/bin/python scripts/bonus/select_finds.py prepare
# look at the selection, add rejects to cities/<city>.vetting.json, run prepare again
# read_sites on data/bonus/<city>/cache/sites_points.json, logged in data/calllog.jsonl
.venv/bin/python scripts/bonus/select_finds.py attach <read_sites call ids>
.venv/bin/python scripts/bonus/make_evidence.py
```

No GPU is needed.

## Limits

- One date and three colour bands at 10 m. Single small buildings are below what the image resolves; the model finds blocks, large buildings and areas.
- WorldCover is from 2021 and the scene is recent, so land that changed since then carries wrong labels. Cross-validation measures against these labels and understates the model where the city changed.
- "Liveable area" is learnt from GHSL residents per hectare, a modelled population grid, not from census blocks.
- Building sites have no map label. The rule rests on change between two dates, and the before and after views on the card are the check.
