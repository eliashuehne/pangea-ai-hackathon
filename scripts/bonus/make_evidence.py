#!/usr/bin/env python3
"""Draw one evidence card per find and a contact sheet.

Each card shows the same window three times, 10 m pixels enlarged to a 384 px panel:
left the earlier scene (before), middle the model's scene with the find's
outline, right the model's scene with the toolkit's hazard zone tinted
(river blue, coast cyan, wildfire red, liquefaction orange, landslide brown)
and the evidence point marked. The caption carries id, class, confidence,
coordinate and the read_sites receipt.

Input: data/bonus/<city>/finds.geojson (select_finds.py attach).
Output: data/bonus/<city>/finds/*.png. Usage: make_evidence.py [--city X]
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
PANEL = 384           # output pixels per panel, the same for every card
MIN_WIN = 64          # pixels, 640 m; larger finds get a larger window
ZONE_STYLE = {"flood_river": (60, 120, 255), "flood_coast": (0, 220, 220),
              "wildfire": (255, 60, 60), "liquefaction": (255, 150, 0),
              "landslide": (160, 100, 40)}
LABEL = {"building": "Building", "park": "Park", "building_site": "Building site",
         "liveable_area": "Liveable area"}
COLOUR_NAME = {"flood_river": "blue", "flood_coast": "cyan", "wildfire": "red",
               "liquefaction": "orange", "landslide": "brown"}
SUPPORT_TEXT = {
    "building": "Overture footprints on {:.0f} % of the patch",
    "park": "WorldCover 2021 trees or grass on {:.0f} % of the patch",
    "liveable_area": "GHSL >= 120 residents/ha and footprints on {:.0f} % of the patch",
    "building_site": "already in Overture footprints on {:.0f} % of the patch",
}
ZONE_NAME = {"flood_river": "river flood 1-in-500", "flood_coast": "coastal flood 2100",
             "wildfire": "wildfire (WUI or burned)", "liquefaction": "liquefaction",
             "landslide": "landslide"}


def stretch(rgb: np.ndarray, ref: np.ndarray | None = None) -> np.ndarray:
    lo, hi = np.percentile(rgb if ref is None else ref, [1, 99.5])
    return np.clip((rgb.astype(np.float32) - lo) / (hi - lo) * 255, 0, 255).astype(np.uint8)


def font(size: int):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def edge(mask: np.ndarray, width: int) -> np.ndarray:
    return mask & ~ndi.binary_erosion(mask, iterations=width)


def main() -> None:
    ns = config.city_arg(argparse.ArgumentParser()).parse_args()
    city = config.load(ns.city)
    IMG, BEFORE = city.scene_path("main"), city.scene_path("before")
    CACHE, FINDS, OUTDIR = city.cache, city.out / "finds.geojson", city.out / "finds"
    sc_now, sc_before = city.scene("main"), city.scene("before")
    with rasterio.open(IMG) as src:
        rgb = np.moveaxis(stretch(src.read()), 0, -1)
        tr, crs = src.transform, src.crs
    with rasterio.open(BEFORE) as src:
        before = np.moveaxis(stretch(src.read()), 0, -1)
    lab = dict(np.load(CACHE / "labels_10m.npz"))
    to_utm = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    finds = json.loads(FINDS.read_text())["features"]
    OUTDIR.mkdir(parents=True, exist_ok=True)
    cards = []
    for f in finds:
        p = f["properties"]
        poly = shp_transform(lambda x, y: to_utm.transform(x, y), shape(f["geometry"]))
        r0, c0, r1, c1 = p["bbox_rc"]
        size = max(MIN_WIN, r1 - r0 + 24, c1 - c0 + 24)
        cr, cc = (r0 + r1) // 2, (c0 + c1) // 2
        top = int(np.clip(cr - size // 2, 0, rgb.shape[0] - size))
        left = int(np.clip(cc - size // 2, 0, rgb.shape[1] - size))
        win = rgb[top:top + size, left:left + size]
        win0 = before[top:top + size, left:left + size]
        wtr = tr * rasterio.Affine.translation(left, top)
        big_size = PANEL
        scale = PANEL / size
        big_tr = wtr * rasterio.Affine.scale(1 / scale)
        base = np.array(Image.fromarray(win).resize((big_size, big_size), Image.BICUBIC))
        base0 = np.array(Image.fromarray(win0).resize((big_size, big_size), Image.BICUBIC))
        obj = rasterize([(poly, 1)], out_shape=(big_size, big_size), transform=big_tr,
                        fill=0, dtype="uint8").astype(bool)

        left_img = base.copy()
        left_img[edge(obj, 3)] = (255, 230, 0)

        right_img = base.astype(np.float32)
        for z in p["zones"]:
            col = ZONE_STYLE[z]
            zm = np.nan_to_num(lab[f"zone_{z}"][top:top + size, left:left + size]) >= 0.5
            zm = np.array(Image.fromarray(zm.astype(np.uint8) * 255).resize(
                (big_size, big_size), Image.NEAREST)) > 0
            right_img[zm] = right_img[zm] * 0.55 + np.array(col) * 0.45
            right_img[edge(zm, 2)] = col
        right_img = right_img.astype(np.uint8)
        right_img[edge(obj, 3)] = (255, 230, 0)
        px, py = to_utm.transform(*p["point"])
        rr, ccol = rasterio.transform.rowcol(big_tr, px, py)

        pad, cap_h = 12, 182
        card = Image.new("RGB", (big_size * 3 + pad * 4, big_size + pad * 2 + cap_h), (18, 18, 18))
        card.paste(Image.fromarray(base0), (pad, pad))
        card.paste(Image.fromarray(left_img), (big_size + pad * 2, pad))
        card.paste(Image.fromarray(right_img), (big_size * 2 + pad * 3, pad))
        d = ImageDraw.Draw(card)
        for i, title in enumerate((f"{sc_before['date']} (before)", f"{sc_now['date']} find",
                                   f"{sc_now['date']} toolkit zone")):
            x0 = pad + i * (big_size + pad)
            d.rectangle([x0, pad, x0 + 12 * len(title) + 16, pad + 30], fill=(0, 0, 0))
            d.text((x0 + 8, pad + 4), title, fill=(255, 255, 255), font=font(20))
        cx, cy = big_size * 2 + pad * 3 + ccol, pad + rr
        d.ellipse([cx - 9, cy - 9, cx + 9, cy + 9], outline=(255, 255, 255), width=3)
        d.line([cx - 16, cy, cx + 16, cy], fill=(255, 255, 255), width=2)
        d.line([cx, cy - 16, cx, cy + 16], fill=(255, 255, 255), width=2)
        # scale bar: 100 m
        sb = int(round(10 * scale)) if size <= 2 * MIN_WIN else int(round(50 * scale))
        sb_label = "100 m" if size <= 2 * MIN_WIN else "500 m"
        x0 = big_size + pad * 2
        d.rectangle([x0 + 14, pad + big_size - 26, x0 + 14 + sb, pad + big_size - 20], fill=(255, 255, 255))
        d.text((x0 + 20 + sb, pad + big_size - 36), sb_label, fill=(255, 255, 255), font=font(20))
        def detail(z):
            if z == "flood_river" and p.get("river_depth_m_at_point") is not None:
                return f", {p['river_depth_m_at_point']:.1f} m deep"
            if z == "wildfire" and p.get("wildfire_classes_at_point"):
                return ", " + ", ".join(c.split(",")[0] for c in p["wildfire_classes_at_point"])
            return ""
        zones = "; ".join(f"{ZONE_NAME[z]}{detail(z)} ({COLOUR_NAME[z]})" for z in p["zones"])
        receipt = p.get("read_sites_call_id") or "pending"
        lon, lat = p["point"]
        coord = f"{abs(lat):.5f} {'N' if lat >= 0 else 'S'}, {abs(lon):.5f} {'E' if lon >= 0 else 'W'}"
        lines = [
            f"{p['id']}  {LABEL[p['cls']]}   confidence {p['confidence_mean']:.2f}"
            f"   area {p['area_m2'] / 10000:.2f} ha",
            f"point {coord}   zone: {zones}",
            f"read_sites receipt {receipt}   {SUPPORT_TEXT[p['cls']].format(p['label_support'] * 100)}",
            f"Sentinel-2 true colour, before: {sc_before['date']} (find_scenes {sc_before['call_id']})",
            f"model input: {sc_now['date']} (find_scenes {sc_now['call_id']})",
        ]
        y = big_size + pad * 2 + 8
        for i, line in enumerate(lines):
            d.text((pad, y), line, fill=(255, 255, 255) if i == 0 else (200, 200, 200),
                   font=font(26 if i == 0 else 21))
            y += 36 if i == 0 else 30
        out = OUTDIR / f"{p['id']}_{p['cls']}.png"
        card.save(out, optimize=True)
        cards.append(card)
        print(f"wrote {out.relative_to(config.ROOT)}")

    # Contact sheet of all counted finds, two cards per row, scaled down.
    cards = [c for c, f in zip(cards, finds) if f["properties"].get("counted", True)]
    if cards:
        w = 1000
        thumbs = [c.resize((w, int(c.height * w / c.width)), Image.LANCZOS) for c in cards]
        th = max(t.height for t in thumbs)
        rows = -(-len(thumbs) // 2)
        sheet = Image.new("RGB", (w * 2 + 30, rows * (th + 10) + 10), (10, 10, 10))
        for i, t in enumerate(thumbs):
            sheet.paste(t, (10 + (i % 2) * (w + 10), 10 + (i // 2) * (th + 10)))
        sheet.save(OUTDIR / "overview.jpg", quality=90)
        print(f"wrote {(OUTDIR / 'overview.jpg').relative_to(config.ROOT)}")


if __name__ == "__main__":
    main()
