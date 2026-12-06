"""Merge compatible city grids while preserving the newer grid for each key."""

from typing import Any


def compatible_grid_parts(
    metadata: dict[str, Any],
    document: dict[str, Any],
    older_metadata: dict[str, Any],
    older_document: dict[str, Any],
) -> bool:
    return (
        metadata["frame"] == older_metadata["frame"]
        and metadata["boundary_ref"] == older_metadata["boundary_ref"]
        and document["schema"] == older_document["schema"]
    )


def fill_missing_grids(
    metadata: dict[str, Any], document: dict[str, Any], older_document: dict[str, Any],
) -> set[str]:
    """Fill missing keys and repair the grid manifest. Return the changed parts."""
    grids = document["grids"]
    keys = {grid["key"] for grid in grids}
    added = [grid for grid in older_document["grids"] if grid["key"] not in keys]
    grids.extend(added)
    changed = {"grids"} if added else set()

    manifest = metadata["parts"].get("grids", {})
    receipt_ids = set(manifest.get("receipt_ids", []))
    receipt_ids.update(call_id for grid in grids for call_id in grid["receipt_ids"])
    updated = {**manifest, "count": len(grids), "receipt_ids": sorted(receipt_ids)}
    if updated != manifest:
        metadata["parts"]["grids"] = updated
        changed.add("meta")
    return changed
