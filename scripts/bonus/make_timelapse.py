#!/usr/bin/env python3
"""Draw a time-lapse card for each "new in the zone" find.

Eight Sentinel-2 views of the same 480 m window, oldest first, each with the
find's outline, so a juror can see the ground before, the start of the work
and the finished structure. The caption names the zone, the toolkit receipt
and the Overture release that does not have the structure yet.

Input: data/bonus/<city>/new_finds.geojson (select_new.py) or, with
--candidates, the unchecked candidates (for the visual check).
Output: data/bonus/<city>/new/<id>_timelapse.png
Usage: python scripts/bonus/make_timelapse.py [--city valencia] [--candidates]
"""
from __future__ import annotations

import argparse
import json

import numpy as np
import rasterio
from PIL import Image, ImageDraw, ImageFont
from pyproj import Transformer
from rasterio.features import rasterize
from scipy import ndimage as ndi
from shapely.geometry import shape
from shapely.ops import transform as shp_transform

import config

WIN = 48          # pixels, 480 m
PANEL = 256
COLS = 4
OVERTURE = "Overture 2026-11-18.0"
ZONE_NAME = {"flood_river": "river flood 1-in-500", "flood_coast": "coastal flood 2100",
             "wildfire": "wildfire (WUI or burned)", "liquefaction": "liquefaction",
             "landslide": "landslide"}


def font(size: int):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def stretch(rgb: np.ndarray, lo: float, hi: float) -> np.ndarray:
    return np.clip((rgb.astype(np.float32) - lo) / (hi - lo) * 255, 0, 255).astype(np.uint8)


def main() -> None:
    ap = config.city_arg(argparse.ArgumentParser())
    ap.add_argument("--candidates", action="store_true", help="draw the unchecked candidates")
    ns = ap.parse_args()
    city = config.load(ns.city)
    series = city.series()
    imgs = []
    for sc in series:
        with rasterio.open(sc["tci"]) as src:
            a = np.moveaxis(src.read(), 0, -1)
            tr, crs = src.transform, src.crs
        lo, hi = np.percentile(a, [1, 99.5])
        imgs.append(stretch(a, lo, hi))
    to_utm = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    if ns.candidates:
        feats = [{"geometry": c["geometry"], "properties": {**c, "id": f"N{i + 1:02d}"}}
                 for i, c in enumerate(json.loads((city.cache / "new_candidates.json").read_text())["candidates"])]
        outdir = city.cache / "new_preview"
    else:
        feats = json.loads((city.out / "new_finds.geojson").read_text())["features"]
        outdir = city.out / "new"
    outdir.mkdir(parents=True, exist_ok=True)
    rows = -(-len(series) // COLS)
    for f in feats:
        p = f["properties"]
        r, c = p["point_rc"]
        top = int(np.clip(r - WIN // 2, 0, imgs[0].shape[0] - WIN))
        left = int(np.clip(c - WIN // 2, 0, imgs[0].shape[1] - WIN))
        big_tr = tr * rasterio.Affine.translation(left, top) * rasterio.Affine.scale(WIN / PANEL)
        poly = shp_transform(lambda x, y: to_utm.transform(x, y), shape(f["geometry"]))
        obj = rasterize([(poly, 1)], out_shape=(PANEL, PANEL), transform=big_tr, fill=0,
                        dtype="uint8").astype(bool)
        edge = obj & ~ndi.binary_erosion(obj, iterations=2)
        pad, cap_h = 10, 205
        card = Image.new("RGB", (COLS * (PANEL + pad) + pad, rows * (PANEL + pad) + pad + cap_h), (18, 18, 18))
        d = ImageDraw.Draw(card)
        for i, (sc, im) in enumerate(zip(series, imgs)):
            tile = np.array(Image.fromarray(im[top:top + WIN, left:left + WIN]).resize((PANEL, PANEL), Image.BICUBIC))
            tile[edge] = (255, 230, 0)
            x0 = pad + (i % COLS) * (PANEL + pad)
            y0 = pad + (i // COLS) * (PANEL + pad)
            card.paste(Image.fromarray(tile), (x0, y0))
            label = sc["date"] + ("  model input" if sc["call_id"] == city.scene_call else "")
            d.rectangle([x0, y0, x0 + 11 * len(label) + 12, y0 + 26], fill=(0, 0, 0))
            d.text((x0 + 6, y0 + 3), label, fill=(255, 255, 255), font=font(18))
        zones = "; ".join(ZONE_NAME[z] for z in p["zones"])
        lon, lat = p["point"]
        coord = f"{abs(lat):.5f} {'N' if lat >= 0 else 'S'}, {abs(lon):.5f} {'E' if lon >= 0 else 'W'}"
        story = p.get("story") or (f"structure built between {p['last_unchanged']}"
                                   f" and {p['first_changed']}")
        lines = [
            f"{p['id']}  New in the zone   area {p['area_m2'] / 10000:.2f} ha",
            story,
            p.get("note") or "",
            f"point {coord}   zone: {zones}   read_sites receipt {p.get('read_sites_call_id') or 'pending'}",
            f"not in {OVERTURE} footprints on {p['not_in_overture_share'] * 100:.0f} % of the patch;"
            f" model says built today: {p['confidence_mean']:.2f}",
            "Sentinel-2 true colour, find_scenes " + ", ".join(sc["call_id"] for sc in series[:4]) + ",",
            "  " + ", ".join(sc["call_id"] for sc in series[4:]),
        ]
        y = rows * (PANEL + pad) + pad + 6
        for i, line in enumerate(lines):
            d.text((pad, y), line, fill=(255, 255, 255) if i == 0 else (200, 200, 200), font=font(19 if i == 0 else 17))
            y += 30 if i == 0 else 25
        out = outdir / f"{p['id']}_timelapse.png"
        card.save(out, optimize=True)
        print(f"wrote {out.relative_to(config.ROOT)}")


if __name__ == "__main__":
    main()
