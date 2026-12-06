"""3D Tiles 1.0 point-cloud tileset from RGB LAZ tiles, through py3dtiles.

The tileset is written to a folder (tileset.json plus .pnts files with relative
URIs, positions in ECEF, EPSG:4978) and then stored file by file in the
content-addressed asset storage. The revision gets one asset of kind ``tileset``
whose meta lists every file's relative path, SHA-256 and size; the API serves the
files at /api/v1/projects/{id}/city/tiles/{name}/{path}.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from pyproj import CRS

from ..storage import LocalStorage

MEDIA_TYPES = {".json": "application/json", ".pnts": "application/octet-stream",
               ".b3dm": "application/octet-stream", ".glb": "model/gltf-binary"}


def build_tileset(laz_files: list[Path], out_dir: Path, crs_in: str, jobs: int | None = None) -> Path:
    """Convert the LAZ files into a tileset under out_dir; returns the tileset.json path."""
    from py3dtiles.convert import convert

    out_dir.mkdir(parents=True, exist_ok=True)
    convert([str(p) for p in laz_files], outfolder=out_dir, overwrite=True,
            jobs=jobs or max(1, min(4, (os.cpu_count() or 2) - 1)),
            crs_in=CRS.from_user_input(crs_in), crs_out=CRS.from_epsg(4978), force_crs_in=True,
            rgb=True, use_process_pool=False)
    tileset = out_dir / "tileset.json"
    if not tileset.is_file():
        raise RuntimeError("py3dtiles wrote no tileset.json")
    return tileset


def store_tileset(folder: Path, storage: LocalStorage) -> dict[str, Any]:
    """Store every file of the tileset folder. Returns {"files": {relpath: {sha256, bytes}}, ...}."""
    files: dict[str, dict[str, Any]] = {}
    total = 0
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        stored = storage.put(path)
        rel = path.relative_to(folder).as_posix()
        files[rel] = {"sha256": stored.sha256, "bytes": stored.bytes}
        total += stored.bytes
    if "tileset.json" not in files:
        raise RuntimeError("tileset folder has no tileset.json")
    return {"files": files, "bytes_total": total, "root": "tileset.json", "storage_key": files["tileset.json"]["sha256"]}
