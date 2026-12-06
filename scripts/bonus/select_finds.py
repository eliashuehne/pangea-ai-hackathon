#!/usr/bin/env python3
"""Pick the finds for the jury and attach the toolkit's zone receipts.

  prepare   rank the candidates from find_objects.py, keep the sure ones and
            spread them over classes, zones and the city (no two finds closer
            than 400 m); writes cache/selection.json and the evidence points
            for read_sites (cache/sites_points.json).
  attach    read the read_sites answers from data/calllog.jsonl (call ids as
            arguments), keep only finds whose evidence point the toolkit puts
            inside the claimed zone, and write finds.geojson and finds.csv.
  shapes    write the jury finds' outlines for save_shapes.
All files live in data/bonus/<city>/. Usage: select_finds.py [--city X] <cmd>

Ranking: mean model confidence first, then agreement with the independent map
labels, then size; building sites rank by size, because a juror judges them
by how much ground visibly changed. Each class has its own floor for
confidence and size (see
RULES): buildings must be compact blocks or large buildings (0.4 to 2 ha;
bigger patches are neighbourhoods and count as liveable areas), parks at
least 0.8 ha. Finds stay at least 400 m apart, finds of one class 800 m.
The first ten (F01 to F10) follow quotas (three each for buildings, parks
and liveable areas, one building site; a class without enough sure
candidates hands its place on); ten more (R01 to R10) follow by rank. After
an independent check on 25 cm aerial photos, `attach` drops every find the
photo does not confirm (section aerial_check of the vetting file). The rest
all count the same: PangeAI draws ten finds at random from everything the
model reports in the zones (Discord, 2026-12-05), so every listed find has
to hold. The ids stay as first given, so cards, photos and receipts match.

Visual check: scripts/bonus/cities/<city>.vetting.json lists candidates a
person looked at and rejected, each with the reason (for example a red sports
court the model took for a roof). They are skipped and reported, never hidden.
"""
from __future__ import annotations

import argparse
import csv
import json
import math

import config

LOG = config.LOG
CACHE = OUT_GEOJSON = OUT_CSV = None  # set in main() for the chosen city

QUOTA = {"park": 3, "building": 3, "liveable_area": 3, "building_site": 1}
RULES = {  # min mean confidence, min and max area (ha), min depth of evidence point (px)
    "park": {"conf": 0.95, "ha": (0.8, 1e9), "depth": 2.0},
    "building": {"conf": 0.93, "ha": (0.4, 2.0), "depth": 2.0},
    "liveable_area": {"conf": 0.95, "ha": (1.0, 1e9), "depth": 2.0},
    "building_site": {"conf": 0.8, "ha": (0.4, 1e9), "depth": 2.0},
}
MIN_SUPPORT = 0.5       # building sites have no map label and are exempt
MIN_DIST_M = 400
MIN_DIST_SAME_M = 800
VET_MATCH_M = 40
JURY = 10
RESERVE = 10


def dist_m(a, b) -> float:
    dx = (a[0] - b[0]) * 111_320 * math.cos(math.radians((a[1] + b[1]) / 2))
    dy = (a[1] - b[1]) * 110_950
    return math.hypot(dx, dy)


def rank_key(c):
    # A building site is judged by how much ground visibly changed, so the
    # larger site ranks first; every other class ranks by confidence.
    if c["cls"] == "building_site":
        return (-c["area_m2"], -c["confidence_mean"], 0)
    return (-c["confidence_mean"], -c["label_support"], -c["area_m2"])


def vetting(city_name: str) -> list[dict]:
    path = config.CITIES / f"{city_name}.vetting.json"
    return json.loads(path.read_text())["rejected"] if path.exists() else []


def prepare(ns) -> None:
    cands = json.loads((CACHE / "candidates.json").read_text())
    rejected = vetting(ns.city_name)
    sure, dropped = [], []
    for c in cands:
        r = RULES[c["cls"]]
        ha = c["area_m2"] / 10_000
        if not (c["confidence_mean"] >= r["conf"] and r["ha"][0] <= ha <= r["ha"][1]
                and c["depth_px"] >= r["depth"]
                and (c["label_support"] >= MIN_SUPPORT or c["cls"] == "building_site")):
            continue
        veto = next((v for v in rejected if v["cls"] == c["cls"]
                     and dist_m(v["point"], c["point"]) <= VET_MATCH_M), None)
        if veto:
            dropped.append((c, veto["reason"]))
            continue
        sure.append(c)
    sure.sort(key=rank_key)
    print(f"{len(sure)} of {len(cands)} candidates pass the rules; "
          f"{len(dropped)} more rejected at the visual check")
    for c, why in dropped:
        print(f"  rejected {c['cls']} {c['point'][1]:.5f},{c['point'][0]:.5f}: {why}")
    for cls in QUOTA:
        print(f"  {cls}: {sum(1 for c in sure if c['cls'] == cls)}")

    picked: list[dict] = []

    def far_enough(c) -> bool:
        return all(dist_m(c["point"], p["point"]) >= (MIN_DIST_SAME_M if p["cls"] == c["cls"]
                                                      else MIN_DIST_M) for p in picked)

    # Round robin over classes so the best of each class goes first.
    order = ["park", "building", "liveable_area", "building_site"]
    taken = {k: 0 for k in QUOTA}
    progress = True
    while progress and len(picked) < JURY:
        progress = False
        for cls in order:
            if taken[cls] >= QUOTA[cls] or len(picked) >= JURY:
                continue
            zones_seen = {z for p in picked for z in p["zones"]}
            pool = [c for c in sure if c["cls"] == cls and c not in picked and far_enough(c)]
            if not pool:
                continue
            best = pool[0]
            # Prefer a zone not shown yet when it costs at most 0.02 confidence.
            for c in pool[1:]:
                if best["confidence_mean"] - c["confidence_mean"] > 0.02:
                    break
                if not set(c["zones"]) <= zones_seen and set(best["zones"]) <= zones_seen:
                    best = c
                    break
            picked.append(best)
            taken[cls] += 1
            progress = True
    for c in sure:                      # fill free places with the best rest
        if len(picked) >= JURY:
            break
        if c not in picked and far_enough(c):
            picked.append(c)
    reserve = []
    for c in sure:
        if len(reserve) >= RESERVE:
            break
        if c not in picked and all(dist_m(c["point"], p["point"]) >= MIN_DIST_M for p in picked) \
                and all(dist_m(c["point"], r["point"]) >= MIN_DIST_M for r in reserve):
            reserve.append(c)

    for i, c in enumerate(picked, 1):
        c["id"] = f"F{i:02d}"
    for i, c in enumerate(reserve, 1):
        c["id"] = f"R{i:02d}"
    sel = picked + reserve
    (CACHE / "selection.json").write_text(json.dumps(sel, indent=1))
    sites = [{"id": c["id"], "geometry": {"type": "Point", "coordinates": c["point"]},
              "properties": {"class": c["cls"], "confidence": c["confidence_mean"]}}
             for c in sel]
    (CACHE / "sites_points.json").write_text(json.dumps(sites))
    for c in sel:
        print(f"{c['id']} {c['cls']:<14} conf {c['confidence_mean']:.3f} support {c['label_support']:.2f} "
              f"{c['area_m2'] / 1e4:6.2f} ha zones {','.join(c['zones']):<24} "
              f"pt {c['point'][1]:.5f},{c['point'][0]:.5f}")


def toolkit_answers(call_ids: list[str]) -> list[tuple[list[float], dict]]:
    """(evidence point, site answer) of every point site in the given read_sites calls.

    Matching is by the point sent with the call, not by the site label, so a
    find keeps its receipt when the finds are numbered anew.
    """
    out = []
    with open(LOG, encoding="utf-8") as fh:
        for line in fh:
            e = json.loads(line)
            if e.get("call_id") in call_ids and e.get("tool") == "read_sites":
                pts = {str(x["id"]): x["geometry"]["coordinates"] for x in (e["args"].get("sites") or [])
                       if x["geometry"]["type"] == "Point"}
                for site in e["response"]["payload"]["sites"]:
                    if str(site["id"]) in pts:
                        site["_call_id"] = e["call_id"]
                        out.append((pts[str(site["id"])], site))
    return out


def attach(ns) -> None:
    sel = json.loads((CACHE / "selection.json").read_text())
    answers = toolkit_answers(ns.call_ids)
    vet_path = config.CITIES / f"{ns.city_name}.vetting.json"
    dropped = json.loads(vet_path.read_text()).get("aerial_check", {}).get("dropped", []) if vet_path.exists() else []
    feats, rows = [], []
    for c in sel:
        drop = next((d for d in dropped if dist_m(d["point"], c["point"]) <= 1), None)
        if drop:
            print(f"{c['id']}: not counted after the aerial check ({drop['reason']})")
            continue
        a = next((site for pt, site in reversed(answers) if dist_m(pt, c["point"]) <= 1), None)
        if not a:
            print(f"{c['id']}: no read_sites answer, dropped")
            continue
        exp = a.get("exposure") or {}
        confirmed = [z for z in c["zones"] if (exp.get(z) or {}).get("zone_share") == 1]
        toolkit_zones = [z for z in config.COUNTED if (exp.get(z) or {}).get("zone_share") == 1]
        vals = a.get("values") or {}
        depth = (vals.get("flood_river") or {}).get("value")
        coast = (vals.get("flood_coast") or {}).get("value")
        wf = (vals.get("wildfire") or {}).get("shares")
        if not confirmed:
            print(f"{c['id']}: toolkit does not confirm {c['zones']} at the point, dropped")
            continue
        props = {
            "id": c["id"], "cls": c["cls"], "counted": True,
            "lat": c["point"][1], "lon": c["point"][0],
            "confidence_mean": c["confidence_mean"], "confidence_min": c["confidence_min"],
            "area_m2": c["area_m2"], "label_support": c["label_support"],
            "zones": confirmed, "toolkit_zones_at_point": toolkit_zones, "point": c["point"],
            "river_depth_m_at_point": None if depth is None else round(depth, 2),
            "coast_depth_m_at_point": None if coast is None else round(coast, 2),
            "wildfire_classes_at_point": sorted(k for k, v in (wf or {}).items() if v),
            "outside_boundary": a.get("outside_boundary"),
            "read_sites_call_id": a["_call_id"],
            "bbox_rc": c["bbox_rc"],
        }
        feats.append({"type": "Feature", "geometry": c["geometry"], "properties": props})
        rows.append({k: (json.dumps(v) if isinstance(v, (list, dict)) else v)
                     for k, v in props.items() if k != "bbox_rc"})
        print(f"{c['id']} {c['cls']:<14} confirmed {confirmed} depth {depth} coast {coast}")
    OUT_GEOJSON.write_text(json.dumps({"type": "FeatureCollection", "features": feats}, indent=1))
    with open(OUT_CSV, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {len(feats)} finds to {OUT_GEOJSON.relative_to(config.ROOT)} and "
          f"{OUT_CSV.relative_to(config.ROOT)}")


def shapes(_ns) -> None:
    """Write the jury finds' outlines as save_shapes features (<= 2,000 vertices)."""
    from shapely.geometry import mapping, shape
    finds = json.loads(OUT_GEOJSON.read_text())["features"]
    jury = [f for f in finds if f["properties"].get("counted", True)]
    tol = 0.00002
    while True:
        feats = []
        for f in jury:
            g = shape(f["geometry"]).simplify(tol, preserve_topology=True)
            p = f["properties"]
            feats.append({"id": p["id"], "type": "Feature", "geometry": mapping(g),
                          "properties": {"class": p["cls"], "confidence": p["confidence_mean"],
                                         "zones": ",".join(p["zones"]),
                                         "note": "bonus model find, outline from the 10 m map"}})
        n = sum(len(json.dumps(x["geometry"]["coordinates"]).split("],")) for x in feats)
        if n <= 1800:
            break
        tol *= 1.5
    out = CACHE / "save_shapes_jury.json"
    out.write_text(json.dumps(feats))
    print(f"wrote {len(feats)} outlines, about {n} vertices, tolerance {tol:.6f} deg -> {out}")


def main() -> None:
    global CACHE, OUT_GEOJSON, OUT_CSV
    ap = config.city_arg(argparse.ArgumentParser())
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("prepare")
    a = sub.add_parser("attach")
    a.add_argument("call_ids", nargs="+")
    sub.add_parser("shapes")
    ns = ap.parse_args()
    city = config.load(ns.city)
    ns.city_name = city.name
    CACHE, OUT_GEOJSON, OUT_CSV = city.cache, city.out / "finds.geojson", city.out / "finds.csv"
    {"prepare": prepare, "attach": attach, "shapes": shapes}[ns.cmd](ns)


if __name__ == "__main__":
    main()
