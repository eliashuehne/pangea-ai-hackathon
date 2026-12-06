#!/usr/bin/env python3
"""Fetch one aerial photo per find, so that each find can be confirmed by eye.

The model reads 10 m Sentinel-2 pixels. At that size a housing block or a
single large building is hard to confirm with the eye. For every find in
data/bonus/<city>/finds.geojson this script asks the official WMS of Spain's
Instituto Geografico Nacional (IGN) for the PNOA orthophoto (aerial photo,
25 or 50 cm pixels) of the same place: the bounding box of the find's outline
plus 250 m on every side, at least 640 m wide, as a 1024 px square in the
ETRS89 UTM zone of the find. It draws the model's outline (yellow) and the
evidence point (white cross in a circle), adds a 100 m scale bar, a north
arrow and a caption, and writes data/bonus/<city>/aerial/<id>_aerial.jpg.

Flight date: the service's mosaic layer (OI.MosaicElement) answers a
GetFeatureInfo with the month of the flight ("Fecha") and the pixel size
("Resolucion"). The script asks at the evidence point and near the four
corners of the window and prints every month it finds on the image.

Licence: IGN data are free to use under CC BY 4.0 (Orden FOM/2807/2015; terms
at https://www.ign.es/resources/licencia/Condiciones_licenciaUso_IGN.pdf; the
WMS capabilities say "CC BY 4.0 scne.es"). A cropped image with drawings on
it is a derived work, so every image carries "Obra derivada de PNOA <year>
CC-BY 4.0 scne.es" at its foot, as the licence asks. PNOA is the product id
and scne.es the producers' attribution in the product table at
https://www.scne.es/productos.html; <year> is the flight year from the mosaic
layer.

Limits: the outline comes from 10 m pixels and Sentinel-2 geolocation, so it
can sit a few metres off the photo. The photo shows the day of the flight,
which can be older than the model's scene; for building sites, which are new
since the earlier scene, the caption says so. PNOA covers Spain only; a city
elsewhere needs another source.

Input: data/bonus/<city>/finds.geojson. Output: data/bonus/<city>/aerial/
<id>_aerial.jpg and aerial/sources.json (request, window and flight per find,
so that every image can be fetched again). Raw answers are kept in
data/bonus/<city>/cache/aerial/ and reused unless --refresh is given.
Usage: aerial_crops.py [--city X] [--only F01,F04] [--refresh]
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import io
import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from pyproj import Transformer
from shapely.geometry import shape
from shapely.ops import unary_union

import config

WMS = "https://www.ign.es/wms-inspire/pnoa-ma"
LAYER = "OI.OrthoimageCoverage"   # PNOA maxima actualidad, opaque orthophoto
MOSAIC = "OI.MosaicElement"       # image footprints with flight month and pixel size
LICENCE_URL = "https://www.ign.es/resources/licencia/Condiciones_licenciaUso_IGN.pdf"
PRODUCTS_URL = "https://www.scne.es/productos.html"
MARGIN_M = 250
MIN_SIDE_M = 640
SIZE_PX = 1024
PAUSE_S = 0.3                     # between requests, to go easy on the service
AGENT = "aerial_crops.py (aerial check of model finds)"
UTM_ZONES = (28, 29, 30, 31)      # ETRS89 UTM zones the service offers (EPSG:258xx)
OUTLINE = (255, 230, 0)           # the yellow of the evidence cards
LABEL = {"building": "Building", "park": "Park", "building_site": "Building site",
         "liveable_area": "Liveable area"}
ZONE_NAME = {"flood_river": "river flood 1-in-500", "flood_coast": "coastal flood 2100",
             "wildfire": "wildfire (WUI or burned)", "liquefaction": "liquefaction",
             "landslide": "landslide"}


def font(size: int):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def fetch(params: dict, cache: Path, expect: str, refresh: bool) -> tuple[bytes, str]:
    """One WMS request; the answer is cached under a hash of the URL."""
    url = WMS + "?" + urllib.parse.urlencode(params)
    suffix = ".jpg" if expect == "image/jpeg" else ".txt"
    path = cache / f"{params['REQUEST']}_{hashlib.sha1(url.encode()).hexdigest()[:12]}{suffix}"
    if path.exists() and not refresh:
        return path.read_bytes(), url
    for attempt in range(5):  # the service sometimes answers 502; wait 5, 10, 20, 40 s
        try:
            req = urllib.request.Request(url, headers={"User-Agent": AGENT})
            with urllib.request.urlopen(req, timeout=90) as r:
                data, ctype = r.read(), r.headers.get("Content-Type", "")
            break
        except OSError as err:
            if attempt == 4:
                raise
            print(f"  {params['REQUEST']}: {err}; retrying")
            time.sleep(5 * 2 ** attempt)
    if expect not in ctype:
        raise SystemExit(f"WMS answered {ctype!r} instead of {expect}: {data[:300]!r}\n{url}")
    path.write_bytes(data)
    time.sleep(PAUSE_S)
    return data, url


def utm_crs(lon: float) -> str:
    zone = int((lon + 180) // 6) + 1
    if zone not in UTM_ZONES:
        raise SystemExit(f"longitude {lon} is in UTM zone {zone}; PNOA serves zones {UTM_ZONES}")
    return f"EPSG:258{zone}"


def coord_text(lon: float, lat: float) -> str:
    return f"{abs(lat):.5f} {'N' if lat >= 0 else 'S'}, {abs(lon):.5f} {'E' if lon >= 0 else 'W'}"


def draw_marker(d: ImageDraw.ImageDraw, x: float, y: float) -> None:
    for colour, w in (((0, 0, 0), 5), ((255, 255, 255), 2)):
        d.ellipse([x - 11, y - 11, x + 11, y + 11], outline=colour, width=w)
        d.line([x - 20, y, x - 6, y], fill=colour, width=w)
        d.line([x + 6, y, x + 20, y], fill=colour, width=w)
        d.line([x, y - 20, x, y - 6], fill=colour, width=w)
        d.line([x, y + 6, x, y + 20], fill=colour, width=w)


def main() -> None:
    ap = config.city_arg(argparse.ArgumentParser())
    ap.add_argument("--only", default="", help="comma-separated find ids, e.g. F01,F04")
    ap.add_argument("--refresh", action="store_true", help="ask the service again, ignore the cache")
    ns = ap.parse_args()
    city = config.load(ns.city)
    finds = json.loads((city.out / "finds.geojson").read_text())["features"]
    only = {s.strip() for s in ns.only.split(",") if s.strip()}
    outdir, cache = city.out / "aerial", city.cache / "aerial"
    outdir.mkdir(parents=True, exist_ok=True)
    cache.mkdir(parents=True, exist_ok=True)
    src_file = outdir / "sources.json"
    old = json.loads(src_file.read_text())["finds"] if src_file.exists() else []
    entries = {e["id"]: e for e in old}

    for f in finds:
        p = f["properties"]
        if only and p["id"] not in only:
            continue
        lon, lat = p["point"]
        crs = utm_crs(lon)
        to_utm = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
        outline = unary_union(shape(f["geometry"]))
        polys = list(outline.geoms) if hasattr(outline, "geoms") else [outline]
        rings = [[to_utm.transform(x, y) for x, y in ring.coords]
                 for poly in polys for ring in (poly.exterior, *poly.interiors)]
        xs = [x for r in rings for x, _ in r]
        ys = [y for r in rings for _, y in r]
        side = max(MIN_SIDE_M, max(xs) - min(xs) + 2 * MARGIN_M, max(ys) - min(ys) + 2 * MARGIN_M)
        side = float(-(-side // 10) * 10)  # whole tens of metres
        cx, cy = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
        x0, y0, x1, y1 = cx - side / 2, cy - side / 2, cx + side / 2, cy + side / 2
        bbox = f"{x0:.2f},{y0:.2f},{x1:.2f},{y1:.2f}"   # WMS 1.3.0, EPSG:258xx: easting, northing
        base = {"SERVICE": "WMS", "VERSION": "1.3.0", "STYLES": "", "CRS": crs, "BBOX": bbox,
                "WIDTH": str(SIZE_PX), "HEIGHT": str(SIZE_PX)}

        def to_px(x: float, y: float) -> tuple[float, float]:
            return (x - x0) / side * SIZE_PX, (y1 - y) / side * SIZE_PX

        data, map_url = fetch({**base, "REQUEST": "GetMap", "LAYERS": LAYER, "FORMAT": "image/jpeg"},
                              cache, "image/jpeg", ns.refresh)
        img = Image.open(io.BytesIO(data)).convert("RGB")
        if img.size != (SIZE_PX, SIZE_PX):
            raise SystemExit(f"{p['id']}: image is {img.size}, expected {SIZE_PX} px square")

        # Flight month and pixel size at the evidence point and near the corners.
        px, py = to_px(*to_utm.transform(lon, lat))
        probes = {"point": (px, py), "upper left": (8, 8), "upper right": (SIZE_PX - 9, 8),
                  "lower left": (8, SIZE_PX - 9), "lower right": (SIZE_PX - 9, SIZE_PX - 9)}
        flights = []
        for where, (i, j) in probes.items():
            # text/plain: the JSON answer failed with 502 at some points where plain text works
            raw, _ = fetch({**base, "REQUEST": "GetFeatureInfo", "LAYERS": MOSAIC,
                            "QUERY_LAYERS": MOSAIC, "I": str(int(i)), "J": str(int(j)),
                            "INFO_FORMAT": "text/plain", "FEATURE_COUNT": "5"},
                           cache, "text/plain", ns.refresh)
            for block in raw.decode("utf-8", "replace").split("Feature ")[1:]:
                month = re.search(r"FECHA = '([^']*)'", block)
                pixel = re.search(r"RESOLUCION = '([^']*)'", block)
                flights.append({"at": where, "month": month.group(1) if month else None,
                                "pixel_m": pixel.group(1) if pixel else None})
        months = sorted({fl["month"] for fl in flights if fl["month"]})
        pixels = sorted({fl["pixel_m"] for fl in flights if fl["pixel_m"]}, key=float)
        at_point = [fl["month"] for fl in flights if fl["at"] == "point" and fl["month"]]
        years = sorted({m[:4] for m in months})
        year_text = years[0] if len(years) == 1 else f"{years[0]}-{years[-1]}" if years else "s.f."
        attribution = f"Obra derivada de PNOA {year_text} CC-BY 4.0 scne.es"

        d = ImageDraw.Draw(img)
        for ring in rings:
            pts = [to_px(x, y) for x, y in ring]
            d.line(pts, fill=(0, 0, 0), width=5, joint="curve")
            d.line(pts, fill=OUTLINE, width=2, joint="curve")
        draw_marker(d, px, py)
        # 100 m scale bar, lower left; north arrow, upper right (grid north of the UTM zone)
        sb = 100 / side * SIZE_PX
        d.rectangle([12, SIZE_PX - 52, 12 + sb + 84, SIZE_PX - 12], fill=(0, 0, 0))
        d.rectangle([22, SIZE_PX - 30, 22 + sb, SIZE_PX - 22], fill=(255, 255, 255))
        d.text((30 + sb, SIZE_PX - 46), "100 m", fill=(255, 255, 255), font=font(20))
        d.rectangle([SIZE_PX - 52, 12, SIZE_PX - 12, 74], fill=(0, 0, 0))
        d.polygon([(SIZE_PX - 32, 20), (SIZE_PX - 44, 44), (SIZE_PX - 20, 44)], fill=(255, 255, 255))
        d.text((SIZE_PX - 39, 47), "N", fill=(255, 255, 255), font=font(20))

        def detail(z: str) -> str:
            if z == "flood_river" and p.get("river_depth_m_at_point") is not None:
                return f", {p['river_depth_m_at_point']:.1f} m deep"
            if z == "wildfire" and p.get("wildfire_classes_at_point"):
                return ", " + ", ".join(c.split(",")[0] for c in p["wildfire_classes_at_point"])
            return ""
        zones = "; ".join(f"{ZONE_NAME[z]}{detail(z)}" for z in p["zones"])
        flight_text = ", ".join(months) or "unknown"
        if at_point and len(months) > 1:
            flight_text += f" (at the point {at_point[0]})"
        lines = [
            (f"{p['id']}  {LABEL[p['cls']]}   {coord_text(lon, lat)}", 24, (255, 255, 255)),
            (f"zone at the point: {zones}   read_sites {p.get('read_sites_call_id') or 'pending'}",
             18, (200, 200, 200)),
            (f"yellow: model outline (10 m pixels)   white cross: evidence point   "
             f"window {side:.0f} m", 18, (200, 200, 200)),
            (f"PNOA orthophoto, flight {flight_text}, {'/'.join(pixels) or '?'} m pixels; "
             f"IGN WMS pnoa-ma, layer {LAYER}", 18, (200, 200, 200)),
        ]
        if p["cls"] == "building_site":
            lines.append(("building site = new since the earlier Sentinel-2 scene; "
                          "a photo flown before that date shows the ground before", 18, (255, 200, 120)))
        lines.append((attribution, 20, (255, 255, 255)))
        pad = 12
        cap_h = pad + sum(size + 10 for _, size, _ in lines) + pad
        card = Image.new("RGB", (SIZE_PX, SIZE_PX + cap_h), (18, 18, 18))
        card.paste(img, (0, 0))
        dc = ImageDraw.Draw(card)
        y = SIZE_PX + pad
        for text, size, colour in lines:
            fnt = font(size)
            while dc.textlength(text, font=fnt) > SIZE_PX - 2 * pad and size > 12:
                size -= 1
                fnt = font(size)
            dc.text((pad, y), text, fill=colour, font=fnt)
            y += size + 10
        out = outdir / f"{p['id']}_aerial.jpg"
        card.save(out, quality=88, optimize=True)
        entries[p["id"]] = {
            "id": p["id"], "cls": p["cls"], "counted": p.get("counted", p.get("jury", True)), "point": p["point"],
            "crs": crs, "bbox": [round(v, 2) for v in (x0, y0, x1, y1)], "side_m": side,
            "size_px": SIZE_PX, "getmap": map_url, "flights": flights, "flight_months": months,
            "pixel_m": pixels, "attribution": attribution,
            "file": str(out.relative_to(config.ROOT)),
        }
        print(f"{p['id']} {p['cls']:<14} window {side:5.0f} m  flight {flight_text}  "
              f"pixels {'/'.join(pixels)} m  -> {out.relative_to(config.ROOT)}")

    order = [f["properties"]["id"] for f in finds]
    src_file.write_text(json.dumps({
        "service": WMS, "layer": LAYER, "mosaic_layer": MOSAIC,
        "licence": "CC BY 4.0 (Orden FOM/2807/2015)", "licence_terms": LICENCE_URL,
        "attribution_rule": "derived work: 'Obra derivada de <product> <date> CC-BY 4.0 "
                            "<producers>', product and producers from " + PRODUCTS_URL,
        "fetched": dt.date.today().isoformat(),
        "finds": [entries[i] for i in order if i in entries],
    }, indent=1, ensure_ascii=False) + "\n")
    print(f"wrote {src_file.relative_to(config.ROOT)}")


if __name__ == "__main__":
    main()
