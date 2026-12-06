"""PostGIS run checkpoints keyed by the project's existing queue job."""

from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy import func, insert, select, text, update
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import DBAPIError

from ..db import project_jobs, projects, save_city_runs
from ..history.commits import PROPOSAL_PREFIX, Author, FeatureChange, commit_patch, create_ref, revision_commit
from ..jobs import defer_save_city
from ..workflow.store import create_job
from .compare import COMPARISON_VERSION
from .models import Manifest, Run, RunStep, Scene, SceneFeatures

KIND = "save_city"
AUTHOR = Author("agent", "Save the city")
CHECK = RunStep(key="check-data", label="Check city data", status="queued")

_RUNS = select(project_jobs, save_city_runs.c.baseline_commit, save_city_runs.c.checkpoint,
               save_city_runs.c.manifest).join(save_city_runs, save_city_runs.c.job_id == project_jobs.c.id)


class UnknownProject(Exception):
    pass


class BaselineRequired(Exception):
    pass


class SupersededAttempt(Exception):
    """The queue attempt lost ownership of this run."""


def _summary(row) -> Run:
    status = {"succeeded": "completed"}.get(row.state, row.state)
    checkpoint = row.checkpoint
    steps = [CHECK.model_copy()]
    if report := checkpoint.get("readiness"):
        steps[0].status = "completed"
        steps[0].receipt_ids = sorted({receipt for step in report["steps"] for receipt in step.get("receipt_ids", [])})
        results = {item["key"]: item for item in checkpoint.get("results", [])}
        for step in report["steps"]:
            key = step["key"]
            record = results.get(key)
            if record:
                item = RunStep(key=key, label=step["label"], status=record["status"], reason=record.get("reason"),
                               receipt_ids=record.get("receipt_ids", []))
            else:
                running = key == checkpoint.get("active") and status in {"running", "failed"}
                item = RunStep(key=key, label=step["label"], status=status if running else "queued")
            steps.append(item)
    elif status in {"running", "failed"}:
        steps[0].status = status
    if checkpoint.get("comparison") or checkpoint.get("active") == "compare-drafts":
        comparison_status = "completed" if checkpoint.get("comparison") else (
            "failed" if status == "failed" else "running"
        )
        steps.append(RunStep(key="compare-drafts", label="Compare combined drafts", status=comparison_status))
    return Run(id=row.id, project_id=row.project_id, baseline_revision=row.revision, status=status,
               steps=steps, manifest=row.manifest, error=row.message, comparison=checkpoint.get("comparison"),
               can_recompare=status == "completed" and checkpoint.get("comparison_version") != COMPARISON_VERSION)


def get_run(engine: Engine, project_id: str, run_id: str | None = None) -> Run | None:
    with engine.connect() as connection:
        query = _RUNS.where(project_jobs.c.project_id == project_id)
        if run_id is not None:
            query = query.where(project_jobs.c.id == run_id)
        row = connection.execute(query.order_by(project_jobs.c.created_at.desc(), project_jobs.c.id).limit(1)).first()
        return _summary(row) if row else None


def start_run(engine: Engine, project_id: str) -> Run:
    with engine.begin() as connection:
        project = connection.execute(select(projects.c.current_revision).where(projects.c.id == project_id)
                                     .with_for_update()).first()
        if project is None:
            raise UnknownProject
        candidates = _RUNS.where(project_jobs.c.project_id == project_id)
        active = connection.execute(candidates.where(project_jobs.c.state.in_(("queued", "running")))
                                    .with_for_update(of=project_jobs)).first()
        if active:
            return _summary(active)

        revision = project.current_revision
        baseline = revision_commit(connection, project_id, revision) if revision is not None else None
        if baseline is None:
            raise BaselineRequired
        previous = connection.execute(candidates.where(save_city_runs.c.baseline_commit == baseline)
                                      .order_by(project_jobs.c.created_at.desc()).limit(1)
                                      .with_for_update(of=project_jobs)).first()
        if previous and previous.state == "succeeded" and not _summary(previous).can_recompare:
            return _summary(previous)
        if previous and previous.state != "succeeded":
            run_id = previous.id
        else:
            run_id = create_job(connection, project_id, KIND)
            connection.execute(insert(save_city_runs).values(job_id=run_id, baseline_commit=baseline))

        queue_id = defer_save_city(connection, project_id, run_id)
        connection.execute(update(project_jobs).where(project_jobs.c.id == run_id).values(
            queue_job_id=queue_id, state="queued", message=None, revision=revision, updated_at=func.now(),
        ))
        return _summary(connection.execute(candidates.where(project_jobs.c.id == run_id)).one())


def claim_attempt(engine: Engine, project_id: str, job_id: str, queue_id: int):
    with engine.begin() as connection:
        claimed = connection.execute(update(project_jobs).where(
            project_jobs.c.id == job_id, project_jobs.c.project_id == project_id, project_jobs.c.kind == KIND,
            project_jobs.c.queue_job_id == queue_id, project_jobs.c.state == "queued",
        ).values(state="running", updated_at=func.now())).rowcount
        if claimed:
            return connection.execute(_RUNS.where(project_jobs.c.id == job_id)).one()
    return None


def _owned_job(job_id: str, queue_id: int):
    return update(project_jobs).where(project_jobs.c.id == job_id, project_jobs.c.queue_job_id == queue_id,
                                     project_jobs.c.state == "running")


def save_checkpoint(engine: Engine, job_id: str, queue_id: int, checkpoint: dict[str, Any]) -> None:
    with engine.begin() as connection:
        updated = connection.execute(_owned_job(job_id, queue_id).values(
            steps_done=1 + len(checkpoint["results"]), steps_total=1 + len(checkpoint["readiness"]["steps"]),
            step=checkpoint.get("active"), updated_at=func.now(),
        ))
        if not updated.rowcount:
            raise SupersededAttempt
        connection.execute(update(save_city_runs).where(save_city_runs.c.job_id == job_id)
                           .values(checkpoint=checkpoint))


def fail_attempt(engine: Engine, job_id: str, queue_id: int, message: str) -> None:
    with engine.begin() as connection:
        connection.execute(_owned_job(job_id, queue_id).values(
            state="failed", step=None, message=message, updated_at=func.now(),
        ))


def validate_changes(engine: Engine, changes: SceneFeatures) -> SceneFeatures:
    """Validate proposal geometry and dissolve touching cells in grouped multipolygons."""
    if not changes.features:
        return changes
    geometries = json.dumps([feature.geometry.model_dump() for feature in changes.features], allow_nan=False)
    try:
        with engine.connect() as connection:
            rows = connection.execute(text("""
                SELECT ST_AsGeoJSON(geom, 15)::jsonb AS geometry, NOT ST_IsEmpty(geom) AND ST_IsValid(geom) AS valid
                  FROM (
                      SELECT CASE WHEN item->>'type' = 'MultiPolygon'
                                  THEN ST_UnaryUnion(ST_GeomFromGeoJSON(item))
                                  ELSE ST_GeomFromGeoJSON(item) END AS geom, ord
                        FROM jsonb_array_elements(CAST(:geometries AS jsonb)) WITH ORDINALITY AS data(item, ord)
                  ) AS proposed ORDER BY ord
            """), {"geometries": geometries}).all()
    except DBAPIError as exc:
        if getattr(exc.orig, "sqlstate", None) not in {"XX000", "22023"}:
            raise
        raise ValueError("Invalid proposal geometry") from None
    if not all(row.valid for row in rows):
        raise ValueError("Invalid proposal geometry")
    normalized = [{**feature.model_dump(), "geometry": row.geometry}
                  for feature, row in zip(changes.features, rows, strict=True)]
    return SceneFeatures.model_validate({"type": "FeatureCollection", "features": normalized})


def _manifest(connection: Connection, project_id: str, job_id: str, baseline: bytes,
              results: list[dict[str, Any]]) -> Manifest | None:
    scenes = [Scene.model_validate(result["scene"]) for result in results if result.get("scene")]
    changes = []
    for result in results:
        if not result.get("changes"):
            continue
        collection = SceneFeatures.model_validate(result["changes"])
        for feature in collection.features:
            changes.append(FeatureChange(
                "add", f"save-city.{result['key']}", geometry=feature.geometry.model_dump(),
                properties={**feature.properties, "receipt_ids": result["receipt_ids"]},
                layer_title=result["scene"]["title"],
            ))
    if not changes:
        return None
    if len({scene.id for scene in scenes}) != len(scenes) or any(scene.id == "today" for scene in scenes):
        raise ValueError("Save the city scene IDs must be unique")
    receipts = sorted({receipt for result in results for receipt in result.get("receipt_ids", [])})
    branch = f"{PROPOSAL_PREFIX}save-city-{uuid.uuid4().hex}"
    create_ref(connection, project_id, branch, "branch", baseline, AUTHOR, title="Save the city draft")
    proposal, _ = commit_patch(connection, project_id, branch, baseline, changes, AUTHOR,
                               "Save the city draft proposal", receipt_ids=receipts, job_id=job_id)
    west, south = min(s.bbox[0] for s in scenes), min(s.bbox[1] for s in scenes)
    east, north = max(s.bbox[2] for s in scenes), max(s.bbox[3] for s in scenes)
    opening = Scene(id="today", title="Today", caption="Start with the city's baseline.",
                    bbox=(west, south, east, north), mode="today", receipt_ids=[],
                    features={"type": "FeatureCollection", "features": []})
    warnings = ["Draft proposal based on modeled results and available coverage."]
    if any(result["key"] == "housing" and result["outputs"].get("fully_relocated") is False for result in results):
        warnings.append("Housing is only partially resolved. See the housing step for unplaced residents and coverage gaps.")
    return Manifest(baseline_commit=baseline.hex(), proposal_commit=proposal.hex(),
                    scenes=[opening, *scenes], warnings=warnings)


def publish(engine: Engine, project_id: str, job_id: str, queue_id: int, baseline: bytes,
            results: list[dict[str, Any]], *, comparison: dict[str, Any] | None = None) -> None:
    with engine.begin() as connection:
        updated = connection.execute(_owned_job(job_id, queue_id).values(
            state="succeeded", step=None, updated_at=func.now(),
        ))
        if not updated.rowcount:
            raise SupersededAttempt
        manifest = (_manifest(connection, project_id, job_id, baseline, results)
                    if comparison is None or comparison.get("selected") else None)
        if manifest and comparison:
            count = len(comparison["candidates"])
            manifest.warnings.append(f"Selected from {count} tested drafts. {comparison['decision']}")
        connection.execute(update(save_city_runs).where(save_city_runs.c.job_id == job_id)
                           .values(manifest=manifest.model_dump(mode="json") if manifest else None))
