"""Database lifecycle and background worker runner for Quick & Smart planner jobs."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from sqlalchemy import desc, insert, select, update
from sqlalchemy.engine import Connection, Engine

from ..db import project_jobs, projects, save_city_runs
from ..history.commits import revision_commit
from ..jobs import defer_planner
from ..sources import PostGISSource
from ..workflow.store import create_job
from .datasets import dataset_readiness
from .models import PlannerMode, PlannerRun
from .quick import solve_quick_plan
from .smart import run_smart_planner

log = logging.getLogger(__name__)
KIND = "planner"
ACTIVE_STATES = ("queued", "running")


class UnknownProject(Exception):
    pass


class BaselineRequired(Exception):
    pass


def _to_run(row: Any) -> PlannerRun:
    cp = row.checkpoint or {}
    status = {"succeeded": "completed"}.get(row.state, row.state)
    mode: PlannerMode = "smart" if row.mode == "smart" else "quick"
    return PlannerRun(
        id=row.id,
        project_id=row.project_id,
        mode=mode,
        status=status,
        step_index=int(cp.get("step_index", 0)),
        steps_total=max(1, int(cp.get("steps_total", 1))),
        step_label=cp.get("step_label") or row.step,
        proposals=list(cp.get("proposals") or ()),
        summary=cp.get("summary"),
        error=row.message,
        created_at=row.created_at,
        updated_at=row.updated_at,
        raw={"background": True} if (row.params or {}).get("background") else None,
    )


def _planner_runs(project_id: str):
    return (
        select(
            project_jobs.c.id, project_jobs.c.project_id, project_jobs.c.state,
            project_jobs.c.step, project_jobs.c.message, project_jobs.c.created_at,
            project_jobs.c.updated_at, save_city_runs.c.mode, save_city_runs.c.checkpoint, save_city_runs.c.params,
        )
        .select_from(project_jobs.join(save_city_runs, save_city_runs.c.job_id == project_jobs.c.id))
        .where(project_jobs.c.project_id == project_id, project_jobs.c.kind == KIND)
    )


def get_planner_run(engine: Engine, project_id: str, run_id: str | None = None) -> PlannerRun | None:
    query = _planner_runs(project_id)
    if run_id is not None:
        query = query.where(project_jobs.c.id == run_id)
    with engine.connect() as connection:
        row = connection.execute(query.order_by(desc(project_jobs.c.created_at), project_jobs.c.id).limit(1)).first()
        return _to_run(row) if row else None


def start_planner_run(engine: Engine, project_id: str, *, mode: PlannerMode = "quick") -> PlannerRun:
    with engine.begin() as connection:
        project = connection.execute(
            select(projects.c.current_revision).where(projects.c.id == project_id).with_for_update()
        ).first()
        if project is None:
            raise UnknownProject
        revision = project.current_revision
        baseline = revision_commit(connection, project_id, revision) if revision is not None else None
        if baseline is None:
            raise BaselineRequired

        active = connection.execute(
            _planner_runs(project_id)
            .where(
                save_city_runs.c.mode == mode,
                project_jobs.c.state.in_(ACTIVE_STATES),
            )
            .with_for_update(of=project_jobs)
        ).first()
        if active:
            return _to_run(active)

        run_id = _enqueue_run(connection, project_id, revision, baseline, mode=mode)
    found = get_planner_run(engine, project_id, run_id)
    assert found is not None
    return found


def _enqueue_run(connection: Connection, project_id: str, revision: int, baseline: bytes, *,
                 mode: PlannerMode, background: bool = False) -> str:
    run_id = create_job(connection, project_id, KIND)
    cp = {
        "step_index": 0,
        "steps_total": 6 if mode == "smart" else 3,
        "step_label": "Queued for worker",
        "proposals": [],
    }
    connection.execute(insert(save_city_runs).values(
        job_id=run_id, baseline_commit=baseline, mode=mode,
        params={"mode": mode, "background": background}, checkpoint=cp,
    ))
    queue_id = defer_planner(connection, project_id, run_id)
    connection.execute(update(project_jobs).where(project_jobs.c.id == run_id).values(
        queue_job_id=queue_id, revision=revision, steps_total=cp["steps_total"],
    ))
    return run_id


def queue_smart_after_import(connection: Connection, project_id: str, revision: int, baseline: bytes) -> None:
    """Queue the city's first Smart result in the transaction that publishes its baseline."""
    existing = connection.scalar(
        _planner_runs(project_id).with_only_columns(project_jobs.c.id)
        .where(save_city_runs.c.mode == "smart", project_jobs.c.state.in_((*ACTIVE_STATES, "succeeded")))
        .limit(1)
    )
    if existing is None:
        _enqueue_run(connection, project_id, revision, baseline, mode="smart", background=True)


def _update_progress(engine: Engine, job_id: str, queue_id: int, idx: int, total: int,
                     label: str, proposals: list[str], summary: str | None = None) -> None:
    cp: dict[str, Any] = {
        "step_index": idx,
        "steps_total": total,
        "step_label": label,
        "proposals": proposals,
    }
    if summary is not None:
        cp["summary"] = summary
    with engine.begin() as connection:
        connection.execute(
            update(project_jobs)
            .where(project_jobs.c.id == job_id, project_jobs.c.queue_job_id == queue_id)
            .values(step=label, steps_done=idx, steps_total=total)
        )
        connection.execute(update(save_city_runs).where(save_city_runs.c.job_id == job_id).values(checkpoint=cp))


def run(engine: Engine, project_id: str, job_id: str, queue_id: int) -> None:
    with engine.begin() as connection:
        claimed = connection.execute(
            update(project_jobs)
            .where(
                project_jobs.c.id == job_id,
                project_jobs.c.project_id == project_id,
                project_jobs.c.kind == KIND,
                project_jobs.c.queue_job_id == queue_id,
                project_jobs.c.state == "queued",
            )
            .values(state="running")
        ).rowcount
        if not claimed:
            log.warning("Planner job %s (%s) not claimed for queue_id=%s", job_id, project_id, queue_id)
            return
        row = connection.execute(
            select(project_jobs.c.revision, save_city_runs.c.mode, save_city_runs.c.params)
            .select_from(project_jobs.join(save_city_runs, save_city_runs.c.job_id == project_jobs.c.id))
            .where(project_jobs.c.id == job_id)
        ).first()
    if row is None or row.revision is None:
        return
    revision = int(row.revision)
    mode = row.mode

    try:
        if mode == "smart":
            readiness = dataset_readiness(PostGISSource(engine), project_id, revision) or {}
            proposals, summary = run_smart_planner(
                engine,
                project_id,
                revision,
                job_id,
                readiness=readiness,
                select_if_unset=not (row.params or {}).get("background", False),
                on_progress=lambda idx, total, label, refs: _update_progress(
                    engine, job_id, queue_id, idx, total, label, refs
                ),
            )
            _update_progress(engine, job_id, queue_id, 1, 1, "Completed", proposals, summary=summary)
            cp = {
                "step_index": len(proposals) + 2,
                "steps_total": len(proposals) + 2,
                "step_label": "Completed",
                "proposals": proposals,
                "summary": summary,
            }
        else:
            _update_progress(engine, job_id, queue_id, 1, 3, "Step 1 of 3: Solving min-cost flow & land uses", [])
            branch_name, _, sc = solve_quick_plan(engine, project_id, revision, select_if_unset=True)
            summary = (
                f"Quick plan ({branch_name}) scored {sc.overall_score}/100: "
                f"{sc.metrics.residents_moved:,} moved, {sc.metrics.unplaced_residents:,} unplaced, "
                f"exposed {sc.metrics.residents_exposed_before:,} -> {sc.metrics.residents_exposed_after:,}."
            )
            proposals = [branch_name]
            cp = {
                "step_index": 3,
                "steps_total": 3,
                "step_label": "Completed",
                "proposals": proposals,
                "summary": summary,
            }
        with engine.begin() as connection:
            connection.execute(
                update(project_jobs)
                .where(project_jobs.c.id == job_id, project_jobs.c.queue_job_id == queue_id)
                .values(state="succeeded", step=None, steps_done=cp["steps_total"], steps_total=cp["steps_total"])
            )
            connection.execute(update(save_city_runs).where(save_city_runs.c.job_id == job_id).values(checkpoint=cp))
    except Exception as exc:
        log.exception("Planner job %s (%s) failed", job_id, project_id)
        with engine.begin() as connection:
            connection.execute(
                update(project_jobs)
                .where(project_jobs.c.id == job_id, project_jobs.c.queue_job_id == queue_id)
                .values(state="failed", step=None, message=f"{type(exc).__name__}: {exc}")
            )
        raise

    if mode == "smart" and proposals:
        from .flight import build_flight
        from .flight_jobs import enqueue_story

        try:
            flight = build_flight(engine, project_id, proposals[0], revision, direct=False)
            enqueue_story(engine, project_id, flight)
        except Exception:
            log.exception("Could not queue Smart flight for %s", project_id)


def run_auto_quick_after_import(engine: Engine, project_id: str, revision: int) -> str | None:
    """Run deterministic quick planner automatically after a city import publishes a revision."""
    try:
        branch, _, _ = solve_quick_plan(
            engine,
            project_id,
            revision,
            branch=f"proposals/quick-r{revision}-{uuid.uuid4().hex[:6]}",
            select_if_unset=True,
        )
        log.info("Auto quick plan created %s for %s rev %s", branch, project_id, revision)
        return branch
    except Exception:
        log.exception("Auto quick plan failed for %s rev %s", project_id, revision)
        return None
