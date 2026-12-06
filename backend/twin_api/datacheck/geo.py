"""Geometry for the Valencia data checks and for the receiving-cell rules of plan v0f.

Standard library only. Two shapes:

- The Turia as it runs today: the OSM way "Riu Túria" from export_features
  9800863458d2fb85 (waterways inside the city boundary). Since the Plan Sur
  (finished 1969) the river runs in a channel south of the city; its old bed
  through the centre is the Jardí del Túria park.
- The port of Valencia: a polygon traced on the PNOA aerial photo
  (data/city/valencia/ortho/city.jpg, PNOA CC BY 4.0 scne.es) along the landward
  edge of the container terminals, the car terminal, the tank farm, the rail
  yard and the quays. Natzaret, the housing west of the port, lies outside it.
"""
from __future__ import annotations

import json
import math

from ..paths import REPO_ROOT as ROOT

WATERWAYS = ROOT / "data/raw/9800863458d2fb85_export-features-waterways.geojson"
WATERWAYS_CALL = "9800863458d2fb85"
TURIA_NAME = "Riu Túria"
# metres per degree at Valencia's latitude, as in the river check
M_PER_DEG_LON = 85992.91
M_PER_DEG_LAT = 110574.0

# lon, lat; traced on ortho/city.jpg (8.2 m per pixel). Order: north-west corner at the
# marina entrance, east over the sea, south past the new river mouth, back north along
# the landward edge of the terminals and the rail yard, round Natzaret.
PORT_POLYGON = [
    (-0.3326, 39.4625),
    (-0.2900, 39.4625),
    (-0.2900, 39.4150),
    (-0.3360, 39.4150),
    (-0.3360, 39.4417),
    (-0.3305, 39.4445),
    (-0.3305, 39.4535),
    (-0.3326, 39.4535),
]
PORT_SOURCE = ("polygon traced on the PNOA aerial photo data/city/valencia/ortho/city.jpg "
               "(PNOA CC BY 4.0 scne.es) along the landward edge of the terminals, the tank farm, "
               "the rail yard and the quays; Natzaret lies outside")


def turia_line(path=WATERWAYS) -> list[tuple[float, float]]:
    g = json.loads(path.read_text(encoding="utf-8"))
    feats = [f for f in g["features"] if f["properties"].get("name") == TURIA_NAME]
    if len(feats) != 1 or feats[0]["geometry"]["type"] != "LineString":
        raise SystemExit(f"expected one LineString named {TURIA_NAME} in {path.name}")
    return [(float(a), float(b)) for a, b in feats[0]["geometry"]["coordinates"]]


def channel_lat(lon: float, line) -> float | None:
    """Latitude of the channel at this longitude (the northernmost crossing), or None
    where the line does not reach this longitude."""
    hits = []
    for (a, b), (c, d) in zip(line, line[1:]):
        lo, hi = min(a, c), max(a, c)
        if lo <= lon <= hi and hi > lo:
            hits.append(b + (d - b) * (lon - a) / (c - a))
    return max(hits) if hits else None


def south_of_channel(lon: float, lat: float, line) -> bool:
    """True for a point south of today's Turia channel. East of the mouth, the latitude
    of the mouth is the line (Pinedo and the coast south of it); west of the line's
    western end inside the city, nothing counts as south."""
    east = max(line, key=lambda p: p[0])
    if lon > east[0]:
        return lat < east[1]
    cl = channel_lat(lon, line)
    return cl is not None and lat < cl


def in_port(lon: float, lat: float, poly=PORT_POLYGON) -> bool:
    inside = False
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def distance_to_line_m(lon: float, lat: float, line) -> float:
    px, py = lon * M_PER_DEG_LON, lat * M_PER_DEG_LAT
    best = math.inf
    for (a, b), (c, d) in zip(line, line[1:]):
        ax, ay, bx, by = a * M_PER_DEG_LON, b * M_PER_DEG_LAT, c * M_PER_DEG_LON, d * M_PER_DEG_LAT
        dx, dy = bx - ax, by - ay
        t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy or 1)))
        best = min(best, math.hypot(px - ax - t * dx, py - ay - t * dy))
    return best
