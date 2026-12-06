"""Small geometry helpers for the open-data adapters (standard library only).

Coordinates are GeoJSON order, ``[lon, lat]`` in EPSG:4326. Areas use a local
equirectangular projection around the ring's mean latitude
(x = R * lon * cos(lat0), y = R * lat, R = 6 371 008.8 m, the mean Earth radius),
followed by the shoelace formula. For a city-sized polygon the error against a
geodesic area is well below one percent.
"""

from __future__ import annotations

import math
from typing import Any, Iterable, Sequence

EARTH_RADIUS_M = 6_371_008.8

Ring = list[list[float]]


def ring_area_m2(ring: Sequence[Sequence[float]]) -> float:
    """Unsigned area of a closed or open ring, in square metres."""
    if len(ring) < 3:
        return 0.0
    lat0 = math.radians(sum(p[1] for p in ring) / len(ring))
    k = math.cos(lat0)
    pts = [(math.radians(p[0]) * k * EARTH_RADIUS_M, math.radians(p[1]) * EARTH_RADIUS_M) for p in ring]
    s = 0.0
    for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]):
        s += x1 * y2 - x2 * y1
    return abs(s) / 2.0


def polygons_of(geometry: dict[str, Any]) -> list[list[Ring]]:
    """The polygons (lists of rings, outer first) of a Polygon or MultiPolygon."""
    if geometry["type"] == "Polygon":
        return [geometry["coordinates"]]
    if geometry["type"] == "MultiPolygon":
        return list(geometry["coordinates"])
    return []


def area_m2(geometry: dict[str, Any]) -> float:
    """Area of a Polygon or MultiPolygon: outer rings minus holes."""
    total = 0.0
    for poly in polygons_of(geometry):
        if poly:
            total += ring_area_m2(poly[0]) - sum(ring_area_m2(h) for h in poly[1:])
    return max(total, 0.0)


def point_in_ring(x: float, y: float, ring: Sequence[Sequence[float]]) -> bool:
    """Ray casting; points on the edge may fall either way."""
    inside = False
    n = len(ring)
    j = n - 1
    for i in range(n):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def point_in_polygon(x: float, y: float, polygon: Sequence[Ring]) -> bool:
    if not polygon or not point_in_ring(x, y, polygon[0]):
        return False
    return not any(point_in_ring(x, y, hole) for hole in polygon[1:])


def bounds(coords: Iterable[Sequence[float]]) -> tuple[float, float, float, float]:
    xs, ys = [], []
    for p in coords:
        xs.append(p[0])
        ys.append(p[1])
    return min(xs), min(ys), max(xs), max(ys)


def all_coords(geometry: dict[str, Any]) -> list[list[float]]:
    """Every position of a geometry, flattened."""
    t, c = geometry["type"], geometry["coordinates"]
    if t == "Point":
        return [c]
    if t in ("LineString", "MultiPoint"):
        return list(c)
    if t in ("Polygon", "MultiLineString"):
        return [p for part in c for p in part]
    if t == "MultiPolygon":
        return [p for poly in c for ring in poly for p in ring]
    return []


def centroid(geometry: dict[str, Any]) -> tuple[float, float]:
    """A representative point: the point itself, the area-weighted centroid of the
    outer rings of a polygon, or the mean vertex of a line."""
    t = geometry["type"]
    if t == "Point":
        return geometry["coordinates"][0], geometry["coordinates"][1]
    polys = polygons_of(geometry)
    if polys:
        ax = ay = aw = 0.0
        for poly in polys:
            ring = poly[0]
            cx, cy, w = _ring_centroid(ring)
            ax, ay, aw = ax + cx * w, ay + cy * w, aw + w
        if aw > 0:
            return ax / aw, ay / aw
    pts = all_coords(geometry)
    return sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)


def _ring_centroid(ring: Sequence[Sequence[float]]) -> tuple[float, float, float]:
    a = cx = cy = 0.0
    pts = list(ring)
    for (x1, y1), (x2, y2) in zip((p[:2] for p in pts), (p[:2] for p in pts[1:] + pts[:1])):
        f = x1 * y2 - x2 * y1
        a += f
        cx += (x1 + x2) * f
        cy += (y1 + y2) * f
    if abs(a) < 1e-15:
        n = len(pts) or 1
        return sum(p[0] for p in pts) / n, sum(p[1] for p in pts) / n, 0.0
    return cx / (3 * a), cy / (3 * a), abs(a) / 2


class Clip:
    """Point-in-boundary tests against a GeoJSON Polygon or MultiPolygon, with a bbox prefilter."""

    def __init__(self, boundary: dict[str, Any] | None) -> None:
        self.polys: list[tuple[tuple[float, float, float, float], list[Ring]]] = []
        if boundary and boundary.get("type") == "Feature":
            boundary = boundary.get("geometry")
        if boundary:
            for poly in polygons_of(boundary):
                if poly and poly[0]:
                    self.polys.append((bounds(poly[0]), poly))
        self.active = bool(self.polys)

    def contains(self, x: float, y: float) -> bool:
        if not self.active:
            return True
        for (x0, y0, x1, y1), poly in self.polys:
            if x0 <= x <= x1 and y0 <= y <= y1 and point_in_polygon(x, y, poly):
                return True
        return False

    def keeps(self, geometry: dict[str, Any]) -> bool:
        """Points: inside. Polygons: centroid inside. Lines: any of up to 64 sampled vertices inside,
        so a route that crosses the city counts even when its middle lies outside."""
        if not self.active:
            return True
        t = geometry["type"]
        if t in ("LineString", "MultiLineString"):
            pts = all_coords(geometry)
            step = max(1, len(pts) // 64)
            return any(self.contains(p[0], p[1]) for p in pts[::step] + pts[-1:])
        return self.contains(*centroid(geometry))


def assemble_rings(lines: list[Ring]) -> list[Ring]:
    """Join way segments that share end points into closed rings. Segments that never
    close are dropped (best effort, as for multipolygon relations cut by the query)."""
    rings: list[Ring] = []
    open_: list[Ring] = []
    for line in lines:
        if len(line) < 2:
            continue
        if line[0] == line[-1] and len(line) >= 4:
            rings.append(list(line))
        else:
            open_.append(list(line))
    while open_:
        cur = open_.pop(0)
        changed = True
        while cur[0] != cur[-1] and changed:
            changed = False
            for i, seg in enumerate(open_):
                if seg[0] == cur[-1]:
                    cur = cur + seg[1:]
                elif seg[-1] == cur[-1]:
                    cur = cur + seg[-2::-1]
                elif seg[-1] == cur[0]:
                    cur = seg[:-1] + cur
                elif seg[0] == cur[0]:
                    cur = seg[:0:-1] + cur
                else:
                    continue
                open_.pop(i)
                changed = True
                break
        if cur[0] == cur[-1] and len(cur) >= 4:
            rings.append(cur)
    return rings


def build_polygon(outers: list[Ring], inners: list[Ring]) -> dict[str, Any] | None:
    """A Polygon or MultiPolygon from outer and inner rings; each inner ring goes to the
    outer ring that contains its first vertex."""
    if not outers:
        return None
    polys: list[list[Ring]] = [[o] for o in outers]
    for inner in inners:
        x, y = inner[0][0], inner[0][1]
        for poly in polys:
            if point_in_ring(x, y, poly[0]):
                poly.append(inner)
                break
    if len(polys) == 1:
        return {"type": "Polygon", "coordinates": polys[0]}
    return {"type": "MultiPolygon", "coordinates": polys}
