# Toolkit requests: housing plan v1

From the housing plan (Peter). All toolkit calls run on Johannes' account, so the call log stays in one place.

## 1. read_sites check of every district (needed before 21:00)

Peter chose plan v1 (PR #23) over plan v0e (PR #11) for this check on 5 December, 18:20 PT, and kept its 20 m margin from the river and coast zones at 18:22 PT.

**What it proves.** Every district has a zone share of 0 in all five counted zones. That is the Hazard-proof receipt.

**File.** `plan/districts.geojson` on branch `claude/housing-plan-v1-113445`, built by `python3 -I scripts/build_plan.py` (plan `valencia_housing_v1`). It holds 146 features, each a MultiPolygon of axis-aligned rectangles, with 5,945 vertices in all and at most 140 in one feature.

**Calls.** These follow the procedure that verified plan v0e. `scripts/plan_batches.py` and `scripts/verify_plan.py` come from PR #11, by Johannes, unchanged.

1. `python3 -I scripts/plan_batches.py` lists 4 batches of at most 50 features and 2,000 vertices:

   | Batch | Features | Vertices | Ids |
   |---|---|---|---|
   | 1 | 50 | 1,985 | D-00-00 to D-06-08 |
   | 2 | 50 | 1,585 | D-07-08 to D-08-12 |
   | 3 | 38 | 1,995 | D-09-12 to D-05-15 |
   | 4 | 8 | 380 | D-06-15 to D-14-27 |

2. `save_shapes` with `features` = the output of `python3 -I scripts/plan_batches.py 1`. Then send batches 2, 3 and 4 the same way, each with `append_to` = the `ref` of the previous call. The ref of the fourth call holds all 146 features. v0e used the same chain: `a0b06b473997ecca`, then `9b19979eb334a073`, then `59b60275c55592e9`.
3. `read_sites` with `sites_ref` = that ref, `boundary_ref` `e39384d8b7900f24` and `layers` `["population"]`, with `offset` 0, 11, 22 and so on up to 143.
   - That is 14 calls: v0e got 11 sites per page with one layer (`6a8df832842981c4`: "read 11 of 128 sites at 1 layers").
   - The `exposure` block lists every hazard whatever the layers (`80c57338d4b30dcc`).
4. Sync the call log, then run `python3 -I scripts/verify_plan.py --ref <ref> --saves <call id 1>,<call id 2>,<call id 3>,<call id 4>`. Without problems, run it again with `--write`. That writes `receipt` (the read_sites call id), `verified: true`, `area_m2_read_sites` and `data_gaps` into `plan/districts.geojson`.
5. Send Peter the ref and the four save_shapes call ids, or push the call log and the written `plan/districts.geojson` to the branch. Do not run `build_plan.py` after `--write`: it rewrites the file with `receipt: null`. The geometry it builds is identical, so `verify_plan.py --write` would restore the receipts.

**Pass rule per district** (as `verify_plan.py` checks it):

- `outside_boundary == false`.
- `zone_share == 0` and `residents_in_zone == 0` for every counted hazard that read_sites models under the polygon.
- A hazard that read_sites does not model there is listed as a data gap, not as 0. v0e had such gaps for liquefaction near the port; PR #14 explains why no liquefaction zone can occur there.
- read_sites echoes the declared `residents` and `built_m2`.

**Write back.** `verify_plan.py --write` does this. A district that fails keeps `verified: false`. Please send Peter its id and the zone_share.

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
