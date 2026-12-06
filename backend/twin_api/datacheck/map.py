"""Map of the data check: the toolkit's river zone where the river model floods it
already in the 1-in-10-year event, today's Turia channel, the port polygon, and the
cells where plan v0e put people south of the channel and on port land (plan v0f
puts nobody there).

Writes an SVG with the PNOA aerial photo embedded (data/city/valencia/ortho/city.jpg,
PNOA CC BY 4.0 scne.es). docs/datacheck/valencia-data-check.jpg is this SVG rendered
with macOS Quick Look (qlmanage -t -s 1600) and saved as JPEG.

Usage: python -m twin_api.datacheck.map (from backend/) <out.svg>
"""
from __future__ import annotations

import base64
import json
import sys

from ..grid import num, read_grid
from ..paths import REPO_ROOT as ROOT
from .findings import GRID_A, GRID_RP, rebuild_v0e, receive_area, zone_region
from .geo import PORT_POLYGON, WATERWAYS_CALL, turia_line

LON0, LON1, LAT0, LAT1 = -0.43, -0.30, 39.415, 39.50
W, H, LEGEND = 1357, 1141, 190


def X(lon):
    return (lon - LON0) / (LON1 - LON0) * W


def Y(lat):
    return (LAT1 - lat) / (LAT1 - LAT0) * H


def main(argv) -> int:
    out = argv[1]
    meta = json.loads((ROOT / "data/city/valencia/ortho.json").read_text())
    img = next(i for i in meta["images"] if i["file"] == "city.jpg")
    b0, b1, b2, b3 = img["bounds_lonlat"]
    data = base64.b64encode((ROOT / "data/city/valencia/ortho/city.jpg").read_bytes()).decode()
    line = turia_line()
    na, ba, ma = read_grid(str(GRID_A))
    nr, br, _ = read_grid(str(GRID_RP))
    A, R = {n: i for i, n in enumerate(na)}, {n: i for i, n in enumerate(nr)}
    width, px, west, north = ma["width"], ma["pixel_deg"], ma["west"], ma["north"]
    frz, rp10 = ba[A["flood_river:in_zone"]], br[R["flood_river_rp10"]]
    cw, ch = px / (LON1 - LON0) * W, px / (LAT1 - LAT0) * H

    s = [f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
         f'width="{W}" height="{H + LEGEND}" viewBox="0 0 {W} {H + LEGEND}">',
         f'<rect width="{W}" height="{H + LEGEND}" fill="white"/>',
         f'<svg x="0" y="0" width="{W}" height="{H}" viewBox="0 0 {W} {H}">',
         f'<image x="{X(b0):.1f}" y="{Y(b3):.1f}" width="{X(b2) - X(b0):.1f}" '
         f'height="{Y(b1) - Y(b3):.1f}" preserveAspectRatio="none" opacity="0.85" '
         f'xlink:href="data:image/jpeg;base64,{data}"/>']

    def rect(lon, lat, fill, op, stroke=""):
        s.append(f'<rect x="{X(lon) - cw / 2:.1f}" y="{Y(lat) - ch / 2:.1f}" width="{cw:.1f}" '
                 f'height="{ch:.1f}" fill="{fill}" fill-opacity="{op}" {stroke}/>')

    for i in range(len(frz)):
        if num(frz[i]) <= 0 or num(rp10[i]) <= 0:
            continue
        y, x = divmod(i, width)
        lon, lat = west + (x + 0.5) * px, north - (y + 0.5) * px
        if LON0 <= lon <= LON1 and LAT0 <= lat <= LAT1:
            old = zone_region(lon, lat, line) == "old_bed"
            rect(lon, lat, "#1f5fff" if old else "#8fb8ff", 0.6)
    for r in rebuild_v0e():
        lon, lat = float(r["lon"]), float(r["lat"])
        if float(r["moved_in"] or 0) > 0 and receive_area(lon, lat, line) and \
                LON0 <= lon <= LON1 and LAT0 <= lat <= LAT1:
            rect(lon, lat, "#ff2a2a", 0.8, 'stroke="#7a0000" stroke-width="0.6"')
    pts = " ".join(f"{X(a):.1f},{Y(b):.1f}" for a, b in line)
    s.append(f'<polyline points="{pts}" fill="none" stroke="#00e5ff" stroke-width="4" '
             'stroke-dasharray="10,6"/>')
    poly = " ".join(f"{X(a):.1f},{Y(b):.1f}" for a, b in PORT_POLYGON)
    s.append(f'<polygon points="{poly}" fill="none" stroke="#ffd400" stroke-width="3"/>')

    def label(x, y, t, size=22):
        s.append(f'<text x="{x:.0f}" y="{y:.0f}" font-family="Helvetica, Arial" font-size="{size}" '
                 f'font-weight="700" fill="white" stroke="black" stroke-width="4" '
                 f'paint-order="stroke">{t}</text>')
    label(X(-0.392) - 60, Y(39.4865) - 10, "Old Turia bed (Jardí del Túria)")
    label(X(-0.322), Y(39.4505), "Port")
    label(X(-0.405), Y(39.421) + 20, "La Torre, Sociópolis")
    label(X(-0.43) + 12, Y(39.4405) + 40, "Turia channel since 1969 (Plan Sur)", 18)
    s.append("</svg>")

    y0 = H + 34

    def leg(y, col, t, kind="box"):
        if kind == "dash":
            s.append(f'<line x1="20" y1="{y - 7}" x2="60" y2="{y - 7}" stroke="{col}" '
                     'stroke-width="4" stroke-dasharray="10,6"/>')
        elif kind == "line":
            s.append(f'<rect x="20" y="{y - 18}" width="40" height="16" fill="none" '
                     f'stroke="{col}" stroke-width="3"/>')
        else:
            s.append(f'<rect x="20" y="{y - 18}" width="40" height="16" fill="{col}" '
                     'fill-opacity="0.8"/>')
        s.append(f'<text x="72" y="{y - 4}" font-family="Helvetica, Arial" font-size="19" '
                 f'fill="#111">{t}</text>')
    leg(y0, "#1f5fff", "Toolkit river zone, flooded by the river model already in the 1-in-10-year "
                       "event: old bed and mouth, more than 700 m from today's channel")
    leg(y0 + 30, "#8fb8ff", "The same, within 700 m of today's channel, on the coast or south of 39.43 N")
    leg(y0 + 60, "#ff2a2a", "Cells where plan v0e put people south of the channel or on port land; "
                            "plan v0f puts nobody there")
    leg(y0 + 90, "#00b8d4", f"Today's Turia channel (OSM Riu Túria, export_features {WATERWAYS_CALL})",
        "dash")
    leg(y0 + 120, "#e0b800", "Port land, traced on the aerial photo", "line")
    s.append(f'<text x="{W - 20}" y="{y0 + 150}" text-anchor="end" font-family="Helvetica, Arial" '
             'font-size="15" fill="#555">Aerial photo PNOA CC BY 4.0 scne.es. Grids 6b9539797ece4388 and '
             '9c59901d217b616d; plan v0e rebuilt by plan/build.py</text>')
    s.append("</svg>")
    with open(out, "w", encoding="utf-8") as fh:
        fh.write("\n".join(s))
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
