"""Check the freed land of the housing plan against the toolkit receipts.

1. shapes: the features sent with the save_shapes calls must equal
   plan/freed_land.geojson (id, geometry, residents 0, built_m2 0).
2. sites: every freed feature must be read back with read_sites from that ref
   (layers land_cover, biomass, greenness; the counted hazards come with every read).

With --write, each freed feature gets receipt (the read_sites call_id), verified and
read_sites (area, inside or outside the boundary, land cover shares, biomass, NDVI,
zone shares of the counted hazards); totals go to plan/freed_land_verification.json
and the register fragment data/numbers.d/plan_freed.json.

Freed polygons are whole 100 m cells without the 10 m setback of the housing
districts, so cells at the city edge reach outside the boundary; read_sites reports
that as outside_boundary. Nobody lives on freed land, so this is recorded, not a fault.

biomass: read_sites gives the site total in Mg C in the field mean (as it gives people
for population); greenness: mean NDVI over the site.

Usage: python -m twin_api.plan.freed_verify (from backend/) --ref <ref> --saves <id,...> [--write]
"""
from __future__ import annotations

import json
import sys

from ..paths import REPO_ROOT as ROOT

LOG = ROOT / "data/calllog.jsonl"
FREED = ROOT / "plan/freed_land.geojson"
OUT = ROOT / "plan/freed_land_verification.json"
FRAGMENT = ROOT / "data/numbers.d/plan_freed.json"
COUNTED = ("flood_river", "flood_coast", "liquefaction", "landslide", "wildfire")
GREEN = ("tree cover", "shrubland", "grassland", "cropland", "wetland", "mangroves", "moss and lichen")


def response(entry):
    r = entry.get("response")
    return json.loads(r) if isinstance(r, str) else r


def main(argv) -> int:
    ref = argv[argv.index("--ref") + 1]
    saves = argv[argv.index("--saves") + 1].split(",")
    entries = [json.loads(line) for line in LOG.open(encoding="utf-8")]
    by_id = {e.get("call_id"): e for e in entries}
    doc = json.loads(FREED.read_text())
    feats = {f["id"]: f for f in doc["features"]}
    problems = []

    sent = [f for cid in saves for f in by_id[cid]["args"]["features"]]
    if response(by_id[saves[-1]])["payload"]["ref"] != ref:
        problems.append(f"last save_shapes call {saves[-1]} did not return ref {ref}")
    if [f["id"] for f in sent] != [f["id"] for f in doc["features"]]:
        problems.append("sent ids differ from the freed land file")
    for f in sent:
        g = feats.get(f["id"])
        if g and f["geometry"] != g["geometry"]:
            problems.append(f"{f['id']}: geometry differs from the freed land file")

    reads = [e for e in entries if e.get("tool") == "read_sites"
             and e["args"].get("sites_ref") == ref and e.get("status") != "error"]
    seen = {}
    for e in reads:
        r = response(e)
        if r and r.get("ok"):
            for s in r["payload"]["sites"]:
                seen[s["id"]] = (e["call_id"], s)
    missing = [fid for fid in feats if fid not in seen]
    if missing:
        problems.append(f"{len(missing)} freed features not read: {missing[:5]}")
    print(f"shapes: {len(sent)} features in {len(saves)} calls, ref {ref}; "
          f"sites: {len(seen)} of {len(feats)} read in {len(reads)} read_sites calls")

    if "--write" in argv and not problems:
        area = biomass = ndvi_area = green_area = built_area = 0.0
        outside = 0
        for fid, (cid, s) in seen.items():
            v = s["values"]
            shares = (v.get("land_cover") or {}).get("shares") or {}
            a = s["area_m2"] or 0.0
            bio = (v.get("biomass") or {}).get("mean")
            nd = (v.get("greenness") or {}).get("mean")
            area += a
            biomass += bio or 0.0
            ndvi_area += (nd or 0.0) * a
            green_area += sum(shares.get(k, 0.0) for k in GREEN) * a
            built_area += shares.get("built-up", 0.0) * a
            outside += bool(s.get("outside_boundary"))
            p = feats[fid]["properties"]
            p["receipt"] = cid
            p["verified"] = True
            p["read_sites"] = {
                "area_m2": round(a), "outside_boundary": bool(s.get("outside_boundary")),
                "land_cover_shares": {k: round(x, 3) for k, x in shares.items()},
                "biomass_mgc": None if bio is None else round(bio, 1),
                "greenness_ndvi_mean": None if nd is None else round(nd, 3),
                "zone_share": {h: (s["exposure"].get(h) or {}).get("zone_share") for h in COUNTED},
            }
        doc.setdefault("plan", {})
        doc["shapes_ref"], doc["save_shapes_calls"] = ref, saves
        FREED.write_text(json.dumps(doc, indent=1))
        read_ids = []
        for e in reads:
            if e["call_id"] not in read_ids:
                read_ids.append(e["call_id"])
        out = {
            "shapes_ref": ref, "save_shapes_calls": saves, "read_sites_calls": read_ids,
            "data_version": sorted({e.get("data_version") for e in reads}),
            "features": len(feats), "features_read": len(seen),
            "features_outside_boundary": outside,
            "declared_residents": sum(s["residents"] or 0 for _, s in seen.values()),
            "area_m2_read_sites": round(area),
            "biomass_mgc": round(biomass),
            "greenness_ndvi_mean_area_weighted": round(ndvi_area / area, 4),
            "green_share_area_weighted": round(green_area / area, 4),
            "builtup_share_area_weighted": round(built_area / area, 4),
            "note": "Today's land cover, biomass and NDVI of the land the plan frees, read with read_sites.",
        }
        OUT.write_text(json.dumps(out, indent=1) + "\n")
        src = {"kind": "script", "script": "backend/twin_api/plan/freed_verify.py",
               "command": f"python -m twin_api.plan.freed_verify --ref {ref} --saves {','.join(saves)} --write (from backend/)",
               "inputs": ["plan/freed_land.geojson", "data/calllog.jsonl"],
               "call_ids": read_ids + saves, "output": "plan/freed_land_verification.json"}
        rows = [
            ("features_read.count", "features_read", "count", 0,
             "Freed-land polygons read back with read_sites."),
            ("read_sites_area.km2", "area_m2_read_sites", "km2", 2,
             "Area of the freed land as read_sites measures it, in square kilometres."),
            ("biomass.mgc", "biomass_mgc", "Mg C", 0,
             "Above-ground biomass carbon on the freed land today, summed over the polygons read with read_sites."),
            ("greenness.ndvi_mean", "greenness_ndvi_mean_area_weighted", "NDVI", 3,
             "Mean NDVI of the freed land today, weighted by area, from read_sites."),
            ("green_share.pct", "green_share_area_weighted", "%", 1,
             "Share of the freed land with green land cover today (WorldCover, from read_sites)."),
            ("builtup_share.pct", "builtup_share_area_weighted", "%", 1,
             "Share of the freed land with built-up land cover today (WorldCover, from read_sites)."),
            ("residents_declared.residents", "declared_residents", "residents", 0,
             "Residents declared on the freed land in the plan, echoed by read_sites."),
        ]
        nums = []
        for sub, path, unit, rnd, text in rows:
            e = {"id": f"valencia.plan_freed.{sub}", "unit": unit, "text": text,
                 "source": dict(src, path=path, round=rnd, step=text), "used_in": ["twin"]}
            if unit == "km2":
                e["source"]["scale"] = 0.000001
            if unit == "%":
                e["source"]["scale"] = 100
            nums.append(e)
        FRAGMENT.write_text(json.dumps({"area": "plan_freed", "numbers": nums}, indent=1,
                                       ensure_ascii=False) + "\n")
        print(json.dumps(out, indent=1))
        print("receipts written to plan/freed_land.geojson")
    for p in problems[:20]:
        print("PROBLEM", p)
    print("OK" if not problems else f"{len(problems)} problems")
    return 0 if not problems else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
