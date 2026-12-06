"""Derivation cache for City Health evaluations (docs/design/revision-history.md, 10).

PostGIS: an evaluation is a ``derivations`` row (kind ``health_evaluation``) keyed by
the evaluated tree, the recipe and the hash of its params (``compare_to_tree``); its
JSON document lives in ``derivation_outputs`` as the blob ``evaluation.json`` and its
headline numbers and lock values land in ``derived_numbers``. Fixture mode keeps the
same key in an in-process dict.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import Connection, Engine

from ..history import query as history_query
from ..history.hashing import canonical
from ..history.objects import put_blob
from ..db import blobs, derivation_outputs, derived_numbers, derivations
from ..sources import DataSource, FixtureSource
from .engine import RECIPE, evaluate_city_health
from .models import CityHealthEvaluation
from .state_loader import CitySnapshot, load_from_fixture, load_from_postgis

KIND = "health_evaluation"
OUTPUT_NAME = "evaluation.json"

_FIXTURE_CACHE: dict[tuple[str, str, str], CityHealthEvaluation] = {}


def _params_hash(params: dict[str, Any]) -> str:
    return hashlib.sha256(canonical(params)).hexdigest()


def _fixture_eval(source: FixtureSource, project_id: str, ref: str, compare_to: str,
                  force: bool, current: CitySnapshot | None = None,
                  base: CitySnapshot | None = None) -> CityHealthEvaluation:
    key = (project_id, ref, compare_to)
    if not force and key in _FIXTURE_CACHE:
        return _FIXTURE_CACHE[key].model_copy(update={"cached": True})
    current = current or load_from_fixture(source.root, project_id, ref)
    base = base or (current if ref == compare_to
                    else load_from_fixture(source.root, project_id, compare_to))
    ev = evaluate_city_health(current, base)
    _FIXTURE_CACHE[key] = ev
    return ev


def _lookup(connection: Connection, project_id: str, tree_hash: bytes,
            params_hash: str) -> bytes | None:
    row = connection.execute(
        select(derivations.c.id)
        .where(derivations.c.project_id == project_id,
               derivations.c.kind == KIND,
               derivations.c.tree_hash == tree_hash,
               derivations.c.recipe == RECIPE,
               derivations.c.params_hash == params_hash,
               derivations.c.state == "succeeded")
    ).first()
    if row is None:
        return None
    blob_hash = connection.execute(
        select(derivation_outputs.c.blob_hash)
        .where(derivation_outputs.c.project_id == project_id,
               derivation_outputs.c.derivation_id == row[0],
               derivation_outputs.c.name == OUTPUT_NAME)
    ).scalar()
    if blob_hash is None:
        return None
    body = connection.execute(
        select(blobs.c.body)
        .where(blobs.c.project_id == project_id, blobs.c.hash == blob_hash)
    ).scalar()
    return bytes(body) if body is not None else None


def _numbers(ev: CityHealthEvaluation) -> list[dict[str, Any]]:
    hi = ev.headline_impact
    rows = [
        ("health.overall_score", ev.overall_score, "score 0-100", ev.receipt_ids),
        ("health.compliant_score", ev.compliant_score, "score 0-100", ev.receipt_ids),
        ("health.people_saved", hi.people_saved, "residents", ev.receipt_ids),
        ("health.exposed_residents", hi.exposed_current, "residents", ev.receipt_ids),
        ("health.buildings_protected", hi.buildings_protected, "buildings", ev.receipt_ids),
        ("health.unplaced_residents", hi.unplaced_residents, "residents", ev.receipt_ids),
    ]
    for lock in ev.locks:
        rows.append((f"health.lock.{lock.key}", 1 if lock.ok else 0, "0 or 1", ev.receipt_ids))
    out = []
    for nid, value, unit, call_ids in rows:
        if not call_ids:
            continue  # a number without receipts must not be stored
        out.append({
            "id": nid,
            "entry": {"id": nid, "value": value, "unit": unit},
            "call_ids": list(call_ids),
        })
    return out


def _store(connection: Connection, project_id: str, tree_hash: bytes, commit_hash: bytes,
           params: dict[str, Any], ev: CityHealthEvaluation) -> None:
    derivation_id = uuid.uuid4().hex[:24]
    body = ev.model_dump_json().encode("utf-8")
    blob_hash = put_blob(connection, project_id, body, "application/json")
    connection.execute(pg_insert(derivations).values(
        project_id=project_id, id=derivation_id, kind=KIND, tree_hash=tree_hash,
        commit_hash=commit_hash, recipe=RECIPE, params=params,
        params_hash=_params_hash(params), state="succeeded",
        finished_at=datetime.now(timezone.utc),
    ).on_conflict_do_nothing())
    connection.execute(derivation_outputs.insert().values(
        project_id=project_id, derivation_id=derivation_id, name=OUTPUT_NAME, blob_hash=blob_hash,
    ))
    rows = [{"project_id": project_id, "derivation_id": derivation_id, **row} for row in _numbers(ev)]
    if rows:
        connection.execute(derived_numbers.insert(), rows)


def _postgis_eval(engine: Engine, project_id: str, ref: str, compare_to: str,
                  force: bool, current: CitySnapshot | None = None,
                  base: CitySnapshot | None = None) -> CityHealthEvaluation:
    with engine.begin() as connection:
        commit_bytes = history_query.resolve(connection, project_id, ref)
        tree_hash = history_query.root_of(connection, project_id, commit_bytes).hash
        base_commit = history_query.resolve(connection, project_id, compare_to)
        base_tree = history_query.root_of(connection, project_id, base_commit).hash
        params = {"compare_to_tree": base_tree.hex()}
        ph = _params_hash(params)
        if not force:
            cached = _lookup(connection, project_id, bytes(tree_hash), ph)
            if cached is not None:
                return CityHealthEvaluation.model_validate_json(cached).model_copy(
                    update={"cached": True})
        current = current or load_from_postgis(connection, project_id, ref)
        base = base or (current if ref == compare_to
                        else load_from_postgis(connection, project_id, compare_to))
        ev = evaluate_city_health(current, base)
        _store(connection, project_id, bytes(tree_hash), bytes(commit_bytes), params, ev)
        return ev


def get_or_evaluate(source: DataSource, project_id: str, ref: str = "baseline",
                    compare_to: str = "baseline", force: bool = False,
                    current: CitySnapshot | None = None,
                    base: CitySnapshot | None = None) -> CityHealthEvaluation:
    """The City Health evaluation of ``ref`` against ``compare_to``, cached.

    ``current`` and ``base`` skip the snapshot loads when the caller already has
    them (the auto-utopia endpoint holds the source snapshot in memory).
    """
    if isinstance(source, FixtureSource):
        return _fixture_eval(source, project_id, ref, compare_to, force, current, base)
    from ..sources import PostGISSource
    if isinstance(source, PostGISSource):
        return _postgis_eval(source.engine, project_id, ref, compare_to, force, current, base)
    raise RuntimeError(f"data source {source.name} cannot evaluate city health")
