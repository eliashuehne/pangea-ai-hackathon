#!/usr/bin/env python3
"""Turn the checked "new in the zone" candidates into finds with receipts.

Reads data/bonus/<city>/cache/new_candidates.json (new_in_zone.py) and the
visual check in scripts/bonus/cities/<city>.vetting.json (section
new_in_zone: accepted candidates with the id they get and what the
time-lapse shows, rejected ones with the reason). A candidate accepted "as" a
jury find (for Valencia F04) takes that find's outline and point, so the
time-lapse card and the jury card show the same thing. Receipts are looked up
in data/calllog.jsonl by the evidence point, not by the site label.

Output: data/bonus/<city>/new_finds.geojson
Usage: python scripts/bonus/select_new.py [--city valencia]
"""
from __future__ import annotations

import argparse
import json
import math
import warnings

import numpy as np
import rasterio
from pyproj import Transformer
from rasterio.features import rasterize
from shapely.geometry import shape
from shapely.ops import transform as shp_transform

import config

warnings.filterwarnings("ignore", category=DeprecationWarning)

MATCH_M = 40


def dist_m(a, b) -> float:
    dx = (a[0] - b[0]) * 111_320 * math.cos(math.radians((a[1] + b[1]) / 2))
    dy = (a[1] - b[1]) * 110_950
    return math.hypot(dx, dy)


def receipts() -> list[tuple[list[float], str, dict]]:
    """(point, call_id, site answer) for every logged read_sites point site."""
    out = []
    with open(config.LOG, encoding="utf-8") as fh:
        for line in fh:
            e = json.loads(line)
            if e.get("tool") != "read_sites" or not isinstance(e.get("response"), dict):
                continue
            pts = {str(s["id"]): s["geometry"]["coordinates"] for s in (e["args"].get("sites") or [])
                   if s["geometry"]["type"] == "Point"}
            for s in e["response"]["payload"]["sites"]:
                if str(s["id"]) in pts:
                    out.append((pts[str(s["id"])], e["call_id"], s))
    return out


def main() -> None:
    ns = config.city_arg(argparse.ArgumentParser()).parse_args()
    city = config.load(ns.city)
    cands = json.loads((city.cache / "new_candidates.json").read_text())["candidates"]
    vet = json.loads((config.CITIES / f"{city.name}.vetting.json").read_text())["new_in_zone"]
    jury = {f["properties"]["id"]: f for f in
            json.loads((city.out / "finds.geojson").read_text())["features"]}
    recs = receipts()
    lab = dict(np.load(city.cache / "labels_10m.npz"))
    p1 = np.load(city.cache / "stage1_proba.npy").astype(np.float32)
    with rasterio.open(city.scene_path("main")) as src:
        tr, crs, h, w = src.transform, src.crs, src.height, src.width
    to_utm = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    feats = []
    for acc in vet["accepted"]:
        c = min(cands, key=lambda x: dist_m(x["point"], acc["candidate_point"]))
        if dist_m(c["point"], acc["candidate_point"]) > MATCH_M:
            raise SystemExit(f"no candidate at {acc['candidate_point']}")
        props = {k: c[k] for k in ("area_m2", "confidence_mean", "zones", "not_in_overture_share",
                                   "change_curve", "first_changed", "last_unchanged", "point",
                                   "point_rc", "bbox_rc")}
        geometry = c["geometry"]
        if acc["as"] in jury:  # same place as a jury find: show the jury find's outline
            jp = jury[acc["as"]]["properties"]
            geometry = jury[acc["as"]]["geometry"]
            props.update({k: jp[k] for k in ("point", "bbox_rc", "area_m2")})
            props["point_rc"] = c["point_rc"]
        # Map agreement and model confidence over the outline that is shown.
        m = rasterize([(shp_transform(lambda x, y: to_utm.transform(x, y), shape(geometry)), 1)],
                      out_shape=(h, w), transform=tr, fill=0, dtype="uint8").astype(bool)
        props["not_in_overture_share"] = round(float((lab["building_frac"][m] < 0.1).mean()), 3)
        props["confidence_mean"] = round(float((p1[0] + p1[1])[m].mean()), 4)
        hit = [r for r in recs if dist_m(r[0], props["point"]) <= 1]
        if not hit:
            raise SystemExit(f"{acc['as']}: no read_sites receipt for {props['point']}")
        pt, call_id, ans = hit[-1]
        exp = ans.get("exposure") or {}
        props["zones"] = [z for z in config.COUNTED if (exp.get(z) or {}).get("zone_share") == 1]
        if not props["zones"]:
            raise SystemExit(f"{acc['as']}: the toolkit puts the point in no counted zone")
        props.update({"id": acc["as"], "cls": "new_in_zone", "counted": False, "story": acc["story"],
                      "note": acc["note"], "read_sites_call_id": call_id,
                      "outside_boundary": ans.get("outside_boundary")})
        feats.append({"type": "Feature", "geometry": geometry, "properties": props})
        print(f"{acc['as']}: {acc['story']} | zones {props['zones']} | receipt {call_id}")
    out = city.out / "new_finds.geojson"
    out.write_text(json.dumps({"type": "FeatureCollection", "features": feats,
                               "note": "Examples from the time series; not counted as finds (no "
                                       "high-resolution image after the change to check them).",
                               "rejected": vet["rejected"]}, indent=1))
    print(f"wrote {len(feats)} new-in-zone finds to {out.relative_to(config.ROOT)}; "
          f"{len(vet['rejected'])} candidates rejected at the visual check")


if __name__ == "__main__":
    main()
