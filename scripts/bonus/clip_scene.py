#!/usr/bin/env python3
"""Clip the Sentinel-2 true-colour scenes from find_scenes to the city.

Main scene (scene_call in the city file): only the window over the city's
100 m grid (plus 300 m) is read from the cloud-optimised GeoTIFF on Earth
Search and written unchanged, in the scene's own UTM pixels, without
resampling. The model is trained and run on this file.

Before scene (before_call, optional, run with --before): an earlier scene,
warped (cubic) onto the pixel grid of the main clip. It feeds the
building-site rule and the before view of the evidence cards.

The scene links are read from the logged find_scenes answers, not typed in.

Usage: python scripts/bonus/clip_scene.py [--city valencia] [--before]
Writes data/bonus/<city>/s2_<date>_tci.tif.
"""
from __future__ import annotations

import argparse
import os

import numpy as np
import rasterio
from rasterio.warp import Resampling, reproject, transform_bounds
from rasterio.windows import Window, from_bounds

import config

MARGIN_M = 300
os.environ.setdefault("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")
os.environ.setdefault("CPL_VSIL_CURL_ALLOWED_EXTENSIONS", ".tif")


def profile_for(src, width, height, transform) -> dict:
    profile = src.profile.copy()
    profile.update(driver="GTiff", width=width, height=height, transform=transform,
                   compress="deflate", predictor=2, tiled=True, blockxsize=512, blockysize=512)
    profile.pop("photometric", None)
    return profile


def clip_main(city: config.City) -> None:
    sc = city.scene("main")
    out = city.scene_path("main")
    with rasterio.open(city.grid100) as grid:
        bounds_ll = grid.bounds
        if city.clip_to == "populated":
            names = list(grid.descriptions)
            pop = grid.read(names.index("population") + 1, masked=True).filled(0)
            rows, cols = np.nonzero(pop > 0)
            west, north = grid.xy(rows.min(), cols.min(), offset="ul")
            east, south = grid.xy(rows.max(), cols.max(), offset="lr")
            bounds_ll = (west, south, east, north)
            print(f"clip to populated cells: {[round(v, 4) for v in bounds_ll]}")
    with rasterio.open("/vsicurl/" + sc["href"]) as src:
        west, south, east, north = transform_bounds("EPSG:4326", src.crs, *bounds_ll)
        win = from_bounds(west - MARGIN_M, south - MARGIN_M, east + MARGIN_M, north + MARGIN_M,
                          src.transform)
        # Snap the window to whole source pixels so nothing is resampled.
        win = Window(int(win.col_off), int(win.row_off),
                     int(round(win.width)) + 1, int(round(win.height)) + 1)
        win = win.intersection(Window(0, 0, src.width, src.height))
        data = src.read(window=win)
        profile = profile_for(src, int(win.width), int(win.height), src.window_transform(win))
        with rasterio.open(out, "w", photometric="RGB", **profile) as dst:
            dst.write(data)
            dst.update_tags(source=sc["href"], find_scenes_call_id=sc["call_id"],
                            scene_date=sc["date"])
    empty = (data == 0).all(axis=0).mean()
    print(f"wrote {out.relative_to(config.ROOT)}: {data.shape[2]} x {data.shape[1]} px, "
          f"crs {profile['crs']}, {empty:.1%} without data")
    if empty > 0.02:
        print("warning: the scene does not cover the whole city; pick another period or point")


def clip_before(city: config.City) -> None:
    sc = city.scene("before")
    out = city.scene_path("before")
    with rasterio.open(city.scene_path("main")) as ref:
        h, w, tr, crs = ref.height, ref.width, ref.transform, ref.crs
        ref_profile = ref.profile.copy()
    data_out = np.zeros((3, h, w), np.uint8)
    with rasterio.open("/vsicurl/" + sc["href"]) as src:
        bounds = transform_bounds(crs, src.crs, *rasterio.transform.array_bounds(h, w, tr))
        win = from_bounds(*bounds, src.transform).round_offsets().round_lengths()
        win = Window(win.col_off - 4, win.row_off - 4, win.width + 8, win.height + 8)
        win = win.intersection(Window(0, 0, src.width, src.height))
        data = src.read(window=win)
        for b in range(3):
            reproject(data[b], data_out[b], src_transform=src.window_transform(win), src_crs=src.crs,
                      src_nodata=0, dst_transform=tr, dst_crs=crs, dst_nodata=0,
                      resampling=Resampling.cubic)
    ref_profile.update(compress="deflate", predictor=2)
    ref_profile.pop("photometric", None)
    with rasterio.open(out, "w", photometric="RGB", **ref_profile) as dst:
        dst.write(data_out)
        dst.update_tags(source=sc["href"], find_scenes_call_id=sc["call_id"], scene_date=sc["date"],
                        note=f"warped (cubic) onto the grid of {city.scene_path('main').name}")
    print(f"wrote {out.relative_to(config.ROOT)}: "
          f"{(data_out == 0).all(axis=0).mean():.1%} without data")


def main() -> None:
    ap = config.city_arg(argparse.ArgumentParser())
    ap.add_argument("--before", action="store_true", help="clip the earlier comparison scene")
    ns = ap.parse_args()
    city = config.load(ns.city)
    clip_before(city) if ns.before else clip_main(city)


if __name__ == "__main__":
    main()
