"""Refresh Valencia's plan layers and numbers in PostGIS to plan v0f (PR 157).

d0004 copied the fixture layers and numbers only where they were missing, so the
plan v0e rows stayed in the current revision after plan v0f changed the checked-in
files. This replaces the four plan layers and the transit crossing events of the fixture manifest
and upserts every register number of the plan, green access, capacity, long moves, phases, limits,
impact model, transit and data check areas from data/numbers.json, with the receipts of their call ids. It
keeps the revision and its refs. A rerun writes the same rows again.
"""

import json

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Engine

from ..calllog import calls_by_id, response
from ..db import projects, receipts, revision_layers, revision_numbers
from ..history.commits import record_revision
from ..paths import REPO_ROOT
from ..workflow.store import insert_feature_layer
from . import Skip

PROJECT_ID = "valencia"
LAYER_KEYS = ("plan.districts", "plan.freed_land", "plan.phases", "plan.green_access_gaps", "systems.crossings_events")
NUMBER_PREFIXES = (
    "valencia.plan.", "valencia.plan_capacity.", "valencia.plan_long_moves.", "valencia.plan_phases.",
    "valencia.green.", "valencia.green_access.", "valencia.limits.", "valencia.datacheck.", "valencia.impact.",
    "valencia.transit.",
)


def upgrade(engine: Engine) -> None:
    manifest = json.loads((REPO_ROOT / "data/fixtures.json").read_text(encoding="utf-8"))
    entry = next(p for p in manifest["projects"] if p["project"]["id"] == PROJECT_ID)
    layers = {key: entry["layers"][key] for key in LAYER_KEYS if key in entry["layers"]}
    source_numbers = json.loads((REPO_ROOT / entry["numbers"]).read_text(encoding="utf-8"))["numbers"]
    numbers = [row for row in source_numbers if row["id"].startswith(NUMBER_PREFIXES)]
    if not numbers:
        raise RuntimeError("no plan numbers found in the register")

    call_ids: set[str] = set()
    for layer in layers.values():
        call_ids.update(layer.get("receipt_ids", []))
    for row in numbers:
        call_ids.update(row.get("source", {}).get("call_ids", []))
        if row.get("call_id"):
            call_ids.add(row["call_id"])
    calls = calls_by_id()
    missing = sorted(c for c in call_ids if c not in calls and not c.startswith("src_"))
    if missing:
        raise RuntimeError(f"call ids not in the call log: {missing[:5]}")

    with engine.begin() as connection:
        revision = connection.scalar(
            select(projects.c.current_revision).where(projects.c.id == PROJECT_ID).with_for_update()
        )
        if revision is None:
            raise Skip(f"{PROJECT_ID} has no revision yet")

        for key, layer in layers.items():
            connection.execute(delete(revision_layers).where(
                revision_layers.c.project_id == PROJECT_ID,
                revision_layers.c.revision == revision, revision_layers.c.key == key,
            ))
            insert_feature_layer(connection, PROJECT_ID, revision, key, layer["title"],
                                 layer.get("receipt_ids", []), REPO_ROOT / layer["path"])

        upsert = insert(revision_numbers)
        connection.execute(upsert.on_conflict_do_update(
            index_elements=[revision_numbers.c.project_id, revision_numbers.c.revision, revision_numbers.c.id],
            set_={"entry": upsert.excluded.entry},
        ), [{"project_id": PROJECT_ID, "revision": revision, "id": row["id"], "entry": row} for row in numbers])

        logged = []
        for call_id in sorted(c for c in call_ids if c in calls):
            call = calls[call_id]
            logged.append({
                "project_id": PROJECT_ID, "call_id": call_id, "tool": call["tool"],
                "args": call["args"], "data_version": call.get("data_version"),
                "summary": (response(call) or {}).get("summary"),
                "files": call.get("files", []), "ts_utc": call.get("ts_utc"),
            })
        if logged:
            connection.execute(insert(receipts).on_conflict_do_nothing(), logged)
        record_revision(connection, PROJECT_ID, revision)
