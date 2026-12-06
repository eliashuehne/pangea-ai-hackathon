"""Grid exports of an import as revision assets.

After the import steps, every finished export_grid result is checked against its
own payload (a GeoTIFF with the payload's width, height and bands, georeferenced in
EPSG:4326) and copied into content-addressed storage (twin_api.storage). The records
go into revision_assets with the revision (store.publish_revision). A grid that
fails the check is skipped with a reason; it never fails the import.
"""

from __future__ import annotations

import re
import struct
from pathlib import Path
from typing import Any

from ..grid import read_tags
from ..pangeai.toolkit import ToolResult
from ..storage import LocalStorage, default_storage
from .recipe import Step

GRID_MEDIA_TYPE = "image/tiff"
_DESCRIPTION = re.compile(r'<Item name="DESCRIPTION" sample="(\d+)" role="description">([^<]*)</Item>')


class InvalidGrid(ValueError):
    pass


def _epsg(geokeys: tuple[int, ...]) -> int | None:
    # GeoKeyDirectory: header of 4 shorts, then (key, location, count, value) entries.
    found = {}
    for i in range(4, len(geokeys) - 3, 4):
        key, location, _count, value = geokeys[i:i + 4]
        if location == 0:
            found[key] = value
    return found.get(3072) or found.get(2048)  # projected, then geographic CRS


def validate_grid(path: Path, payload: dict[str, Any]) -> dict[str, Any]:
    """Return the asset meta of an export_grid GeoTIFF, or raise InvalidGrid."""
    try:
        data = Path(path).read_bytes()
    except OSError as exc:
        raise InvalidGrid(f"cannot read file: {exc.strerror or exc}") from None
    if data[:4] not in (b"II*\0", b"MM\0*"):
        raise InvalidGrid("not a GeoTIFF (no TIFF header)")
    try:
        _bo, tags = read_tags(data)
    except (struct.error, KeyError, IndexError, UnicodeError) as exc:
        raise InvalidGrid(f"unreadable TIFF directory: {exc}") from None

    width, height = tags.get(256, (0,))[0], tags.get(257, (0,))[0]
    samples = tags.get(277, (1,))[0]
    bands = payload.get("bands") or []
    if (width, height) != (payload.get("width"), payload.get("height")):
        raise InvalidGrid(f"size {width}x{height} differs from the payload's "
                          f"{payload.get('width')}x{payload.get('height')}")
    if samples != len(bands):
        raise InvalidGrid(f"{samples} bands in the file, {len(bands)} in the payload")
    names = [None] * samples
    for sample, name in _DESCRIPTION.findall(str(tags.get(42112, ""))):
        if int(sample) < samples:
            names[int(sample)] = name
    if any(names) and names != [b.get("layer") for b in bands]:
        raise InvalidGrid("band names differ from the payload's layers")

    offsets = tags.get(324) or tags.get(273)
    counts = tags.get(325) or tags.get(279)
    if not offsets or not counts or any(o + c > len(data) for o, c in zip(offsets, counts)):
        raise InvalidGrid("pixel data missing or truncated")

    scale, tie, geokeys = tags.get(33550), tags.get(33922), tags.get(34735)
    if not scale or not tie or len(tie) < 6 or not geokeys:
        raise InvalidGrid("not georeferenced (no pixel scale, tie point or GeoKeys)")
    epsg = _epsg(geokeys)
    if epsg != 4326:
        raise InvalidGrid(f"coordinate system EPSG:{epsg} is not EPSG:4326")
    sx, sy = scale[0], scale[1]
    west = tie[3] - tie[0] * sx
    north = tie[4] + tie[1] * sy
    east, south = west + width * sx, north - height * sy
    if not (sx > 0 and sy > 0 and -180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise InvalidGrid("extent outside longitude and latitude bounds")

    return {
        "width": width,
        "height": height,
        "cell_m": payload.get("cell_m"),
        "crs": "EPSG:4326",
        "extent": {"west": west, "south": south, "east": east, "north": north},
        "nodata": tags.get(42113) or None,
        "bands": [{"layer": b.get("layer"), "unit": b.get("unit"), "aggregation": b.get("aggregation")}
                  for b in bands],
    }


def collect(steps: list[Step], results: dict[str, ToolResult],
            storage: LocalStorage | None = None) -> tuple[list[dict[str, Any]], list[str]]:
    """Validate and store the grid exports. Returns (asset records, skip reasons)."""
    storage = storage or default_storage()
    assets: list[dict[str, Any]] = []
    skipped: list[str] = []
    for step in steps:
        result = results.get(step.key)
        if step.tool != "export_grid" or result is None:
            continue
        tifs = [f for f in result.files if f.suffix.lower() in (".tif", ".tiff")]
        try:
            if not tifs:
                raise InvalidGrid("no GeoTIFF downloaded")
            meta = validate_grid(tifs[0], result.payload or {})
            stored = storage.put(tifs[0])
        except (InvalidGrid, OSError) as exc:
            skipped.append(f"{step.title} (grid file): {exc}")
            continue
        assets.append({
            "key": step.key,
            "kind": "grid",
            "title": step.title,
            "storage_key": stored.key,
            "media_type": GRID_MEDIA_TYPE,
            "bytes": stored.bytes,
            "sha256": stored.sha256,
            "receipt_ids": [result.call_id] if result.call_id else [],
            "meta": meta,
        })
    return assets, skipped
