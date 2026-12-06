"""Import the official Valencia LAZ files placed in the worker's local inbox."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import laspy
from pyproj import CRS

from ..opendata.fetch import SourceReceipt, make_call_id
from ..storage import LocalStorage
from .dtm import ground_grid
from .tiles import build_tileset, store_tileset

CRS_IN = "EPSG:25830"
TILE_NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]*\.laz", re.IGNORECASE)
ATTRIBUTION = "Obra derivada de LiDAR-PNOA-cob3 2022-2025 CC-BY 4.0 scne.es"


def import_tiles(
    inbox: Path, workdir: Path, storage: LocalStorage,
    frame_origin: dict[str, float], extent: list[float],
) -> tuple[list[dict[str, Any]], list[SourceReceipt], dict[str, Any]]:
    manifest = json.loads((inbox / "manifest.json").read_text(encoding="utf-8"))
    files = manifest.get("files") if isinstance(manifest, dict) else None
    if not isinstance(files, list) or not files:
        raise ValueError("LiDAR manifest must list at least one file")

    candidates: list[tuple[Path, str]] = []
    names: set[str] = set()
    for entry in files:
        name = entry.get("name") if isinstance(entry, dict) else None
        catalog_id = entry.get("catalog_id") if isinstance(entry, dict) else None
        if not isinstance(name, str) or not TILE_NAME.fullmatch(name):
            raise ValueError("LiDAR manifest contains an invalid LAZ file name")
        if not isinstance(catalog_id, str) or not catalog_id.isascii() or not catalog_id.isdecimal():
            raise ValueError(f"{name}: expected a numeric CNIG catalog ID")
        path = inbox / name
        if name.lower() in names or path.is_symlink() or not path.is_file():
            raise ValueError(f"{name}: expected a unique local LAZ file")
        with laspy.open(path) as reader:
            crs = reader.header.parse_crs()
            horizontal = crs.sub_crs_list[0] if crs and crs.is_compound else crs
            if horizontal is None or not horizontal.equals(CRS.from_user_input(CRS_IN)):
                raise ValueError(f"{name}: expected ETRS89 / UTM zone 30N ({CRS_IN})")
            if not reader.header.point_count or not {"red", "green", "blue"}.issubset(
                reader.header.point_format.dimension_names
            ):
                raise ValueError(f"{name}: expected a non-empty point cloud with RGB values")
        names.add(name.lower())
        candidates.append((path, catalog_id))

    raw: list[dict[str, Any]] = []
    receipts: list[SourceReceipt] = []
    paths: list[Path] = []
    inputs = workdir / "inputs"
    inputs.mkdir(parents=True)
    for path, catalog_id in candidates:
        stored = storage.put(path)
        snapshot = inputs / path.name
        snapshot.symlink_to(storage.path(stored.key).resolve())
        paths.append(snapshot)
        url = f"https://centrodedescargas.cnig.es/CentroDescargas/detalleArchivo?sec={catalog_id}"
        args = {"url": url, "filename": path.name, "method": "manual_browser_download"}
        receipt = SourceReceipt(
            call_id=make_call_id("cnig-pnoa-lidar", args, stored.sha256),
            source="cnig-pnoa-lidar", tool="manual_laz_import", args=args,
            status="finished", http_status=None, sha256=stored.sha256, bytes=stored.bytes,
            license="CC-BY-4.0", attribution=ATTRIBUTION, summary="Local CNIG LAZ tile",
            ts_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            files=[{"name": path.name, "storage_key": stored.key, "sha256": stored.sha256, "bytes": stored.bytes}],
        )
        receipts.append(receipt)
        raw.append({
            "key": f"lidar.raw.{path.stem.lower()}", "kind": "lidar_raw", "title": path.name,
            "media_type": "application/octet-stream", "receipt_ids": [receipt.call_id],
            "storage_key": stored.key, "sha256": stored.sha256, "bytes": stored.bytes,
            "meta": {"crs": CRS_IN, "url": url, "attribution": ATTRIBUTION},
        })
    ids = [receipt.call_id for receipt in receipts]
    terrain = ground_grid(paths, CRS_IN, frame_origin, extent, ids, ATTRIBUTION, fill_missing=False)
    if terrain is None:
        raise ValueError("None of the downloaded tiles contains ground points inside the city extent")
    out = workdir / "tiles"
    build_tileset(paths, out, CRS_IN)
    tiles = store_tileset(out, storage)
    return [*raw, {
        "key": "tiles.lidar", "kind": "tileset", "title": "PNOA LiDAR point cloud",
        "media_type": "application/json", "receipt_ids": ids,
        "storage_key": tiles["storage_key"], "sha256": tiles["storage_key"],
        "bytes": tiles["bytes_total"],
        "meta": {**tiles, "crs": "EPSG:4978", "attribution": ATTRIBUTION},
    }], receipts, terrain
