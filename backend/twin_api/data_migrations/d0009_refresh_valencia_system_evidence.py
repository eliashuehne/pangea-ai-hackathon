"""Refresh the checked Valencia system sites, numbers, and receipts in PostGIS.

The checked-in layer excludes ground solar outside the authoritative
boundary and carries the transit verification results. Keep the
existing city revision and proposal refs.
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
LAYER_KEY = "systems.sites"
NUMBER_PREFIXES = ("valencia.energy.", "valencia.transit.", "valencia.bonus.", "valencia.impact.")


def upgrade(engine: Engine) -> None:
    manifest = json.loads((REPO_ROOT / "data/fixtures.json").read_text(encoding="utf-8"))
    entry = next(p for p in manifest["projects"] if p["project"]["id"] == PROJECT_ID)
    layer = entry["layers"][LAYER_KEY]
    layer_path = REPO_ROOT / layer["path"]
    sites = json.loads(layer_path.read_text(encoding="utf-8"))["features"]
    source_numbers = json.loads((REPO_ROOT / entry["numbers"]).read_text(encoding="utf-8"))["numbers"]
    numbers = [row for row in source_numbers if row["id"].startswith(NUMBER_PREFIXES)]

    call_ids = {f["properties"]["receipt"] for f in sites if f["properties"].get("receipt")}
    for row in numbers:
        call_ids.update(row["source"].get("call_ids", []))
        if row.get("call_id"):
            call_ids.add(row["call_id"])
    calls = calls_by_id()

    with engine.begin() as connection:
        revision = connection.scalar(
            select(projects.c.current_revision).where(projects.c.id == PROJECT_ID).with_for_update()
        )
        if revision is None:
            raise Skip(f"{PROJECT_ID} has no revision yet")

        connection.execute(delete(revision_layers).where(
            revision_layers.c.project_id == PROJECT_ID,
            revision_layers.c.revision == revision, revision_layers.c.key == LAYER_KEY,
        ))
        insert_feature_layer(connection, PROJECT_ID, revision, LAYER_KEY, layer["title"],
                             layer.get("receipt_ids", []), layer_path)

        upsert = insert(revision_numbers)
        connection.execute(upsert.on_conflict_do_update(
            index_elements=[revision_numbers.c.project_id, revision_numbers.c.revision, revision_numbers.c.id],
            set_={"entry": upsert.excluded.entry},
        ), [{"project_id": PROJECT_ID, "revision": revision, "id": row["id"], "entry": row} for row in numbers])

        logged = []
        for call_id in sorted(call_ids):
            call = calls[call_id]
            logged.append({
                "project_id": PROJECT_ID, "call_id": call_id, "tool": call["tool"],
                "args": call["args"], "data_version": call.get("data_version"),
                "summary": (response(call) or {}).get("summary"),
                "files": call.get("files", []), "ts_utc": call.get("ts_utc"),
            })
        connection.execute(insert(receipts).on_conflict_do_nothing(), logged)
        record_revision(connection, PROJECT_ID, revision)
