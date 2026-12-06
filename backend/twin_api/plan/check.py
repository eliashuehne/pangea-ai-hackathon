"""Check the housing plan in plan/ against the grids, without the toolkit.

Works from the district polygons back to the grid cells, the opposite
direction of build_plan.py, so a mistake in the builder does not pass
unnoticed.

Checks:
 1. Declared residents add up to the check_city population (860,025).
 2. Every polygon is an axis-aligned rectangle; the 100 m cells it overlaps
    are counted, no cell belongs to two districts, and the count matches the
    `cells` property (a polygon that reached into a neighbouring cell would
    break the count).
 3. Every overlapped cell lies inside the boundary, is not an edge cell
    (inside share at least 0.995) and has 0 in all five counted zone bands
    of the 100 m export (river, coast, liquefaction, landslide, wildfire).
    Cells where a counted band has no value are listed as a NOTE: the
    builder reads "no value" as outside the zone, and read_sites reports
    such land as "not modelled". For liquefaction the zone also needs
    shaking of 0.1 g or more, so the shaking band is printed next to it.
 4. No 50 m cell of the finer river and coast export (b208de52e1b9ee72)
    with a zone value above 0 lies inside a district.
 5. plan/plan_meta.json matches the files: districts, declared population,
    vertices, freed land, moves.
 6. Receipts: every receipt in plan/districts.geojson must be a read_sites
    call in data/calllog.jsonl whose answer shows that district inside the
    boundary, with zone share 0, 0 residents and 0 m2 in the river, coast,
    landslide and wildfire zones, and liquefaction either at zone share 0
    or without a value while the shaking zone share (quake_pga) is 0. The
    shapes ref that was read must have been saved from features equal to
    the plan file. With --require-receipts a missing receipt fails the run.

 7. Limits of the data, plan/limits.json: residents on cells without a
    liquefaction value today and after the plan, and residents who move
    10 km or more, each with its definition. With --write-limits the file
    is written; this runs backend/twin_api/plan/build.py into a temporary folder to
    get the residents per cell, checks that this build equals the districts
    in plan/, and leaves the files in plan/ untouched. Without the flag the
    values that follow from the plan files are compared with the file.

Usage: uv run python -m twin_api.plan.check (from backend/) [--require-receipts] [--write-limits]
Exit code 0 when every check passes, 1 otherwise. Standard library only.
"""
import json
import math
import sys
from pathlib import Path

from ..grid import COMPARED, num, read_grid

from ..paths import REPO_ROOT as ROOT
PLAN = ROOT / "plan"
RAW = ROOT / "data/raw"
GRID_A = RAW / "6b9539797ece4388_export-grid-population-built-surface-flo.tif"
GRID_BBOX = RAW / "f890881da240e2da_export-grid-population-built-surface.tif"
GRID_50 = RAW / "b208de52e1b9ee72_export-grid-flood-coast-flood-river-elev.tif"
POPULATION_2025 = 860025  # check_city 9924905561477caa
PARTIAL_BELOW = 0.995
FINE_BANDS = ("flood_river:in_zone", "flood_coast")
FOUR = ("flood_river", "flood_coast", "landslide", "wildfire")
LOG = ROOT / "data/calllog.jsonl"
LIMITS = PLAN / "limits.json"
BLOCK = 10  # cells per block side, as in build_plan.py
FAR_M = 10000  # a move of this many metres or more counts as long

results = []


def check(name: str, ok: bool, detail: str) -> None:
    results.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}: {detail}")


def builder_cells():
    """Run backend/twin_api/plan/build.py into a temporary folder and return the
    variables of its main() together with the districts it wrote. The builder
    keeps the residents per cell only in memory, so they are read from there.
    The files in plan/ are not touched."""
    import contextlib
    import io
    import tempfile

    from . import build as build_plan

    got = {}

    def keep(frame, event, arg):
        if event == "return" and frame.f_code is build_plan.main.__code__:
            got.update(frame.f_locals)

    with tempfile.TemporaryDirectory() as tmp:
        plan_dir, build_plan.PLAN = build_plan.PLAN, Path(tmp)
        sys.setprofile(keep)
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                build_plan.main(["build_plan.py"])
        finally:
            sys.setprofile(None)
            build_plan.PLAN = plan_dir
        rebuilt = json.loads((Path(tmp) / "districts.geojson").read_text())
    missing = [k for k in ("stay", "moved_in") if k not in got]
    if missing:
        raise SystemExit(f"build_plan.py no longer has the variables {missing} in main()")
    return got, rebuilt


def main(argv) -> int:
    districts = json.loads((PLAN / "districts.geojson").read_text())
    freed = json.loads((PLAN / "freed_land.geojson").read_text())
    moves = json.loads((PLAN / "moves.json").read_text())
    meta = json.loads((PLAN / "plan_meta.json").read_text())
    feats = districts["features"]

    names, bands, m = read_grid(str(GRID_A))
    width, height, px = m["width"], m["height"], m["pixel_deg"]
    west, north = m["west"], m["north"]
    A = {n: i for i, n in enumerate(names)}
    pop, built = bands[A["population"]], bands[A["built_surface"]]
    counted = [h for h in COMPARED if h in A]

    nx, bx, mx = read_grid(str(GRID_BBOX))
    X = {n: i for i, n in enumerate(nx)}
    ox, oy = round((west - mx["west"]) / px), round((mx["north"] - north) / px)

    def inside_share(i):
        y, x = divmod(i, width)
        j = (y + oy) * mx["width"] + (x + ox)
        shares = [num(a) / num(b) for a, b in ((built[i], bx[X["built_surface"]][j]),
                                               (pop[i], bx[X["population"]][j])) if num(b) > 0]
        return max(shares) if shares else None

    # 1 declared residents
    declared = sum(f["properties"]["residents"] for f in feats)
    check("declared residents", declared == POPULATION_2025,
          f"{declared:,} in {len(feats)} districts, target {POPULATION_2025:,}")
    negative = [f["id"] for f in feats if f["properties"]["residents"] < 0]
    check("no negative residents", not negative, f"{len(negative)} districts below 0")

    # 2 geometry back to cells
    owner = {}
    bad_shape, bad_count, shared = [], [], []
    vertices = 0
    margin = float("inf")  # smallest distance from a polygon edge to a cell line, degrees
    for f in feats:
        g = f["geometry"]
        polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        cells = set()
        for poly in polys:
            vertices += sum(len(r) for r in poly)
            ring = poly[0]
            lons, lats = sorted({p[0] for p in ring}), sorted({p[1] for p in ring})
            if len(poly) != 1 or len(ring) != 5 or ring[0] != ring[-1] or len(lons) != 2 or len(lats) != 2:
                bad_shape.append(f["id"])
                continue
            fx0, fx1 = (lons[0] - west) / px, (lons[1] - west) / px
            fy0, fy1 = (north - lats[1]) / px, (north - lats[0]) / px
            x0, x1 = math.floor(fx0), math.ceil(fx1) - 1
            y0, y1 = math.floor(fy0), math.ceil(fy1) - 1
            margin = min(margin, fx0 - x0, x1 + 1 - fx1, fy0 - y0, y1 + 1 - fy1)
            for y in range(y0, y1 + 1):
                for x in range(x0, x1 + 1):
                    if not (0 <= x < width and 0 <= y < height):
                        bad_shape.append(f["id"])
                        continue
                    cells.add(y * width + x)
        for i in cells:
            if i in owner:
                shared.append((f["id"], owner[i]))
            owner[i] = f["id"]
        if len(cells) != f["properties"]["cells"]:
            bad_count.append((f["id"], len(cells), f["properties"]["cells"]))
    check("rectangles on the grid", not bad_shape, f"{len(set(bad_shape))} districts with other shapes")
    check("no cell in two districts", not shared, f"{len(shared)} shared cells, {len(owner):,} cells in all")
    check("cell counts as declared", not bad_count,
          f"{len(bad_count)} districts differ {bad_count[:3] if bad_count else ''}".strip())
    metres = margin * px * 110574
    check("polygons stay inside their cells", margin > 0,
          f"smallest gap to a cell line {metres:.3f} m")

    # 3 every covered cell is safe
    outside = [i for i in owner if math.isnan(pop[i])]
    in_zone = {h: [i for i in owner if num(bands[A[h]][i]) > 0] for h in counted}
    nan_zone = {h: [i for i in owner if math.isnan(bands[A[h]][i])] for h in counted}
    edge = [i for i in owner if (inside_share(i) or 1.0) < PARTIAL_BELOW]
    check("cells inside the boundary", not outside, f"{len(outside)} cells outside")
    for h in counted:
        hit = sorted({owner[i] for i in in_zone[h]})
        check(f"zone band 0: {h.split(':')[0]}", not hit,
              f"{len(in_zone[h])} cells in {len(hit)} districts {hit[:5] if hit else ''}".strip())
    for h in counted:
        if nan_zone[h]:
            ds = sorted({owner[i] for i in nan_zone[h]})
            print(f"NOTE  no value in {h.split(':')[0]}: {len(nan_zone[h])} district cells in "
                  f"{len(ds)} districts {ds}")
    if nan_zone.get("liquefaction:in_zone") and "quake_pga" in A:
        pga = [bands[A["quake_pga"]][i] for i in nan_zone["liquefaction:in_zone"]]
        known = [v for v in pga if not math.isnan(v)]
        check("shaking below 0.1 g where liquefaction has no value",
              len(known) == len(pga) and max(known) < 0.1,
              f"{len(known)} of {len(pga)} cells with a shaking value, highest {max(known):.3f} g")
    check("no edge cells", not edge, f"{len(edge)} cells with inside share below {PARTIAL_BELOW}")
    pop_in = sum(num(pop[i]) for i in owner)
    print(f"INFO  today's residents on district cells: {pop_in:,.0f}; "
          f"district area {sum(f['properties']['area_m2'] for f in feats) / 1e6:.2f} km2")

    # 4 finer grid for river and coast
    n5, b5, m5 = read_grid(str(GRID_50))
    F = {n: i for i, n in enumerate(n5)}
    w5, p5 = m5["width"], m5["pixel_deg"]
    fine_hits = {}
    for h in FINE_BANDS:
        band = b5[F[h]]
        hits = set()
        for k, v in enumerate(band):
            if num(v) > 0:
                y, x = divmod(k, w5)
                lon, lat = m5["west"] + (x + 0.5) * p5, m5["north"] - (y + 0.5) * p5
                i = math.floor((north - lat) / px) * width + math.floor((lon - west) / px)
                if i in owner:
                    hits.add(owner[i])
        fine_hits[h] = sorted(hits)
        check(f"50 m grid, {h.split(':')[0]}", not hits,
              f"{len(hits)} districts hold a 50 m zone cell {sorted(hits)[:5] if hits else ''}".strip())

    # 5 plan_meta against the files
    moved_sum = sum(r["residents"] for r in moves)
    pairs = [
        ("districts", meta.get("districts"), len(feats)),
        ("population_declared", meta.get("population_declared"), declared),
        ("district_vertices_total", meta.get("district_vertices_total"), vertices),
        ("freed_features", meta.get("freed_features"), len(freed["features"])),
        ("freed_area_m2", meta.get("freed_area_m2"),
         sum(f["properties"]["area_m2"] for f in freed["features"])),
        ("version", meta.get("version"), districts.get("plan", {}).get("version")),
        ("max_district_density_per_ha", meta.get("max_district_density_per_ha"),
         max(f["properties"]["density_per_ha"] for f in feats)),
    ]
    wrong = [(k, a, b) for k, a, b in pairs if a != b]
    check("plan_meta matches the files", not wrong, f"{len(pairs) - len(wrong)} of {len(pairs)} fields equal"
          + (f", differing {wrong}" if wrong else ""))
    gap = abs(moved_sum - meta.get("residents_moved", 0))
    check("moves add up", gap <= len(moves) / 2 + 1,
          f"moves.json {moved_sum:,} in {len(moves)} flows, plan_meta {meta.get('residents_moved'):,} "
          f"(rounding per flow)")
    moved_in = sum(f["properties"]["residents_moved_in"] for f in feats)
    check("move-ins add up", abs(moved_in - meta.get("residents_moved", 0)) <= len(feats),
          f"districts take {moved_in:,}")
    freed_cells = set()
    for f in freed["features"]:
        for poly in f["geometry"]["coordinates"]:
            ring = poly[0]
            lons, lats = sorted({p[0] for p in ring}), sorted({p[1] for p in ring})
            for y in range(math.floor((north - lats[1]) / px), math.ceil((north - lats[0]) / px)):
                for x in range(math.floor((lons[0] - west) / px), math.ceil((lons[1] - west) / px)):
                    freed_cells.add(y * width + x)
    both = freed_cells & set(owner)
    check("freed land and housing apart", not both,
          f"{len(both)} cells in both, {len(freed_cells):,} freed cells")

    # 6 receipts against the call log
    with_receipt = [f for f in feats if f["properties"].get("receipt")]
    verified = [f for f in feats if f["properties"].get("verified") is True]
    saves, reads = {}, {}
    for line in LOG.open(encoding="utf-8"):
        e = json.loads(line)
        r = e.get("response")
        r = json.loads(r) if isinstance(r, str) else r
        if not isinstance(r, dict) or not r.get("ok"):
            continue
        if e.get("tool") == "save_shapes":
            saves[(r.get("payload") or {}).get("ref")] = e
        elif e.get("tool") == "read_sites":
            reads[e.get("call_id")] = (e, r)
    unbacked, wrong, gaps, refs, versions = [], [], [], set(), set()
    for f in with_receipt:
        fid, pr = f["id"], f["properties"]
        e, r = reads.get(pr["receipt"], (None, None))
        site = {x["id"]: x for x in r["payload"]["sites"]}.get(fid) if r else None
        if site is None:
            unbacked.append(fid)
            continue
        refs.add(e["args"].get("sites_ref"))
        versions.add(r.get("data_version"))
        ex = site["exposure"]
        ok = not site.get("outside_boundary")
        for h in FOUR:
            x = ex.get(h) or {}
            ok = ok and x.get("modelled") is True and x.get("zone_share") == 0 \
                and x.get("residents_in_zone") == 0 and x.get("built_m2_in_zone") == 0
        lq, pga = ex.get("liquefaction") or {}, ex.get("quake_pga") or {}
        if lq.get("modelled"):
            ok = ok and lq.get("zone_share") == 0 and lq.get("residents_in_zone") == 0
        else:  # no susceptibility value: the zone also needs shaking of 0.1 g or more
            gaps.append(fid)
            ok = ok and pga.get("modelled") is True and pga.get("zone_share") == 0
        ok = ok and site.get("residents") == pr["residents"] and site.get("built_m2") == pr["built_m2"]
        if not ok:
            wrong.append(fid)
    line = (f"{len(with_receipt)} of {len(feats)} districts with a receipt, {len(verified)} marked verified, "
            f"{len(unbacked)} receipts not in the call log, {len(wrong)} receipts that do not show what the "
            f"plan claims")
    complete = len(with_receipt) == len(feats) == len(verified)
    marked_without = [f["id"] for f in verified if not f["properties"].get("receipt")]
    if "--require-receipts" in argv:
        check("receipts", complete and not unbacked and not wrong and not marked_without, line)
    else:
        check("receipts consistent", not unbacked and not wrong and not marked_without, line)
    if with_receipt:
        print(f"INFO  receipts: shapes ref {sorted(x for x in refs if x)}, data version {sorted(versions)}; "
              f"liquefaction without a value, shaking zone share 0 instead: {len(gaps)} districts {sorted(gaps)}")
    for ref in sorted(x for x in refs if x):
        chain, cur = [], ref
        while cur and cur in saves:
            chain.insert(0, saves[cur])
            cur = saves[cur]["args"].get("append_to")
        sent = [x for e in chain for x in e["args"]["features"]]
        same = ([x["id"] for x in sent] == [f["id"] for f in feats]
                and all(x["geometry"] == f["geometry"]
                        and x["properties"].get("residents") == f["properties"]["residents"]
                        and x["properties"].get("built_m2") == f["properties"]["built_m2"]
                        for x, f in zip(sent, feats)))
        check(f"saved shapes {ref} equal the plan file", same,
              f"{len(sent)} features in save_shapes calls {[e['call_id'] for e in chain]}")

    # 7 limits of the data
    lat_mid = math.radians(north - height * px / 2)
    kx, ky = px * 111320 * math.cos(lat_mid), px * 110574  # metres per cell, as in build_plan.py

    def block_m(a, b):
        (ax, ay), (bx_, by) = map(int, a.split("-")), map(int, b.split("-"))
        return math.hypot((ax - bx_) * BLOCK * kx, (ay - by) * BLOCK * ky)

    far = [r for r in moves if block_m(r["from_block"], r["to_block"]) >= FAR_M]
    by_nearest = meta["long_moves"]["residents_by_distance_to_nearest_receiving_cell_m"]
    liq = bands[A["liquefaction:in_zone"]]
    no_value = [i for i in range(width * height) if not math.isnan(pop[i]) and math.isnan(liq[i])]
    from_files = {
        "liquefaction_no_value": {
            "cells": len(no_value),
            "housing_cells_after_plan": sum(1 for i in no_value if i in owner),
            "residents_today": round(sum(num(pop[i]) for i in no_value)),
        },
        "long_moves": {
            "residents_moving_10km_or_more": sum(r["residents"] for r in far),
            "flows_10km_or_more": len(far),
            "residents_with_nearest_receiving_cell_10km_or_more":
                by_nearest["10000-15000"] + by_nearest["15000+"],
        },
    }
    if "--write-limits" in argv:
        got, rebuilt = builder_cells()

        def core(f):
            return f["id"], f["geometry"], f["properties"]["residents"], f["properties"]["built_m2"]
        same_plan = [core(f) for f in rebuilt["features"]] == [core(f) for f in feats]
        check("a fresh build equals the districts", same_plan,
              "ids, geometry, residents and built_m2 of backend/twin_api/plan/build.py against plan/districts.geojson")
        staying = sum(num(pop[i]) for i in no_value if i in got["stay"])
        moving_in = sum(got["moved_in"].get(i, 0.0) for i in no_value)
        shaking = [bands[A["quake_pga"]][i] for i in no_value if i in owner]
        out = {
            "plan_version": meta.get("version"),
            "written_by": "uv run python -m twin_api.plan.check (from backend/) --write-limits",
            "inputs": [str(GRID_A.relative_to(ROOT)), "plan/districts.geojson", "plan/moves.json",
                       "plan/plan_meta.json", "backend/twin_api/plan/build.py"],
            "liquefaction_no_value": {
                "definition": (
                    "Cells of the 100 m grid inside the city boundary where the band liquefaction:in_zone "
                    "of export_grid 6b9539797ece4388 has no value. residents_today is the population band "
                    "summed over these cells. residents_after_plan is what backend/twin_api/plan/build.py places on "
                    "these cells, residents who stay plus residents who move in, summed per cell before "
                    "the rounding to whole residents per district. housing_cells_after_plan counts those "
                    "of these cells that lie in a housing district."),
                **from_files["liquefaction_no_value"],
                "residents_after_plan": round(staying + moving_in),
                "residents_after_plan_staying": round(staying),
                "residents_after_plan_moved_in": round(moving_in),
                "highest_quake_pga_g_on_housing_cells": round(max(shaking), 3),
            },
            "long_moves": {
                "definition": (
                    "residents_moving_10km_or_more adds the residents of the flows in plan/moves.json whose "
                    "source block and target block have centres 10,000 m or more apart. A block is 10 x 10 "
                    "cells of the 100 m grid; metres per cell as in backend/twin_api/plan/build.py. It counts by "
                    "where residents move to. residents_with_nearest_receiving_cell_10km_or_more is a "
                    "different count: residents of source cells whose nearest receiving cell is 10,000 m "
                    "or more away, the bands 10000-15000 and 15000+ of long_moves in plan/plan_meta.json. "
                    "It counts by where the nearest eligible cell lies, not by where residents move to."),
                **from_files["long_moves"],
            },
        }
        if same_plan:
            LIMITS.write_text(json.dumps(out, indent=1) + "\n")
            print(f"INFO  limits written to {LIMITS.relative_to(ROOT)}")
    if LIMITS.exists():
        on_file = json.loads(LIMITS.read_text())
        differ = [(sec, k, on_file.get(sec, {}).get(k), v)
                  for sec, vals in from_files.items() for k, v in vals.items()
                  if on_file.get(sec, {}).get(k) != v]
        lv, lm = on_file["liquefaction_no_value"], on_file["long_moves"]
        check("limits file matches the plan files", not differ and on_file.get("plan_version") == meta.get("version"),
              f"residents on cells without a liquefaction value {lv['residents_today']:,} today and "
              f"{lv['residents_after_plan']:,} after the plan; {lm['residents_moving_10km_or_more']:,} residents "
              f"move 10 km or more" + (f"; differing {differ}" if differ else ""))

    print(f"{'ALL CHECKS PASS' if all(results) else 'CHECKS FAILED'}: "
          f"{sum(results)} of {len(results)}")
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
