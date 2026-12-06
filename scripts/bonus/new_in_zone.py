#!/usr/bin/env python3
"""New in the zone: structures built in a hazard zone that no map shows yet.

Uses the time series of find_scenes scenes in the city file (series_calls,
oldest first; for Valencia from 2024-09-26, a month before the flood of
29 October 2024, to 2026-11-27). A patch is reported when

  - the model's out-of-fold map calls it built today (p(building) + p(paved)
    >= 0.6 on the model's scene),
  - its colour changed strongly against the first scene, both on the model's
    scene and on the latest scene (top 3 % of change in the city, after
    matching every scene to the model scene's colour distribution), so the
    change is real and still there,
  - the change came as a step: the scenes before the change look like the
    first scene and the last two scenes look like each other (this drops
    container yards, car parks and fields, which change back and forth),
  - Overture (release 2026-11-18.0, which merges OpenStreetMap and other
    building sources) has no footprint on at least 90 % of it,
  - at least 90 % of it lies in one counted zone and it covers at least 0.2 ha.

The first scene in which the patch differs from the first scene dates the
start of the work. Overture is used only to tell whether a find is new to the
maps; it is not an input of the detection.

Output: data/bonus/<city>/cache/new_candidates.json
Usage: python scripts/bonus/new_in_zone.py [--city valencia]
"""
from __future__ import annotations

import argparse
import json
import warnings

import numpy as np
import rasterio
from pyproj import Transformer
from rasterio.features import shapes
from scipy import ndimage as ndi
from shapely.geometry import mapping, shape
from shapely.ops import transform as shp_transform, unary_union

import config
from features import match_histogram

warnings.filterwarnings("ignore", category=DeprecationWarning)

CLASSES = ["building", "paved", "trees", "grass", "crops", "bare", "water", "wetland"]
MIN_PX = 20
ZONE_SHARE_MIN = 0.9
NOT_IN_MAP_MIN = 0.9


def smooth(a: np.ndarray) -> np.ndarray:
    return ndi.uniform_filter(a, (1, 3, 3))


def distance(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return np.sqrt(((a - b) ** 2).sum(axis=0))


def main() -> None:
    ns = config.city_arg(argparse.ArgumentParser()).parse_args()
    city = config.load(ns.city)
    series = city.series()
    if len(series) < 3:
        raise SystemExit("need at least three scenes in series_calls")
    with rasterio.open(city.scene_path("main")) as src:
        ref = src.read().astype(np.float32)
        tr, crs = src.transform, src.crs
    p1 = np.load(city.cache / "stage1_proba.npy").astype(np.float32)
    lab = dict(np.load(city.cache / "labels_10m.npz"))
    inside = lab["in_boundary"] > 0

    imgs, clear = [], []
    for sc in series:
        with rasterio.open(sc["tci"]) as src:
            imgs.append(smooth(match_histogram(src.read().astype(np.float32), ref)))
        with rasterio.open(sc["clouds"]) as src:
            clear.append(src.read(1) == 0)
    first, last = imgs[0], imgs[-1]
    main_idx = [s["call_id"] for s in series].index(city.scene_call)
    to_first = np.stack([distance(im, first) for im in imgs])        # (T, H, W)
    last_pair = distance(imgs[-1], imgs[-2])
    all_clear = np.logical_and.reduce(clear)

    thr = np.percentile(to_first[main_idx][inside], 97)
    thr_last = np.percentile(to_first[-1][inside], 97)
    built_now = (p1[CLASSES.index("building")] + p1[CLASSES.index("paved")]) >= 0.6
    mask = (inside & all_clear & built_now & (to_first[main_idx] >= thr)
            & (to_first[-1] >= thr_last))
    zones = {k[5:]: np.nan_to_num(v) >= 0.5 for k, v in lab.items() if k.startswith("zone_")}
    mask = ndi.binary_opening(mask, iterations=1)
    comps, n = ndi.label(mask, structure=np.ones((3, 3)))
    ids, counts = np.unique(comps[comps > 0], return_counts=True)
    keep = set(ids[counts >= MIN_PX].tolist())
    objs = ndi.find_objects(comps)
    geoms: dict[int, list] = {}
    for geom, val in shapes(comps.astype(np.int32), mask=comps > 0, transform=tr):
        if int(val) in keep:
            geoms.setdefault(int(val), []).append(shape(geom))

    to_ll = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
    dates = [s["date"] for s in series]
    out = []
    for cid in sorted(keep):
        sl = objs[cid - 1]
        m = comps[sl] == cid
        zshare = {z: float(zm[sl][m].mean()) for z, zm in zones.items()}
        zones_in = [z for z, v in zshare.items() if v >= ZONE_SHARE_MIN]
        not_in_map = float((lab["building_frac"][sl][m] < 0.1).mean())
        curve = [float(np.median(t[sl][m])) for t in to_first]
        step_ok = True
        onset = next((i for i, c in enumerate(curve) if c >= thr), None)
        if onset is None or onset == 0:
            step_ok = False
        else:
            # before the change the place looks like the first scene,
            # at the end the last two scenes look like each other
            before_ok = all(c < 0.7 * thr for c in curve[1:onset]) if onset > 1 else True
            end_ok = float(np.median(last_pair[sl][m])) < 0.7 * thr
            step_ok = before_ok and end_ok
        d = ndi.distance_transform_edt(np.pad(m, 1))[1:-1, 1:-1]
        iy, ix = np.unravel_index(np.argmax(d), d.shape)
        row, col = sl[0].start + iy, sl[1].start + ix
        lon, lat = to_ll.transform(*rasterio.transform.xy(tr, row, col))
        poly = unary_union(geoms[cid]).simplify(5)
        built = p1[0][sl][m] + p1[1][sl][m]
        out.append({
            "cls": "new_in_zone", "comp": cid, "pixels": int(m.sum()), "area_m2": int(m.sum()) * 100,
            "confidence_mean": round(float(built.mean()), 4),
            "zones": zones_in, "zone_px_share": {k: round(v, 3) for k, v in zshare.items()},
            "not_in_overture_share": round(not_in_map, 3),
            "change_curve": [round(c, 1) for c in curve], "change_threshold": round(float(thr), 1),
            "first_changed": dates[onset] if onset else None,
            "last_unchanged": dates[onset - 1] if onset else None,
            "step_ok": bool(step_ok),
            "point": [round(lon, 6), round(lat, 6)], "point_rc": [int(row), int(col)],
            "depth_px": round(float(d.max()), 2),
            "bbox_rc": [sl[0].start, sl[1].start, sl[0].stop, sl[1].stop],
            "geometry": mapping(shp_transform(lambda xx, yy: to_ll.transform(xx, yy), poly)),
        })
    good = [c for c in out if c["zones"] and c["step_ok"] and c["not_in_overture_share"] >= NOT_IN_MAP_MIN]
    good.sort(key=lambda c: -c["area_m2"])
    print(f"changed and built today: {len(out)} patches >= {MIN_PX} px; "
          f"in a zone: {sum(1 for c in out if c['zones'])}; "
          f"step-like: {sum(1 for c in out if c['zones'] and c['step_ok'])}; "
          f"also missing from Overture: {len(good)}")
    for c in good:
        print(f"  {c['area_m2'] / 1e4:5.2f} ha  {','.join(c['zones']):<24} changed between "
              f"{c['last_unchanged']} and {c['first_changed']}  pt {c['point'][1]:.5f},{c['point'][0]:.5f}")
    (city.cache / "new_candidates.json").write_text(json.dumps(
        {"dates": dates, "threshold": float(thr), "candidates": good, "all": out}, indent=1))


if __name__ == "__main__":
    main()
