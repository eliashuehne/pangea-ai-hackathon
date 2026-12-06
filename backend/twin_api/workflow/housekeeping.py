"""Fail project jobs whose worker is gone, so their project leaves locating/importing.

A worker that dies (out of memory, container restart) leaves its project_jobs row in
``queued`` or ``running`` and the project in ``locating`` or ``importing``, and the API
refuses every new job for that project. A job counts as stale when its Procrastinate
job (project_jobs.queue_job_id -> procrastinate_jobs.id):

* ended (failed, cancelled, aborted, or succeeded without the job function writing a
  final state),
* is missing, or was never recorded and the row is older than QUEUE_GRACE,
* or is ``doing`` on a worker that has sent no heartbeat for STALLED_WORKER.

Stale jobs are marked failed with a message. Their project goes back to ``ready`` if
it has a published revision, otherwise to ``failed``.

Runs as a Procrastinate periodic task every 5 minutes (twin_api.jobs) and once when
the worker starts (twin_api.worker).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import text
from sqlalchemy.engine import Engine

log = logging.getLogger(__name__)

# The API records queue_job_id right after the job row is committed.
QUEUE_GRACE = timedelta(minutes=2)
# Procrastinate workers send a heartbeat every 10 s by default.
STALLED_WORKER = timedelta(minutes=5)

_STALE = text("""
SELECT pj.id, pj.project_id, pj.kind, pj.queue_job_id, q.status::text AS queue_status
  FROM project_jobs pj
  LEFT JOIN procrastinate_jobs q ON q.id = pj.queue_job_id
  LEFT JOIN procrastinate_workers w ON w.id = q.worker_id
 WHERE pj.state IN ('queued', 'running')
   AND (
        q.status IN ('failed', 'cancelled', 'aborted', 'succeeded')
     OR (pj.queue_job_id IS NOT NULL AND q.id IS NULL)
     OR (pj.queue_job_id IS NULL AND pj.created_at < now() - :grace)
     OR (q.status = 'doing' AND (w.id IS NULL OR w.last_heartbeat < now() - :stalled))
   )
 ORDER BY pj.created_at
   FOR UPDATE OF pj SKIP LOCKED
""")

_FAIL_JOB = text("""
UPDATE project_jobs SET state = 'failed', step = NULL, message = :message, updated_at = now()
 WHERE id = :id
""")

# Only projects still waiting on this job: a newer job owns the status otherwise.
_RESET_PROJECT = text("""
UPDATE projects p
   SET status = CASE WHEN p.current_revision IS NULL THEN 'failed' ELSE 'ready' END,
       message = :message, updated_at = now()
 WHERE p.id = :project_id
   AND p.status IN ('locating', 'importing')
   AND NOT EXISTS (
       SELECT 1 FROM project_jobs o
        WHERE o.project_id = p.id AND o.id <> :job_id AND o.kind IN ('locate', 'import') AND o.state IN ('queued', 'running')
   )
""")


@dataclass(frozen=True)
class StaleJob:
    job_id: str
    project_id: str
    kind: str
    message: str


def _reason(queue_job_id: int | None, queue_status: str | None) -> str:
    if queue_job_id is None:
        return "the job was never handed to the worker queue"
    if queue_status is None:
        return f"its queue job {queue_job_id} no longer exists"
    if queue_status == "doing":
        return f"the worker running queue job {queue_job_id} stopped sending heartbeats"
    return f"its queue job {queue_job_id} ended as {queue_status} without a result"


def fail_stale_jobs(engine: Engine) -> list[StaleJob]:
    """Mark stale jobs failed and reset their projects. Returns the jobs it changed."""
    changed: list[StaleJob] = []
    with engine.begin() as connection:
        rows = connection.execute(_STALE, {"grace": QUEUE_GRACE, "stalled": STALLED_WORKER}).mappings().all()
        for row in rows:
            message = f"The {row['kind']} job stopped: {_reason(row['queue_job_id'], row['queue_status'])}. Start it again."
            connection.execute(_FAIL_JOB, {"id": row["id"], "message": message})
            if row["kind"] in {"locate", "import"}:
                connection.execute(_RESET_PROJECT, {"project_id": row["project_id"], "job_id": row["id"],
                                                    "message": message})
            changed.append(StaleJob(row["id"], row["project_id"], row["kind"], message))
    for job in changed:
        log.warning("project %s: %s", job.project_id, job.message)
    return changed
