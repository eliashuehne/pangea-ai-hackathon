"""Import Valencia's checked-in plan v0e files once as the proposals/v0e branch.

Reads plan/districts.geojson, plan/freed_land.geojson, plan/moves.json and
plan/plan_meta.json, commits them onto proposals/v0e branched from Valencia's
baseline commit, and selects proposals/v0e when projects.selected_proposal is unset.
Idempotent: a rerun writes nothing if proposals/v0e already exists.
"""

from __future__ import annotations

import json

from sqlalchemy import select, update
from sqlalchemy.engine import Engine

from ..db import projects
from ..history import query
from ..history.commits import BASELINE, Author, commit_state
from ..paths import REPO_ROOT
from . import Skip

PROJECT_ID = "valencia"
BRANCH = "proposals/v0e"
AUTHOR = Author("pipeline", "v0e import")


def upgrade(engine: Engine) -> None:
    districts_path = REPO_ROOT / "plan/districts.geojson"
    freed_path = REPO_ROOT / "plan/freed_land.geojson"
    if not districts_path.is_file() or not freed_path.is_file():
        raise Skip("no plan/ v0e GeoJSON files checked in")

    districts = json.loads(districts_path.read_text(encoding="utf-8"))
    freed = json.loads(freed_path.read_text(encoding="utf-8"))
    moves_path = REPO_ROOT / "plan/moves.json"
    meta_path = REPO_ROOT / "plan/plan_meta.json"

    receipt_ids: set[str] = set()
    for doc in (districts, freed):
        plan_info = doc.get("plan") or {}
        for call_id in (plan_info.get("sources") or {}).values():
            if isinstance(call_id, str) and call_id:
                receipt_ids.add(call_id)
        for call_id in plan_info.get("save_shapes_calls") or ():
            if isinstance(call_id, str) and call_id:
                receipt_ids.add(call_id)

    def _features(doc: dict) -> list[dict]:
        out = []
        for idx, feat in enumerate(doc.get("features") or ()):
            props = dict(feat.get("properties") or {})
            if feat.get("id") is not None:
                props.setdefault("id", str(feat["id"]))
            else:
                props.setdefault("id", f"f-{idx}")
            out.append({"geometry": feat.get("geometry"), "properties": props})
        return out

    blobs: dict[str, tuple[bytes, str]] = {}
    if moves_path.is_file():
        blobs["blobs/plan.moves"] = (moves_path.read_bytes(), "application/json")
    if meta_path.is_file():
        blobs["blobs/plan.meta"] = (meta_path.read_bytes(), "application/json")

    with engine.begin() as connection:
        row = connection.execute(
            select(projects.c.id, projects.c.selected_proposal).where(projects.c.id == PROJECT_ID)
        ).first()
        if row is None:
            raise Skip(f"no {PROJECT_ID} project")
        baseline_ref = query.get_ref(connection, PROJECT_ID, BASELINE)
        if baseline_ref is None:
            raise Skip(f"{PROJECT_ID} has no baseline commit yet")
        existing = query.get_ref(connection, PROJECT_ID, BRANCH)
        if existing is None:
            base = bytes(baseline_ref["commit_hash"])
            commit_state(
                connection,
                PROJECT_ID,
                BRANCH,
                base,
                layers={
                    "plan.districts": _features(districts),
                    "plan.freed_land": _features(freed),
                },
                blobs=blobs,
                author=AUTHOR,
                message="Import Valencia v0e housing plan",
                receipt_ids=sorted(receipt_ids),
            )
        if row.selected_proposal is None:
            connection.execute(
                update(projects).where(projects.c.id == PROJECT_ID).values(selected_proposal=BRANCH)
            )
