#!/usr/bin/env python3
"""Turn the out-of-fold probability maps into candidate finds inside zones.

A find is a connected patch of pixels the model is sure about:
  building       p(building) >= 0.85, at least 0.25 ha
  park           p(trees) + p(grass) >= 0.9, at least 0.5 ha, inside the city
                 fabric (>= 30 % built within 310 m, from the model's own map)
  building_site  new structure on ground that was bare in the earlier scene:
                 the pixel now looks built (p(building) + p(paved) >= 0.6), the
                 image changed strongly between the two scenes (top 3 % of
                 colour change in the city), the earlier pixel was light and
                 not green; at least 0.2 ha, inside the city fabric and more
                 than 150 m from open water (sea, harbour, lake). Bare ground
                 alone is mostly beach or quay, so bare-only patches are not
                 reported.
  liveable_area  p(liveable) >= 0.95 on pixels with p(building) >= 0.6
                 (homes, not the streets between them), cut to the counted
                 zones, at least 1 ha
Patches are split at necks narrower than 20 to 50 m (opening) so that one park
or block does not swallow its neighbours. A building, park or building site
counts as in a zone when at least 90 % of its pixels lie in one counted zone
(river flood, coastal flood, liquefaction, landslide, wildfire) on the toolkit
grids. The evidence point of a patch is its pixel farthest from the edge.

Every candidate also gets the share of its pixels that independent map
labels support (Overture footprints, WorldCover 2021, GHSL residents). The
model never saw those labels for its own 640 m block, so agreement is a check,
not an echo.

Output: data/bonus/<city>/cache/candidates.json (outline, evidence point,
confidence, zone shares and label agreement per candidate).

Usage: python scripts/bonus/find_objects.py [--city valencia]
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
from features import change_features

warnings.filterwarnings("ignore", category=DeprecationWarning)

CLASSES = ["building", "paved", "trees", "grass", "crops", "bare", "water", "wetland"]
RULES = {
    "building": {"min_px": 25, "thresh": 0.85, "neck": 1},
    "park": {"min_px": 50, "thresh": 0.9, "neck": 2},
    "building_site": {"min_px": 20, "thresh": 0.6, "neck": 1},
    "liveable_area": {"min_px": 100, "thresh": 0.95, "neck": 1},
}
ZONE_SHARE_MIN = 0.9
WATER_GAP_PX = 15          # 150 m
OPEN_WATER_MIN_PX = 10_000  # 1 km2


def split_necks(mask: np.ndarray, radius: int) -> np.ndarray:
    """Label mask, cutting thin connections: open, label, grow back inside mask."""
    if radius <= 0:
        return ndi.label(mask, structure=np.ones((3, 3)))[0]
    core = ndi.binary_opening(mask, structure=ndi.generate_binary_structure(2, 1),
                              iterations=radius)
    lab, _ = ndi.label(core, structure=np.ones((3, 3)))
    if lab.max() == 0:
        return lab
    dist, (iy, ix) = ndi.distance_transform_edt(lab == 0, return_indices=True)
    grown = lab[iy, ix]
    grown[~mask | (dist > radius + 1)] = 0
    return grown


def main() -> None:
    ns = config.city_arg(argparse.ArgumentParser()).parse_args()
    city = config.load(ns.city)
    with rasterio.open(city.scene_path("main")) as src:
        tr, crs = src.transform, src.crs
        rgb_now = src.read()
    p1 = np.load(city.cache / "stage1_proba.npy").astype(np.float32)
    p2 = np.load(city.cache / "stage2_proba.npy").astype(np.float32)
    lab = dict(np.load(city.cache / "labels_10m.npz"))
    inside = lab["in_boundary"] > 0
    P = {c: p1[i] for i, c in enumerate(CLASSES)}
    built = P["building"] + P["paved"]
    fabric = ndi.uniform_filter(built, 31) >= 0.3
    zones = {k[5:]: np.nan_to_num(v) >= 0.5 for k, v in lab.items() if k.startswith("zone_")}
    zones = {z: m for z, m in zones.items() if (m & inside).any()}
    print("counted zones present:", ", ".join(zones) or "none")
    any_zone = np.logical_or.reduce(list(zones.values())) if zones else np.zeros_like(inside)

    # Open water: large predicted water bodies (sea, harbour, lake, wide river).
    water = p1.argmax(axis=0) == CLASSES.index("water")
    wlab, n = ndi.label(water)
    sizes = ndi.sum(np.ones_like(wlab), wlab, index=np.arange(1, n + 1))
    open_water = np.isin(wlab, np.flatnonzero(sizes >= OPEN_WATER_MIN_PX) + 1)
    far_from_water = ndi.distance_transform_edt(~open_water) > WATER_GAP_PX

    scores = {
        "building": P["building"],
        "park": P["trees"] + P["grass"],
        "liveable_area": np.where(P["building"] >= 0.6, p2, 0.0),
    }
    extra = {"building": inside, "park": inside & fabric,
             "building_site": inside & fabric & far_from_water,
             "liveable_area": inside & any_zone}
    if city.before_call and city.scene_path("before").exists():
        with rasterio.open(city.scene_path("before")) as src:
            ch = change_features(rgb_now, src.read())
        strong = ch["change"] >= np.percentile(ch["change"][inside], 97)
        bare_before = (ch["before_g_r"] < 0.02) & (
            ch["before_light"] >= np.percentile(ch["before_light"][inside], 50))
        scores["building_site"] = np.where(strong & bare_before, built, 0.0)
    else:
        print("building_site: no earlier scene, skipped")
    support = {
        "building": lab["building_frac"] >= 0.5,
        "park": np.nan_to_num(lab["lc_tree"] + lab["lc_grass"] + lab["lc_shrub"]) >= 0.5,
        # No map labels building sites; record whether Overture already maps
        # a footprint there (finished or mapped early).
        "building_site": lab["building_frac"] >= 0.3,
        "liveable_area": (np.nan_to_num(lab["residents_per_ha"]) >= 120)
                         & (lab["building_frac"] >= 0.3),
    }

    to_ll = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
    cands = []
    for cls, rule in RULES.items():
        if cls not in scores:
            continue
        mask = (scores[cls] >= rule["thresh"]) & extra[cls]
        comps = split_necks(mask, rule["neck"])
        ids, counts = np.unique(comps[comps > 0], return_counts=True)
        keep = set(ids[counts >= rule["min_px"]].tolist())
        objs = ndi.find_objects(comps)
        geoms: dict[int, list] = {}
        for geom, val in shapes(comps.astype(np.int32), mask=comps > 0, transform=tr):
            if int(val) in keep:
                geoms.setdefault(int(val), []).append(shape(geom))
        for cid in sorted(keep):
            sl = objs[cid - 1]
            m = comps[sl] == cid
            zshare = {z: float(zm[sl][m].mean()) for z, zm in zones.items()}
            zones_in = [z for z, s in zshare.items() if s >= ZONE_SHARE_MIN]
            if not zones_in:
                continue
            d = ndi.distance_transform_edt(np.pad(m, 1))[1:-1, 1:-1]
            iy, ix = np.unravel_index(np.argmax(d), d.shape)
            row, col = sl[0].start + iy, sl[1].start + ix
            lon, lat = to_ll.transform(*rasterio.transform.xy(tr, row, col))
            poly = unary_union(geoms[cid]).simplify(5)
            poly_ll = shp_transform(lambda xx, yy: to_ll.transform(xx, yy), poly)
            s = scores[cls][sl][m]
            depth = lab["river_depth"][sl][m]
            cands.append({
                "cls": cls, "comp": cid, "pixels": int(m.sum()), "area_m2": int(m.sum()) * 100,
                "confidence_mean": round(float(s.mean()), 4),
                "confidence_min": round(float(s.min()), 4),
                "label_support": round(float(support[cls][sl][m].mean()), 3),
                "zones": zones_in, "zone_px_share": {k: round(v, 3) for k, v in zshare.items()},
                "river_depth_m": round(float(np.nanmax(depth)), 2) if np.isfinite(depth).any() else None,
                "residents_per_ha": round(float(np.nanmean(lab["residents_per_ha"][sl][m])), 1),
                "point": [round(lon, 6), round(lat, 6)], "point_rc": [int(row), int(col)],
                "depth_px": round(float(d.max()), 2),
                "bbox_rc": [sl[0].start, sl[1].start, sl[0].stop, sl[1].stop],
                "geometry": mapping(poly_ll),
            })
        n_cls = sum(1 for c in cands if c["cls"] == cls)
        print(f"{cls}: {len(keep)} patches >= {rule['min_px']} px, {n_cls} inside a zone")

    cands.sort(key=lambda c: (-c["confidence_mean"], -c["area_m2"]))
    out = city.cache / "candidates.json"
    out.write_text(json.dumps(cands, indent=1))
    print(f"wrote {len(cands)} candidates to {out.relative_to(config.ROOT)}")


if __name__ == "__main__":
    main()
