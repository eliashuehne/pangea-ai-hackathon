"""Queue and cache Smart story drafts by immutable baseline and proposal."""

from __future__ import annotations

import hashlib
import logging

from sqlalchemy import func, literal_column, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Engine

from ..db import blobs, derivation_outputs, derivations
from ..history import query
from ..history.objects import put_blob
from ..jobs import defer_proposal_flight
from .flight import ProposalFlight, build_flight

RECIPE = "twin_api.planner.flight@1"
OUTPUT = "story.json"
log = logging.getLogger(__name__)


def _id(flight: ProposalFlight) -> str:
    return hashlib.sha256(
        f"{RECIPE}:{flight.baseline_commit}:{flight.proposal_commit}:{flight.revision}".encode(),
    ).hexdigest()


def read_story(engine: Engine, project_id: str, fallback: ProposalFlight) -> ProposalFlight:
    with engine.connect() as conn:
        row = conn.execute(select(derivations.c.state, derivations.c.error).where(
            derivations.c.project_id == project_id, derivations.c.id == _id(fallback),
        )).first()
        if not row:
            return fallback
        if row.state != "succeeded":
            status = "failed" if row.state == "failed" else row.error or "queued"
            return fallback.model_copy(update={"story_status": status})
        body = conn.scalar(select(blobs.c.body).join(
            derivation_outputs,
            (derivation_outputs.c.project_id == blobs.c.project_id)
            & (derivation_outputs.c.blob_hash == blobs.c.hash),
        ).where(derivation_outputs.c.project_id == project_id, derivation_outputs.c.derivation_id == _id(fallback),
                derivation_outputs.c.name == OUTPUT))
    return ProposalFlight.model_validate_json(bytes(body)) if body else fallback


def enqueue_story(engine: Engine, project_id: str, fallback: ProposalFlight) -> ProposalFlight:
    if not fallback.stops:
        return fallback
    with engine.begin() as conn:
        commit = bytes.fromhex(fallback.proposal_commit)
        root = query.root_of(conn, project_id, commit)
        job_id = conn.scalar(insert(derivations).values(
            project_id=project_id, id=_id(fallback), kind="proposal_flight", tree_hash=root.hash, commit_hash=commit,
            recipe=RECIPE, params={"baseline": fallback.baseline_commit, "revision": fallback.revision},
            params_hash=_id(fallback), state="running",
        ).on_conflict_do_nothing(index_elements=[derivations.c.project_id, derivations.c.id]).returning(derivations.c.id))
        if not job_id:
            job_id = conn.scalar(update(derivations).where(
                derivations.c.project_id == project_id, derivations.c.id == _id(fallback),
                derivations.c.state == "failed",
                derivations.c.finished_at < func.now() - literal_column("interval '1 minute'"),
            ).values(state="running", error=None, finished_at=None).returning(derivations.c.id))
        if job_id:
            defer_proposal_flight(conn, project_id, job_id)
    return read_story(engine, project_id, fallback)


def run_story(engine: Engine, project_id: str, job_id: str) -> None:
    filters = (derivations.c.project_id == project_id, derivations.c.id == job_id)
    with engine.begin() as conn:
        row = conn.execute(update(derivations).where(*filters, derivations.c.state == "running",
                                                      derivations.c.error.is_(None)).values(error="running")
                           .returning(derivations.c.params, derivations.c.commit_hash)).first()
    if not row:
        return
    try:
        result = build_flight(engine, project_id, bytes(row.commit_hash).hex(), row.params["revision"], direct=True)
        if result.baseline_commit != row.params["baseline"]:
            raise ValueError("The flight baseline changed")
        if result.story != "smart":
            raise ValueError("The story provider did not return a valid storyboard")
        result.story_status = "ready"
        with engine.begin() as conn:
            body = put_blob(conn, project_id, result.model_dump_json().encode(), "application/json")
            conn.execute(insert(derivation_outputs).values(
                project_id=project_id, derivation_id=job_id, name=OUTPUT, blob_hash=body,
            ))
            conn.execute(update(derivations).where(*filters).values(state="succeeded", error=None, finished_at=func.now()))
    except Exception:
        log.exception("Could not direct proposal flight for project %s", project_id)
        with engine.begin() as conn:
            conn.execute(update(derivations).where(*filters).values(
                state="failed", error="Smart story unavailable", finished_at=func.now(),
            ))
