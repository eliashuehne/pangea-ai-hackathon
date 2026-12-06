# Toolkit requests: housing plan v1

From the housing plan (Peter). All toolkit calls run on Johannes' account, so the call log stays in one place.

## 1. read_sites check of every district (needed before 21:00)

**What it proves.** Every district has a zone share of 0 in all five counted zones. That is the Hazard-proof receipt.

**File.** `plan/districts.geojson`, built by `python3 -I scripts/build_plan.py`, plan `valencia_housing_v1`.

- 146 features. Each is a MultiPolygon of axis-aligned rectangles.
- 5,945 vertices in all, at most 140 in one feature. The file is about 0.5 MB.
- Each feature carries `id`, `residents` and `built_m2` (read_sites reads these two for exposure), plus `receipt: null` and `verified: false`.

**Calls.**

1. `save_shapes` with the features, in the batches `scripts/plan_batches.py` makes. Keep `id`, `residents` and `built_m2` in the properties. Our only logged save_shapes (`cbfeb3748c7412d0`) saved 3 features, so we do not know the per-call limit. If a batch is refused, halve it.
2. `read_sites` with `sites_ref` from step 1 and `boundary_ref` `e39384d8b7900f24`. Use layers `["flood_river", "flood_coast", "liquefaction", "landslide", "wildfire"]`.
   - The `exposure` block lists every hazard whatever the layers (read_sites `80c57338d4b30dcc` asked for three layers and returned all seven hazards). The five layers add the values per zone.
   - With 5 layers read_sites returned 8 sites per page (`ef05635ff47b6ea2`: "read 8 of 16 sites at 5 layers"). Expect about 19 pages for 146 districts. Repeat with `offset` until the summary no longer asks for more.

**Pass rule per district.**

- `exposure.<hazard>.zone_share == 0` and `residents_in_zone == 0` for flood_river, flood_coast, liquefaction, landslide and wildfire.
- `approx == false`.
- `outside_boundary == false`.
- `area_m2` within about 1 % of the feature's `area_m2` property. The 0.1 m inset per rectangle makes read_sites' area slightly smaller.

**Write back.** Put the read_sites call id into `receipt` and set `verified: true`. A district that fails keeps `verified: false`; please send me its id and the zone_share.

**Why it should pass.** read_sites counts 10 m pixels on the same lattice the plan is built on. The logged test rectangle covers exactly 3,250 sub-cells, and read_sites' share 0.5941538… is 1,931 / 3,250. The 50 m grid allows 1,928 to 1,938 zone sub-cells in that rectangle. Every district keeps 20 m from a superset of each zone (`plan/README.md`, `self_check` in `plan/plan_meta.json`).

**If a district fails.** The stricter variant keeps 50 m from river and coast and moves 181,897 residents instead of 151,257. It is ready to write:

```sh
python3 -I scripts/build_plan.py --margin-flood-subcells 5 --write
```

Then save and read the new file again.

## 2. Boundary polygon (nice to have, not blocking)

**What.** The full geometry of boundary `e39384d8b7900f24`. find_place `6d3ee25abd3381f0` returned only a simplified preview.

**Why.** v1 keeps sub-cells at the city edge when their 50 m cell and all 8 neighbours carry data in the 50 m grid `b208de52e1b9ee72`. That rule is derived from the data mask. The polygon would let the build check it exactly. Until then, the read_sites flag `outside_boundary` from request 1 is the check.

## 3. Freed land (optional)

`plan/freed_land.geojson` (299 features) has `residents: 0` and `built_m2: 0` everywhere. A read_sites pass with the same layers would give their zone shares for the Hazard-proof story ("this land returns to the river"). It is not needed for the plan receipt.
