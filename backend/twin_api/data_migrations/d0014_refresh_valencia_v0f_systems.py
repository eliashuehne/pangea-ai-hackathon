"""Publish Valencia's v0f systems, network playback and matching register values."""

import json

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Engine

from ..calllog import calls_by_id, response
from ..db import projects, receipts, revision_assets, revision_layers, revision_numbers
from ..history.commits import record_revision
from ..paths import REPO_ROOT
from ..storage import default_storage
from ..workflow.store import insert_feature_layer
from . import Skip

PROJECT = "valencia"
PLAYBACK = ("network.growth_", "network.growth_strike_")
LAYERS = ("systems.sites", "systems.shelter_routes", "features.utopia") + tuple(
    prefix + suffix for prefix in PLAYBACK for suffix in ("tubes", "crossings", "final")
)
FRAMES = tuple(prefix + "frames" for prefix in PLAYBACK)
PREFIXES = tuple(f"valencia.{area}." for area in (
    "energy", "shade", "shelters", "cool_refuges", "network", "growth", "impact", "features",
))


def upgrade(engine: Engine) -> None:
    manifest = json.loads((REPO_ROOT / "data/fixtures.json").read_text())
    city = next(entry for entry in manifest["projects"] if entry["project"]["id"] == PROJECT)
    register = json.loads((REPO_ROOT / city["numbers"]).read_text())["numbers"]
    numbers = {row["id"]: row for row in register if row["id"].startswith(PREFIXES)}
    if any(not any(key.startswith(prefix) for key in numbers) for prefix in PREFIXES):
        raise ValueError("missing Valencia system register fragment")

    calls = calls_by_id()
    evidence = {cid for key in FRAMES for cid in city["layers"][key]["receipt_ids"]}
    for row in numbers.values():
        evidence.update(row["source"].get("call_ids", []))
        if row["source"].get("call_id"):
            evidence.add(row["source"]["call_id"])
        if row.get("call_id"):
            evidence.add(row["call_id"])
    for key in LAYERS:
        layer = city["layers"][key]
        evidence.update(layer["receipt_ids"])
        for feature in json.loads((REPO_ROOT / layer["path"]).read_text())["features"]:
            evidence.update(feature["properties"].get("call_ids") or [])
            site_receipt = feature["properties"].get("receipt")
            if site_receipt:
                evidence.add(site_receipt)
    logged = []
    for call_id in sorted(evidence):
        call = calls[call_id]
        logged.append({
            "project_id": PROJECT, "call_id": call_id, "tool": call["tool"],
            "args": call["args"], "data_version": call.get("data_version"),
            "summary": (response(call) or {}).get("summary"), "files": call.get("files", []),
            "ts_utc": call.get("ts_utc"),
        })

    with engine.begin() as connection:
        revision = connection.scalar(
            select(projects.c.current_revision).where(projects.c.id == PROJECT).with_for_update()
        )
        if revision is None:
            raise Skip("Valencia has no published revision yet")

        for key in LAYERS:
            layer = city["layers"][key]
            connection.execute(delete(revision_layers).where(
                revision_layers.c.project_id == PROJECT, revision_layers.c.revision == revision,
                revision_layers.c.key == key,
            ))
            insert_feature_layer(connection, PROJECT, revision, key, layer["title"],
                                 layer["receipt_ids"], REPO_ROOT / layer["path"])

        storage = default_storage()
        for key in FRAMES:
            layer = city["layers"][key]
            stored = storage.put(REPO_ROOT / layer["path"])
            asset = insert(revision_assets).values(
                project_id=PROJECT, revision=revision, key=key, kind="json",
                title=layer["title"], storage_key=stored.key, media_type="application/json",
                bytes=stored.bytes, sha256=stored.sha256, receipt_ids=layer["receipt_ids"],
            )
            connection.execute(asset.on_conflict_do_update(
                index_elements=[revision_assets.c.project_id, revision_assets.c.revision, revision_assets.c.key],
                set_={field: asset.excluded[field] for field in
                      ("kind", "title", "storage_key", "media_type", "bytes", "sha256", "receipt_ids")},
            ))

        scope = (revision_numbers.c.project_id == PROJECT, revision_numbers.c.revision == revision)
        existing = connection.scalars(select(revision_numbers.c.id).where(*scope))
        retired = [key for key in existing if key.startswith(PREFIXES) and key not in numbers]
        if retired:
            connection.execute(delete(revision_numbers).where(*scope, revision_numbers.c.id.in_(retired)))
        upsert = insert(revision_numbers)
        connection.execute(upsert.on_conflict_do_update(
            index_elements=[revision_numbers.c.project_id, revision_numbers.c.revision, revision_numbers.c.id],
            set_={"entry": upsert.excluded.entry},
        ), [{"project_id": PROJECT, "revision": revision, "id": key, "entry": row}
            for key, row in numbers.items()])
        if logged:
            connection.execute(insert(receipts).on_conflict_do_nothing(), logged)
        record_revision(connection, PROJECT, revision)
