"""Database writes of the project workflow: projects, jobs, receipts and revisions."""

from __future__ import annotations

import json
import logging
import re
import unicodedata
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import func, insert, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import Connection, Engine

from ..city.grid_parts import compatible_grid_parts, fill_missing_grids
from ..db import (
    project_jobs,
    projects,
    receipts,
    revision_assets,
    revision_city_parts,
    revision_layers,
    revision_comparisons,
    revision_numbers,
    revisions,
)
from ..history.commits import record_revision
from ..pangeai.toolkit import ToolResult

log = logging.getLogger(__name__)

FEATURE_BATCH = 2000


def slugify(name: str) -> str:
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")[:40] or "project"


def new_project_id(connection: Connection, name: str) -> str:
    base = slugify(name)
    taken = set(connection.scalars(
        select(projects.c.id).where(projects.c.id.op("~")(f"^{re.escape(base)}(-[0-9]+)?$"))
    ))
    if base not in taken:
        return base
    n = 2
    while f"{base}-{n}" in taken:
        n += 1
    return f"{base}-{n}"


def create_job(connection: Connection, project_id: str, kind: str) -> str:
    job_id = uuid.uuid4().hex
    connection.execute(insert(project_jobs).values(id=job_id, project_id=project_id, kind=kind, state="queued"))
    return job_id


def _claim_job(engine: Engine, project_id: str, job_id: str, *, kind: str, status: str) -> bool:
    with engine.begin() as connection:
        project = connection.scalar(
            select(projects.c.status).where(projects.c.id == project_id).with_for_update()
        )
        if project != status:
            return False
        result = connection.execute(
            update(project_jobs).where(
                project_jobs.c.id == job_id,
                project_jobs.c.project_id == project_id,
                project_jobs.c.kind == kind,
                project_jobs.c.state == "queued",
            ).values(state="running", updated_at=func.now())
        )
        return result.rowcount == 1


def claim_preparation(engine: Engine, project_id: str, job_id: str) -> bool:
    """Ignore duplicate deliveries after a preparation attempt has started."""
    return _claim_job(engine, project_id, job_id, kind="locate", status="locating")


def claim_import(engine: Engine, project_id: str, job_id: str) -> bool:
    """Start the pending import once, preserving completed and failed attempts."""
    return _claim_job(engine, project_id, job_id, kind="import", status="importing")


def continue_to_import(
    engine: Engine, project_id: str, locate_job: str, queue_job_id: int, check: dict[str, Any],
) -> str | None:
    """Publish the check and hand off to the import without an intermediate user action."""
    with engine.begin() as connection:
        status = connection.scalar(
            select(projects.c.status).where(projects.c.id == project_id).with_for_update()
        )
        if status != "locating":
            return None

        completed = connection.execute(
            update(project_jobs).where(project_jobs.c.id == locate_job, project_jobs.c.state == "running")
            .values(state="succeeded", step=None, steps_done=2, updated_at=func.now())
        )
        if completed.rowcount != 1:
            return None

        import_job = create_job(connection, project_id, "import")
        # Track both stages against the same queue job for stale-worker recovery.
        connection.execute(update(project_jobs).where(project_jobs.c.id == import_job)
                           .values(queue_job_id=queue_job_id))
        connection.execute(update(projects).where(projects.c.id == project_id)
                           .values(status="importing", check=check, message=None, updated_at=func.now()))
        return import_job


def update_job(engine: Engine, job_id: str, **values: Any) -> None:
    with engine.begin() as connection:
        connection.execute(update(project_jobs).where(project_jobs.c.id == job_id)
                           .values(updated_at=func.now(), **values))


def update_project(engine: Engine, project_id: str, **values: Any) -> None:
    with engine.begin() as connection:
        connection.execute(update(projects).where(projects.c.id == project_id)
                           .values(updated_at=func.now(), **values))


def set_boundary(engine: Engine, project_id: str, geometry: dict[str, Any]) -> None:
    with engine.begin() as connection:
        connection.execute(
            text("UPDATE projects SET boundary = ST_SetSRID(ST_GeomFromGeoJSON(:g), 4326) WHERE id = :id"),
            {"g": json.dumps(geometry), "id": project_id},
        )


def get_boundary(engine: Engine, project_id: str) -> dict[str, Any] | None:
    """The project's boundary as a GeoJSON geometry, or None."""
    with engine.connect() as connection:
        value = connection.scalar(text("SELECT ST_AsGeoJSON(boundary) FROM projects WHERE id = :id"),
                                  {"id": project_id})
    return json.loads(value) if value else None


def get_project(engine: Engine, project_id: str) -> dict[str, Any] | None:
    with engine.connect() as connection:
        row = connection.execute(select(projects).where(projects.c.id == project_id)).mappings().first()
        return dict(row) if row else None


def save_receipt(engine: Engine, project_id: str, job_id: str, result: ToolResult) -> None:
    if not result.finished:
        return
    with engine.begin() as connection:
        connection.execute(
            pg_insert(receipts)
            .values(call_id=result.call_id, project_id=project_id, job_id=job_id, tool=result.tool,
                    args=result.args, data_version=result.data_version, summary=result.summary,
                    files=result.file_records, ts_utc=result.ts_utc)
            .on_conflict_do_nothing(index_elements=[receipts.c.project_id, receipts.c.call_id])
        )


def _feature_rows(path: Path) -> list[dict[str, Any]]:
    collection = json.loads(path.read_text(encoding="utf-8"))
    rows = []
    for feature in collection.get("features", []):
        geometry = feature.get("geometry")
        if not geometry:
            continue
        rows.append({"g": json.dumps(geometry), "p": json.dumps(feature.get("properties") or {})})
    return rows


def insert_feature_layer(connection: Connection, project_id: str, revision: int,
                         key: str, title: str, receipt_ids: list[str], path: Path) -> int:
    """Insert one revision layer and its features; returns the feature count."""
    rows = _feature_rows(path)
    connection.execute(insert(revision_layers).values(
        project_id=project_id, revision=revision, key=key, title=title,
        receipt_ids=receipt_ids, feature_count=len(rows),
    ))
    statement = text(
        "INSERT INTO features (project_id, revision, layer, seq, geom, properties) VALUES "
        "(:project, :rev, :layer, :seq, ST_SetSRID(ST_GeomFromGeoJSON(:g), 4326), CAST(:p AS jsonb))"
    )
    for start in range(0, len(rows), FEATURE_BATCH):
        batch = [
            {"project": project_id, "rev": revision, "layer": key, "seq": start + i, **row}
            for i, row in enumerate(rows[start:start + FEATURE_BATCH])
        ]
        connection.execute(statement, batch)
    return len(rows)


def _carry_city_grids(connection: Connection, project_id: str, previous: int, current: int) -> None:
    """When both revisions supplied grid documents, retain compatible missing grids."""
    parts = revision_city_parts.c
    rows = {
        (revision, part): body
        for revision, part, body in connection.execute(
            select(parts.revision, parts.part, parts.body).where(
                parts.project_id == project_id,
                parts.revision.in_((previous, current)),
                parts.part.in_(("meta", "grids")),
            )
        )
    }
    if len(rows) != 4:
        return
    meta, grids = (json.loads(rows[current, part]) for part in ("meta", "grids"))
    old_meta, old_grids = (json.loads(rows[previous, part]) for part in ("meta", "grids"))
    if not compatible_grid_parts(meta, grids, old_meta, old_grids):
        return
    documents = {"meta": meta, "grids": grids}
    for part in fill_missing_grids(meta, grids, old_grids):
        connection.execute(update(revision_city_parts).where(
            parts.project_id == project_id, parts.revision == current, parts.part == part,
        ).values(body=json.dumps(documents[part], separators=(",", ":")).encode()))


def carry_forward(connection: Connection, project_id: str, from_revision: int,
                  to_revision: int) -> dict[str, int]:
    """Copy into ``to_revision`` every row of ``from_revision`` the new revision lacks.

    Layers, numbers, assets and city parts carry over keyed by their identity; rows the
    new revision wrote itself always win. Asset rows share the stored file (the storage
    key is the file's SHA-256), so nothing is copied on disk. revision_comparisons do not
    carry: a comparison belongs to the inputs of its own import. Compatible grids
    also carry forward by key when both revisions supply grid documents. Returns row counts.
    """
    params = {"p": project_id, "old": from_revision, "new": to_revision}
    counts: dict[str, int] = {}
    # A layer the import produced itself wins whole: its old features do not follow it.
    carried_layers = [r[0] for r in connection.execute(text(
        "SELECT key FROM revision_layers WHERE project_id = :p AND revision = :old AND NOT EXISTS "
        "(SELECT 1 FROM revision_layers t WHERE t.project_id = :p AND t.revision = :new "
        "AND t.key = revision_layers.key)"
    ), params)]
    counts["layers"] = connection.execute(text(
        "INSERT INTO revision_layers (project_id, revision, key, title, receipt_ids, feature_count) "
        "SELECT project_id, :new, key, title, receipt_ids, feature_count FROM revision_layers "
        "WHERE project_id = :p AND revision = :old AND key = ANY(:keys)"
    ), {**params, "keys": carried_layers}).rowcount
    counts["features"] = connection.execute(text(
        "INSERT INTO features (project_id, revision, layer, seq, geom, properties) "
        "SELECT project_id, :new, layer, seq, geom, properties FROM features "
        "WHERE project_id = :p AND revision = :old AND layer = ANY(:keys)"
    ), {**params, "keys": carried_layers}).rowcount
    counts["numbers"] = connection.execute(text(
        "INSERT INTO revision_numbers (project_id, revision, id, entry) "
        "SELECT project_id, :new, id, entry FROM revision_numbers "
        "WHERE project_id = :p AND revision = :old AND NOT EXISTS "
        "(SELECT 1 FROM revision_numbers t WHERE t.project_id = :p AND t.revision = :new "
        "AND t.id = revision_numbers.id)"
    ), params).rowcount
    counts["assets"] = connection.execute(text(
        "INSERT INTO revision_assets (project_id, revision, key, kind, title, storage_key, "
        "media_type, bytes, sha256, receipt_ids, meta) "
        "SELECT project_id, :new, key, kind, title, storage_key, media_type, bytes, sha256, "
        "receipt_ids, meta FROM revision_assets "
        "WHERE project_id = :p AND revision = :old AND NOT EXISTS "
        "(SELECT 1 FROM revision_assets t WHERE t.project_id = :p AND t.revision = :new "
        "AND t.key = revision_assets.key)"
    ), params).rowcount
    _carry_city_grids(connection, project_id, from_revision, to_revision)
    counts["city_parts"] = connection.execute(text(
        "INSERT INTO revision_city_parts (project_id, revision, part, body) "
        "SELECT project_id, :new, part, body FROM revision_city_parts "
        "WHERE project_id = :p AND revision = :old AND NOT EXISTS "
        "(SELECT 1 FROM revision_city_parts t WHERE t.project_id = :p AND t.revision = :new "
        "AND t.part = revision_city_parts.part)"
    ), params).rowcount
    return counts


def publish_revision(
    engine: Engine,
    project_id: str,
    job_id: str,
    *,
    data_version: str | None,
    receipt_ids: list[str],
    feature_layers: list[tuple[str, str, list[str], Path]],
    numbers: list[dict[str, Any]],
    assets: list[dict[str, Any]] | None = None,
    city_parts: dict[str, bytes] | None = None,
    comparisons: list[dict[str, Any]] | None = None,
    import_progress: dict[str, Any] | None = None,
    import_message: str | None = None,
) -> int:
    """Write a new revision with all its rows, then point the project at it.

    One transaction: a failure leaves the previous revision published and no partial rows.
    feature_layers holds (key, title, receipt_ids, GeoJSON file) per layer; assets holds
    revision_assets rows without project and revision (twin_api.workflow.assets.collect).
    """
    with engine.begin() as connection:
        previous = connection.scalar(
            select(projects.c.current_revision).where(projects.c.id == project_id))
        number = connection.scalar(
            select(func.coalesce(func.max(revisions.c.revision), 0) + 1)
            .where(revisions.c.project_id == project_id)
        )
        connection.execute(insert(revisions).values(
            project_id=project_id, revision=number, job_id=job_id,
            data_version=data_version, receipt_ids=sorted(set(receipt_ids)),
        ))
        boundary = connection.execute(
            select(projects.c.boundary_ref, projects.c.place).where(projects.c.id == project_id)
        ).first()
        find_place_ids = [r for r in [(boundary.place or {}).get("call_id")] if r] if boundary else []
        connection.execute(insert(revision_layers).values(
            project_id=project_id, revision=number, key="boundary",
            title="City boundary (find_place preview)", receipt_ids=find_place_ids, feature_count=1,
        ))
        connection.execute(text(
            "INSERT INTO features (project_id, revision, layer, seq, geom, properties) "
            "SELECT id, :rev, 'boundary', 0, boundary, jsonb_build_object('name', name, 'boundary_ref', boundary_ref) "
            "FROM projects WHERE id = :id AND boundary IS NOT NULL"
        ), {"rev": number, "id": project_id})

        for key, title, layer_receipts, path in feature_layers:
            insert_feature_layer(connection, project_id, number, key, title, layer_receipts, path)

        if numbers:
            connection.execute(insert(revision_numbers), [
                {"project_id": project_id, "revision": number, "id": n["id"], "entry": n} for n in numbers
            ])
        if assets:
            connection.execute(insert(revision_assets), [
                {**asset, "project_id": project_id, "revision": number} for asset in assets
            ])
        if comparisons:
            connection.execute(insert(revision_comparisons), [
                {"project_id": project_id, "revision": number, "key": c["key"], "entry": c}
                for c in comparisons
            ])
        if city_parts:
            connection.execute(insert(revision_city_parts), [
                {"project_id": project_id, "revision": number, "part": part, "body": body}
                for part, body in city_parts.items()
            ])
        if previous:
            counts = carry_forward(connection, project_id, previous, number)
            log.info("kept from revision %d: %s", previous,
                     ", ".join(f"{v} {k}" for k, v in counts.items() if v) or "nothing")
        # The same transaction records the revision as a commit on the baseline branch.
        baseline = record_revision(connection, project_id, number)
        if import_progress is not None:
            completed = connection.execute(update(project_jobs).where(
                project_jobs.c.id == job_id, project_jobs.c.project_id == project_id,
                project_jobs.c.kind == "import", project_jobs.c.state == "running",
            ).values(
                state="succeeded", step=None, revision=number, message=import_message,
                steps_done=import_progress["completed"], steps_total=import_progress["total"],
                import_progress=import_progress, updated_at=func.now(),
            ))
            if completed.rowcount != 1:
                raise ValueError("The import job is no longer active")
        connection.execute(update(projects).where(projects.c.id == project_id).values(
            current_revision=number, status="ready", message=None, updated_at=func.now(),
        ))
        if import_progress is not None:
            from ..planner.runner import queue_smart_after_import

            queue_smart_after_import(connection, project_id, number, baseline)
    return number


def save_source_receipt(engine: Engine, project_id: str, job_id: str, receipt: Any) -> None:
    """Store an open-data receipt (twin_api.opendata.SourceReceipt) next to the PangeAI ones."""
    with engine.begin() as connection:
        connection.execute(
            pg_insert(receipts)
            .values(call_id=receipt.call_id, project_id=project_id, job_id=job_id, tool=receipt.tool,
                    args=receipt.args, data_version=None, summary=receipt.summary,
                    files=receipt.files, ts_utc=receipt.ts_utc, source=receipt.source,
                    license=receipt.license, attribution=receipt.attribution, sha256=receipt.sha256)
            .on_conflict_do_nothing(index_elements=[receipts.c.project_id, receipts.c.call_id])
        )
