"""Recompute the comparisons of a stored revision into a JSON file.

Reads only what the revision stores: the ``grid.flood`` GeoTIFF from
``revision_assets`` (through twin_api.storage) and the ``grids`` and ``meta``
city parts of ``revision_city_parts``. It never needs the LAZ inbox.

Usage: uv run --project backend python -m twin_api.agreement \
    --project valencia --revision 3 --out data/agreement/valencia.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from sqlalchemy import select


def main() -> int:
    parser = argparse.ArgumentParser(prog="twin_api.agreement")
    parser.add_argument("--project", required=True)
    parser.add_argument("--revision", type=int, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    from ..db import create_database_engine, database_url, revision_assets, revision_city_parts
    from ..storage import default_storage

    url = database_url()
    if url is None:
        print("DATABASE_URL is not set", file=sys.stderr)
        return 1
    engine = create_database_engine(url)
    try:
        with engine.connect() as connection:
            parts = dict(connection.execute(
                select(revision_city_parts.c.part, revision_city_parts.c.body).where(
                    revision_city_parts.c.project_id == args.project,
                    revision_city_parts.c.revision == args.revision)
            ).all())
            assets = connection.execute(
                select(revision_assets.c.key, revision_assets.c.storage_key, revision_assets.c.receipt_ids)
                .where(revision_assets.c.project_id == args.project,
                       revision_assets.c.revision == args.revision,
                       revision_assets.c.kind == "grid")
            ).all()
    finally:
        engine.dispose()

    grids_part = json.loads(parts["grids"]) if "grids" in parts else {"grids": []}
    meta_part = json.loads(parts["meta"]) if "meta" in parts else {}
    storage = default_storage()
    pangeai_grids = {}
    for asset in assets:
        path = storage.path(asset.storage_key)
        if path.is_file():
            pangeai_grids[asset.key] = (path, list(asset.receipt_ids))
    from .stage import compare_revision

    comparisons, skipped = compare_revision(
        pangeai_grids=pangeai_grids, city_grids=grids_part["grids"],
        frame_origin=(meta_part.get("frame") or {}).get("origin"))
    for line in skipped:
        print(f"skipped: {line}", file=sys.stderr)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(
        {"comparisons": [c.model_dump(mode="json") for c in comparisons]}, indent=1) + "\n")
    print(f"{len(comparisons)} comparisons written to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
