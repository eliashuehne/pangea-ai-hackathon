#!/usr/bin/env python3
"""Put every label and zone layer on the pixel grid of the Sentinel-2 clip.

Inputs, all toolkit exports named in scripts/bonus/cities/<city>.json:
  scene clip                 data/bonus/<city>/s2_<date>_tci.tif (clip_scene.py)
  buildings_call             Overture footprints (export_features)
  landcover20_calls          WorldCover 2021 class shares and wildfire zone, 20 m
  grid50_call                river and coastal zones, river depth, 50 m
  grid100_call               residents, built surface, every hazard zone, 100 m

Zones: for each counted hazard the finest grid that carries it is used
(river and coast 50 m, wildfire 20 m, liquefaction and landslide 100 m;
the 100 m grid otherwise). A zone layer holds the share of each cell in the
zone, as the toolkit's in_zone bands do; NaN where the hazard is not modelled.

Output: data/bonus/<city>/cache/labels_10m.npz, one float32 array per layer.
Labels are only used for training and checking; the model sees the image only.
"""
from __future__ import annotations

import argparse
import json

import numpy as np
import rasterio
from pyproj import Transformer
from rasterio.features import rasterize
from rasterio.warp import Resampling, reproject

import config

SUPERSAMPLE = 5  # rasterise footprints at 2 m, then average to 10 m
LANDCOVER = {"lc_tree": "land_cover:tree cover", "lc_shrub": "land_cover:shrubland",
             "lc_grass": "land_cover:grassland", "lc_crop": "land_cover:cropland",
             "lc_built": "land_cover:built-up", "lc_bare": "land_cover:bare",
             "lc_water": "land_cover:water", "lc_wetland": "land_cover:wetland"}
# hazard -> band name in a toolkit grid
ZONE_BAND = {"flood_river": "flood_river:in_zone", "flood_coast": "flood_coast",
             "wildfire": "wildfire:in_zone", "liquefaction": "liquefaction:in_zone",
             "landslide": "landslide:in_zone"}


def bands_of(path) -> list[str]:
    with rasterio.open(path) as src:
        return list(src.descriptions)


def warp_bands(paths, wanted: dict[str, str], dst) -> dict[str, np.ndarray]:
    """Reproject named bands (nearest) from one or more GeoTIFF tiles onto dst."""
    out = {key: np.full((dst["height"], dst["width"]), np.nan, np.float32) for key in wanted}
    for path in paths:
        with rasterio.open(path) as src:
            names = list(src.descriptions)
            for key, band in wanted.items():
                if band not in names:
                    continue
                tmp = np.full((dst["height"], dst["width"]), np.nan, np.float32)
                reproject(
                    source=rasterio.band(src, names.index(band) + 1), destination=tmp,
                    src_nodata=src.nodata, dst_transform=dst["transform"], dst_crs=dst["crs"],
                    dst_nodata=np.nan, resampling=Resampling.nearest,
                )
                fill = np.isnan(out[key]) & ~np.isnan(tmp)
                out[key][fill] = tmp[fill]
    return out


def building_fraction(paths, dst) -> np.ndarray:
    to_utm = Transformer.from_crs("EPSG:4326", dst["crs"], always_xy=True)

    def ring(coords):
        xs, ys = to_utm.transform([c[0] for c in coords], [c[1] for c in coords])
        return list(zip(xs, ys))

    def project(geom):
        if geom["type"] == "Polygon":
            return {"type": "Polygon", "coordinates": [ring(r) for r in geom["coordinates"]]}
        if geom["type"] == "MultiPolygon":
            return {"type": "MultiPolygon",
                    "coordinates": [[ring(r) for r in poly] for poly in geom["coordinates"]]}
        return None

    shapes = []
    for path in paths:
        with open(path, encoding="utf-8") as fh:
            for f in json.load(fh)["features"]:
                g = project(f["geometry"])
                if g:
                    shapes.append((g, 1))
    t = dst["transform"]
    fine = rasterio.Affine(t.a / SUPERSAMPLE, t.b, t.c, t.d, t.e / SUPERSAMPLE, t.f)
    h, w = dst["height"] * SUPERSAMPLE, dst["width"] * SUPERSAMPLE
    mask = rasterize(shapes, out_shape=(h, w), transform=fine, fill=0, dtype="uint8")
    frac = mask.reshape(dst["height"], SUPERSAMPLE, dst["width"], SUPERSAMPLE).mean(axis=(1, 3))
    print(f"buildings: {len(shapes)} footprints rasterised, "
          f"{(frac >= 0.5).sum()} pixels at least half covered")
    return frac.astype(np.float32)


def cell_area_ha(src) -> np.ndarray:
    """Area of each lat-lon cell of a toolkit grid in hectares."""
    rows = np.arange(src.height)
    lat = src.transform.f + (rows + 0.5) * src.transform.e
    dx = abs(src.transform.a) * 111_320.0 * np.cos(np.radians(lat))
    dy = abs(src.transform.e) * 110_950.0
    return np.repeat((dx * dy / 10_000.0)[:, None], src.width, axis=1).astype(np.float32)


def main() -> None:
    ns = config.city_arg(argparse.ArgumentParser()).parse_args()
    city = config.load(ns.city)
    with rasterio.open(city.scene_path("main")) as img:
        dst = {"height": img.height, "width": img.width, "transform": img.transform, "crs": img.crs}

    layers: dict[str, np.ndarray] = {"building_frac": building_fraction(city.buildings, dst)}
    layers.update(warp_bands(city.landcover20, LANDCOVER, dst))

    # Zones: finest grid first, coarser grids only fill what is still empty.
    sources = [city.landcover20, [city.grid50] if city.grid50 else [], [city.grid100]]
    for hazard, band in ZONE_BAND.items():
        arr = np.full((dst["height"], dst["width"]), np.nan, np.float32)
        used = []
        for paths in sources:
            paths = [p for p in paths if band in bands_of(p)]
            if not paths:
                continue
            tmp = warp_bands(paths, {"z": band}, dst)["z"]
            fill = np.isnan(arr) & ~np.isnan(tmp)
            arr[fill] = tmp[fill]
            used.append(paths[0].name.split("_")[0])
        if used:
            layers[f"zone_{hazard}"] = arr
            print(f"zone {hazard}: from {', '.join(used)}")
    depth_src = [city.grid50] if city.grid50 and "flood_river" in bands_of(city.grid50) else [city.grid100]
    layers["river_depth"] = warp_bands(depth_src, {"d": "flood_river"}, dst)["d"]

    # Residents per hectare: the 100 m export sums people per cell, so divide
    # by each cell's area before warping.
    with rasterio.open(city.grid100) as src:
        names = list(src.descriptions)
        pop = src.read(names.index("population") + 1, masked=True)
        built = src.read(names.index("built_surface") + 1, masked=True)
        area = cell_area_ha(src)
        dens = (pop / area).filled(np.nan).astype(np.float32)
        built_share = (built / (area * 10_000.0)).filled(np.nan).astype(np.float32)
        for key, arr in (("residents_per_ha", dens), ("ghsl_built_share", built_share)):
            tmp = np.full((dst["height"], dst["width"]), np.nan, np.float32)
            reproject(source=arr, destination=tmp, src_transform=src.transform,
                      src_crs=src.crs, src_nodata=np.nan, dst_transform=dst["transform"],
                      dst_crs=dst["crs"], dst_nodata=np.nan, resampling=Resampling.nearest)
            layers[key] = tmp
    layers["in_boundary"] = (~np.isnan(layers["residents_per_ha"])).astype(np.float32)

    out = city.cache / "labels_10m.npz"
    np.savez_compressed(out, **layers)
    inside = layers["in_boundary"] > 0
    print(f"wrote {out.relative_to(config.ROOT)}: {len(layers)} layers, {inside.sum()} pixels in boundary")
    for key, arr in layers.items():
        vals = arr[inside]
        print(f"  {key:<18} nan {np.isnan(vals).mean():.3f}  mean {np.nanmean(vals):.3f}  "
              f"share>=0.5 {(np.nan_to_num(vals) >= 0.5).mean():.3f}")


if __name__ == "__main__":
    main()
