"""PNOA orthophotos of IGN Spain for the ground of Spanish projects.

The Plan Nacional de Ortofotografia Aerea (PNOA, IGN Spain, CC BY 4.0) serves aerial
photos through the WMS https://www.ign.es/wms-inspire/pnoa-ma, layer
OI.OrthoimageCoverage. Probed on 2026-12-06: formats image/jpeg, image/png and
image/tiff; CRS EPSG:4326 (WMS 1.3.0 axis order latitude, longitude), EPSG:3857 and
EPSG:25830; MaxWidth and MaxHeight 4096; native resolution about 15 to 25 cm in Valencia.

For a project whose bbox centre lies in Spain the adapter requests JPEG images in
EPSG:4326, coarsest first:

1. ``far.jpg``: the bbox with a margin of 50% of its width and height on each side,
   at most 2048 pixels on the long side.
2. ``city.jpg``: the bbox, at most 4096 pixels on the long side.
3. ``core_r<row>_c<col>.jpg``: a grid of 0.25 m/px images over a rectangle of
   ``core_km`` x ``core_lat_km`` around the bbox centre, rows from north to south
   and columns from west to east, each at most 4096 x 4096 pixels.

The images and an ``ortho`` city part in the format of ``data/city/valencia/ortho.json``
(twin_api.city.models.CityOrtho) are returned in ``AdapterResult.city_parts``; the
pipeline uses them in place of the Sentinel-2 image. The photos show the ground; no
number comes from them.

A WMS error comes back as XML with HTTP 200, so every answer must start with the
JPEG marker FF D8; an answer that does not is skipped with a note. Downloads stop at
``max_bytes``; the remaining images are skipped with a note.

Standard library only.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import date
from typing import Any

from .base import AdapterResult, Context
from .fetch import FetchError, SourceReceipt

URL = "https://www.ign.es/wms-inspire/pnoa-ma"
LAYER = "OI.OrthoimageCoverage"
SOURCE = "ign-pnoa"
TOOL = "wms_getmap"
LICENSE = "CC BY 4.0"
ATTRIBUTION = "PNOA CC BY 4.0 scne.es"
MAX_PX = 4096
FAR_PX = 2048
FAR_MARGIN = 0.5
CORE_M_PER_PX = 0.25
MAX_DOWNLOAD_BYTES = 120 * 1024 * 1024
# The same local frame as twin_api.city.build.Frame.
M_PER_DEG_LAT = 110_574.0
M_PER_DEG_LON_EQUATOR = 111_320.0

# Rough outline of mainland Portugal (lon, lat), inside the mainland Spain box.
_PORTUGAL = [
    (-8.87, 41.87), (-8.65, 42.05), (-8.2, 42.15), (-8.08, 42.05), (-7.9, 41.86), (-7.2, 41.98),
    (-6.6, 41.95), (-6.19, 41.58), (-6.93, 41.03), (-6.8, 40.3), (-7.0, 39.67), (-7.53, 39.66),
    (-7.04, 38.87), (-7.3, 38.4), (-6.95, 38.2), (-7.3, 37.8), (-7.51, 37.2), (-7.4, 37.17),
    (-8.99, 36.95), (-9.6, 38.7), (-9.0, 41.0),
]
# Rough line of the French border along the Pyrenees (lon, lat), west to east.
_PYRENEES = [
    (-1.78, 43.37), (-1.4, 43.25), (-0.7, 42.9), (0.0, 42.7), (0.7, 42.85), (1.45, 42.6),
    (1.73, 42.5), (1.95, 42.43), (2.7, 42.4), (3.17, 42.43), (3.4, 42.43),
]
_ANDORRA = (1.40, 42.42, 1.80, 42.67)
_MAINLAND = (-9.4, 36.0, 3.4, 43.8)
_ISLANDS = [
    (1.1, 38.6, 4.4, 40.1),       # Balearic Islands
    (-18.2, 27.6, -13.3, 29.5),   # Canary Islands
    (-5.4, 35.85, -5.25, 35.93),  # Ceuta
    (-3.0, 35.25, -2.9, 35.33),   # Melilla
]


def _in_box(lon: float, lat: float, box: tuple[float, float, float, float]) -> bool:
    return box[0] <= lon <= box[2] and box[1] <= lat <= box[3]


def _in_polygon(lon: float, lat: float, ring: list[tuple[float, float]]) -> bool:
    inside = False
    j = len(ring) - 1
    for i, (xi, yi) in enumerate(ring):
        xj, yj = ring[j]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def _border_lat(lon: float) -> float:
    """Latitude of the French border at ``lon`` (linear between the points of _PYRENEES)."""
    for (x0, y0), (x1, y1) in zip(_PYRENEES, _PYRENEES[1:]):
        if x0 <= lon <= x1:
            return y0 + (y1 - y0) * (lon - x0) / (x1 - x0)
    return _PYRENEES[-1][1]


def in_spain(lon: float, lat: float) -> bool:
    """Whether a point lies in a rough outline of Spain (mainland, Balearics, Canaries,
    Ceuta, Melilla), without Portugal, Andorra and France. Good to some kilometres."""
    if any(_in_box(lon, lat, box) for box in _ISLANDS):
        return True
    if not _in_box(lon, lat, _MAINLAND):
        return False
    if _in_polygon(lon, lat, _PORTUGAL) or _in_box(lon, lat, _ANDORRA):
        return False
    if lon >= _PYRENEES[0][0] and lat > _border_lat(lon):
        return False
    return True


@dataclass
class Image:
    """One GetMap request of the plan."""

    file: str
    bounds: tuple[float, float, float, float]  # west, south, east, north
    width: int
    height: int
    m_per_px: float

    def params(self) -> dict[str, str]:
        west, south, east, north = self.bounds
        return {
            "SERVICE": "WMS", "VERSION": "1.3.0", "REQUEST": "GetMap", "LAYERS": LAYER, "STYLES": "",
            "CRS": "EPSG:4326", "BBOX": ",".join(_num(v) for v in (south, west, north, east)),
            "WIDTH": str(self.width), "HEIGHT": str(self.height), "FORMAT": "image/jpeg",
        }

    def request(self) -> str:
        return URL + "?" + "&".join(f"{k}={v}" for k, v in self.params().items())


def _num(v: float) -> str:
    return f"{v:.7f}".rstrip("0").rstrip(".")


def _r7(v: float) -> float:
    return round(v, 7)


def _fit(name: str, bounds: tuple[float, float, float, float], max_px: int, mx: float) -> Image:
    """An image of ``bounds`` with at most ``max_px`` pixels on its long side."""
    west, south, east, north = (_r7(v) for v in bounds)
    w_m, h_m = (east - west) * mx, (north - south) * M_PER_DEG_LAT
    res = max(w_m, h_m) / max_px
    width = max(1, min(max_px, round(w_m / res)))
    height = max(1, min(max_px, round(h_m / res)))
    return Image(name, (west, south, east, north), width, height, round(w_m / width, 2))


def plan(bbox: list[float], core_km: float = 3.0, core_lat_km: float = 2.0,
         focus: tuple[float, float] | None = None) -> list[Image]:
    """The GetMap requests for a bbox (west, south, east, north), coarsest first.

    The 25 cm core is a ``core_km`` x ``core_lat_km`` rectangle centred on ``focus``
    (the densest built-up area) when given, otherwise on the bbox centre, tiled by
    full-size ``MAX_PX`` images."""
    west, south, east, north = bbox
    if not (east > west and north > south):
        raise ValueError(f"bbox {bbox} is empty")
    lon0, lat0 = focus if focus else ((west + east) / 2, (south + north) / 2)
    mx = M_PER_DEG_LON_EQUATOR * math.cos(math.radians(lat0))
    dx, dy = (east - west) * FAR_MARGIN, (north - south) * FAR_MARGIN
    images = [
        _fit("far.jpg", (west - dx, max(-90.0, south - dy), east + dx, min(90.0, north + dy)), FAR_PX, mx),
        _fit("city.jpg", (west, south, east, north), MAX_PX, mx),
    ]
    lon_px = math.ceil(core_km * 1000 / CORE_M_PER_PX)
    lat_px = math.ceil(core_lat_km * 1000 / CORE_M_PER_PX)
    cols = max(1, math.ceil(lon_px / MAX_PX))
    rows = max(1, math.ceil(lat_px / MAX_PX))
    tile_lon_px = MAX_PX if lon_px >= MAX_PX else lon_px
    tile_lat_px = MAX_PX if lat_px >= MAX_PX else lat_px
    tile_lon = tile_lon_px * CORE_M_PER_PX / mx
    tile_lat = tile_lat_px * CORE_M_PER_PX / M_PER_DEG_LAT
    cw, cn = lon0 - cols * tile_lon / 2, lat0 + rows * tile_lat / 2
    for row in range(rows):
        for col in range(cols):
            bounds = (_r7(cw + col * tile_lon), _r7(cn - (row + 1) * tile_lat),
                      _r7(cw + (col + 1) * tile_lon), _r7(cn - row * tile_lat))
            m_per_px = round((bounds[2] - bounds[0]) * mx / tile_lon_px, 3)
            images.append(Image(f"core_r{row}_c{col}.jpg", bounds, tile_lon_px, tile_lat_px, m_per_px))
    return images


def is_jpeg(data: bytes) -> bool:
    return data[:2] == b"\xff\xd8"


class PnoaOrthoAdapter:
    """PNOA aerial photos of IGN Spain for projects in Spain (no PangeAI layer has them)."""

    key = "pnoa"
    title = "PNOA orthophotos (Spain)"
    needs_exports = True  # centres the 25 cm core on the densest buildings (pipeline.built_focus)
    replaces: tuple[str, ...] = ()

    def __init__(self, core_km: float = 3.0, core_lat_km: float = 2.0,
                 max_bytes: int = MAX_DOWNLOAD_BYTES) -> None:
        self.core_km = core_km
        self.core_lat_km = core_lat_km
        self.max_bytes = max_bytes

    def run(self, ctx: Context) -> AdapterResult:
        result = AdapterResult()
        west, south, east, north = ctx.bbox
        lon0, lat0 = (west + east) / 2, (south + north) / 2
        if not in_spain(lon0, lat0):
            result.skipped.append("not in Spain")
            return result

        done: list[tuple[Image, SourceReceipt]] = []
        images = plan(ctx.bbox, self.core_km, self.core_lat_km, ctx.focus)
        total = 0
        for i, image in enumerate(images):
            if total >= self.max_bytes:
                rest = ", ".join(im.file for im in images[i:])
                result.skipped.append(f"download cap of {self.max_bytes / 1e6:.0f} MB reached after "
                                      f"{total / 1e6:.0f} MB; not fetched: {rest}")
                break
            try:
                data, receipt = ctx.fetcher.fetch(
                    SOURCE, TOOL, URL, params=image.params(), license=LICENSE, attribution=ATTRIBUTION,
                    name=image.file,
                    summary=f"PNOA orthophoto {image.file}, {image.width} x {image.height} px, "
                            f"{image.m_per_px:g} m/px")
            except FetchError as exc:
                result.skipped.append(f"{image.file}: {exc}")
                continue
            result.receipts.append(receipt)
            total += len(data)
            if not is_jpeg(data):
                snippet = data[:200].decode("utf-8", "replace").replace("\n", " ").strip()
                result.skipped.append(f"{image.file}: the WMS answered with no JPEG ({snippet})")
                continue
            result.city_parts[f"ortho/{image.file}"] = data
            done.append((image, receipt))

        if not done:
            result.skipped.append("no PNOA image could be fetched")
            return result
        core = [im for im, _ in done if im.file.startswith("core_")]
        result.city_parts["ortho"] = (json.dumps(self._part(done, core, ctx.focus is not None), separators=(",", ":")) + "\n").encode()
        return result

    def _part(self, done: list[tuple[Image, SourceReceipt]], core: list[Image],
              focused: bool = False) -> dict[str, Any]:
        core_note = (f" The core is {len(core)} images of {core[0].m_per_px:g} m pixels over about "
                     f"{self.core_km:g} km x {self.core_lat_km:g} km around "
                     f"{'the densest built-up area' if focused else 'the bbox centre'}." if core else "")
        return {
            "schema": 1,
            "source": f"IGN Spain (Instituto Geografico Nacional), WMS {URL}, layer {LAYER}",
            "licence": "CC BY 4.0 scne.es",
            "attribution": ATTRIBUTION,
            "fetched": date.today().isoformat(),
            "note": ("Aerial photos (PNOA orthoimagery, IGN Spain) requested as JPEG in EPSG:4326 for the "
                     "project bbox." + core_note + " They are a picture of the ground, not a data source: "
                     "no number in the twin comes from them. Images are served at "
                     "/api/v1/projects/{id}/city/ortho/{file}, coarsest first."),
            "receipt_ids": [r.call_id for _, r in done],
            "images": [{
                "file": im.file,
                "bounds_lonlat": list(im.bounds),
                "width": im.width,
                "height": im.height,
                "m_per_px": im.m_per_px,
                "request": im.request(),
            } for im, _ in done],
        }
