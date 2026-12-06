"""Resolve selected proposals and read plan.* layers from proposal commits."""

from __future__ import annotations

from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.engine import Connection

from ..db import projects, refs
from ..history import query
from ..history.commits import PROPOSAL_PREFIX


def _proposal_rank(name: str) -> int:
    if name.startswith(f"{PROPOSAL_PREFIX}quick-"):
        return 0
    if name.startswith(f"{PROPOSAL_PREFIX}smart-"):
        return 1
    if name == f"{PROPOSAL_PREFIX}v0e":
        return 2
    if name.startswith(f"{PROPOSAL_PREFIX}save-city-"):
        return 3
    if name.startswith(f"{PROPOSAL_PREFIX}auto-"):
        return 4
    return 5


def resolve_selected_proposal(
    connection: Connection,
    project_id: str,
    requested: str | None = None,
) -> tuple[str, bytes] | None:
    """Return ``(ref_or_commit, commit_hash)`` for the active or requested proposal."""
    if requested:
        try:
            return requested, query.resolve(connection, project_id, requested)
        except (query.NotFound, query.Ambiguous):
            return None

    selected = connection.scalar(
        select(projects.c.selected_proposal).where(projects.c.id == project_id)
    )
    if selected:
        try:
            return selected, query.resolve(connection, project_id, selected)
        except (query.NotFound, query.Ambiguous):
            pass

    rows = connection.execute(
        select(refs.c.name, refs.c.commit_hash, refs.c.updated_at)
        .where(
            refs.c.project_id == project_id,
            refs.c.kind == "branch",
            refs.c.name.like(f"{PROPOSAL_PREFIX}%"),
        )
        .order_by(desc(refs.c.updated_at), refs.c.name)
    ).all()
    if not rows:
        return None
    best = min(rows, key=lambda r: (_proposal_rank(r.name), -(r.updated_at.timestamp() if r.updated_at else 0.0), r.name))
    return best.name, bytes(best.commit_hash)


def _synthesize_from_save_city(
    connection: Connection,
    project_id: str,
    commit: bytes,
    key: str,
) -> dict[str, Any] | None:
    """Map legacy save-city.* proposal layers onto plan.districts / plan.freed_land."""
    if key == "plan.districts":
        housing = query.layer_geojson(connection, project_id, commit, "save-city.housing")
        if not housing:
            return None
        feats = [f for f in housing.get("features") or () if (f.get("properties") or {}).get("action") == "receive"]
        return {"type": "FeatureCollection", "features": feats} if feats else None
    if key == "plan.freed_land":
        features: list[dict[str, Any]] = []
        housing = query.layer_geojson(connection, project_id, commit, "save-city.housing")
        if housing:
            for f in housing.get("features") or ():
                if (f.get("properties") or {}).get("action") == "move_from":
                    props = dict(f.get("properties") or {})
                    props.setdefault("new_use", "freed land")
                    features.append({"type": "Feature", "id": f.get("id"), "geometry": f.get("geometry"), "properties": props})
        parks = query.layer_geojson(connection, project_id, commit, "save-city.parks")
        if parks:
            for f in parks.get("features") or ():
                props = dict(f.get("properties") or {})
                props.setdefault("new_use", "park")
                features.append({"type": "Feature", "id": f.get("id"), "geometry": f.get("geometry"), "properties": props})
        return {"type": "FeatureCollection", "features": features} if features else None
    step_map = {
        "plan.crossings": "save-city.roads",
        "plan.parks": "save-city.parks",
        "plan.hardened_lines": "save-city.transmission",
        "plan.shelters": "save-city.shelters",
        "plan.plantings": "save-city.heat",
    }
    if legacy := step_map.get(key):
        return query.layer_geojson(connection, project_id, commit, legacy)
    return None


def get_plan_layer(
    connection: Connection,
    project_id: str,
    key: str,
    *,
    proposal: str | None = None,
) -> dict[str, Any] | None:
    """Read a ``plan.*`` layer from the requested or selected proposal commit."""
    resolved = resolve_selected_proposal(connection, project_id, proposal)
    if resolved is None:
        return None
    _, commit = resolved
    direct = query.layer_geojson(connection, project_id, commit, key)
    if direct is not None:
        return direct
    return _synthesize_from_save_city(connection, project_id, commit, key)
