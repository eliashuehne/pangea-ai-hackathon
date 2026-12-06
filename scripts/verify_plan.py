#!/usr/bin/env python3
"""Check the housing plan against the PangeAI receipts in data/calllog.jsonl.

1. shapes: the features sent with the save_shapes calls that built the plan
   ref must match plan/districts.geojson (id, geometry, residents, built_m2).
2. sites: every district read back with read_sites from that ref must lie
   inside the boundary, have zone_share 0 and residents_in_zone 0 for each
   counted hazard, and echo the declared residents and built_m2.

With --write, receipts go into plan/districts.geojson: receipt (the
read_sites call_id), verified, area_m2_read_sites and density on that area.

Usage: python3 -I scripts/verify_plan.py --ref <shapes ref> --saves <id,id,id> [--write]
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOG = ROOT / "data/calllog.jsonl"
DISTRICTS = ROOT / "plan/districts.geojson"
COUNTED = ("flood_river", "flood_coast", "liquefaction", "landslide", "wildfire")


def response(entry):
    r = entry.get("response")
    return json.loads(r) if isinstance(r, str) else r


def main(argv) -> int:
    ref = argv[argv.index("--ref") + 1]
    saves = argv[argv.index("--saves") + 1].split(",")
    entries = [json.loads(line) for line in LOG.open(encoding="utf-8")]
    by_id = {e.get("call_id"): e for e in entries}
    plan = json.loads(DISTRICTS.read_text())
    feats = {f["id"]: f for f in plan["features"]}
    problems = []

    sent = []
    for cid in saves:
        sent.extend(by_id[cid]["args"]["features"])
    if response(by_id[saves[-1]])["payload"]["ref"] != ref:
        problems.append(f"last save_shapes call {saves[-1]} did not return ref {ref}")
    if [f["id"] for f in sent] != [f["id"] for f in plan["features"]]:
        problems.append("sent ids differ from plan ids or order")
    for f in sent:
        g = feats.get(f["id"])
        if g is None:
            continue
        if f["geometry"] != g["geometry"]:
            problems.append(f"{f['id']}: geometry differs from plan file")
        for k in ("residents", "built_m2"):
            if f["properties"][k] != g["properties"][k]:
                problems.append(f"{f['id']}: {k} sent {f['properties'][k]} != file {g['properties'][k]}")
    print(f"shapes: {len(sent)} features sent in {len(saves)} calls, ref {ref}")

    reads = [e for e in entries if e.get("tool") == "read_sites"
             and e["args"].get("sites_ref") == ref and e.get("status") != "error"]
    seen = {}
    for e in reads:
        r = response(e)
        if not r or not r.get("ok"):
            continue
        for s in r["payload"]["sites"]:
            seen[s["id"]] = (e["call_id"], s)
    missing = [fid for fid in feats if fid not in seen]
    if missing:
        problems.append(f"{len(missing)} districts not read yet: {missing[:5]}")
    area_server = 0.0
    for fid, (cid, s) in seen.items():
        g = feats[fid]["properties"]
        if s.get("outside_boundary"):
            problems.append(f"{fid}: outside_boundary true ({cid})")
        for h in COUNTED:
            x = s["exposure"].get(h) or {}
            if not x.get("modelled", False):
                problems.append(f"{fid}: {h} not modelled ({cid})")
            if (x.get("zone_share") or 0) > 0 or (x.get("residents_in_zone") or 0) > 0:
                problems.append(f"{fid}: {h} zone_share {x.get('zone_share')} "
                                f"residents_in_zone {x.get('residents_in_zone')} ({cid})")
        if s.get("residents") != g["residents"] or s.get("built_m2") != g["built_m2"]:
            problems.append(f"{fid}: echo {s.get('residents')}/{s.get('built_m2')} != "
                            f"file {g['residents']}/{g['built_m2']}")
        area_server += s["area_m2"]
    print(f"sites: {len(seen)} of {len(feats)} districts read in {len(reads)} read_sites calls")
    if seen:
        declared = sum(s["residents"] for _, s in seen.values())
        print(f"declared residents echoed: {declared}; area by read_sites {area_server:,.0f} m2, "
              f"by plan grid {sum(feats[f]['properties']['area_m2'] for f in seen):,} m2")

    if "--write" in argv and not problems and not missing:
        for fid, (cid, s) in seen.items():
            p = feats[fid]["properties"]
            p["receipt"] = cid
            p["verified"] = True
            p["area_m2_read_sites"] = round(s["area_m2"])
            p["density_per_ha_read_sites"] = round(p["residents"] / (s["area_m2"] / 1e4), 1)
        plan["plan"]["shapes_ref"] = ref
        plan["plan"]["save_shapes_calls"] = saves
        DISTRICTS.write_text(json.dumps(plan, indent=1))
        print("receipts written to plan/districts.geojson")

    for p in problems[:40]:
        print("PROBLEM", p)
    print("OK" if not problems else f"{len(problems)} problems")
    return 0 if not problems else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
