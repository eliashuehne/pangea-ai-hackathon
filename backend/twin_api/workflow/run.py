"""The two worker jobs of a project.

locate: find_place for the name the user typed, then check_city for the boundary it
returns. The project waits in ``located`` for confirmation or goes directly to
``importing`` when the request includes automatic import.

import: the PangeAI exports of twin_api.workflow.recipe, polled until they finish,
then one new revision in PostGIS: boundary, feature layers, the check numbers and
the grid files as assets (twin_api.workflow.assets).

Project states: locating -> located | not_found | failed; located -> importing ->
ready | failed. A failed import of a project that already has a revision keeps it.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from dataclasses import replace
import tempfile
import time
from pathlib import Path
from typing import Any

from sqlalchemy.engine import Engine

from ..opendata.fetch import Fetcher
from ..pangeai.toolkit import Toolkit, ToolkitUnavailable, ToolResult, open_toolkit
from . import assets as grid_assets
from . import check, pipeline, recipe, store

log = logging.getLogger(__name__)

# The toolkit asks to call again after retry_after_s while exports build.
MAX_WAIT_S = float(os.environ.get("PANGEAI_MAX_WAIT_S", 45 * 60))
MIN_RETRY_S, MAX_RETRY_S = 5.0, 120.0
# A refused export_grid is asked again at a coarser cell_m, at most this often.
MAX_CELL_RETRIES = 2
# A refused export_features carries children that split the area (into up to 4 parts per level);
# dense cores such as central Karachi needed more than 3 levels. Follow this many levels.
MAX_SPLIT_DEPTH = 8


def _children(result: ToolResult) -> list[dict[str, Any]]:
    """The child areas of an area_too_large refusal, or []."""
    children = (result.extras or {}).get("children")
    return children if isinstance(children, list) else []


def _merge_parts(args: dict[str, Any], parts: list[ToolResult]) -> ToolResult:
    """One finished result for a split export_features: a merged GeoJSON file and the
    leaf parts. The children hold each feature once, so a plain concatenation is right."""
    leaves = [leaf for part in parts for leaf in (part.parts or [part])]
    features: list[Any] = []
    anchor = None
    for part in parts:
        files = [f for f in part.files if f.suffix in (".geojson", ".json")]
        if not files:
            continue
        anchor = anchor or files[0]
        features += json.loads(files[0].read_text(encoding="utf-8")).get("features") or []
    files = []
    if anchor is not None:
        merged = anchor.with_name(f"{parts[0].call_id}-merged.geojson")
        merged.write_text(json.dumps({"type": "FeatureCollection", "features": features},
                                     separators=(",", ":")), encoding="utf-8")
        files = [merged]
    first = parts[0]
    return ToolResult(
        tool="export_features", args=args, status="finished", call_id=first.call_id,
        data_version=first.data_version, summary=f"{len(leaves)} parts, {len(features)} features",
        payload=None, retry_after_s=None, message=None, files=files, file_records=[], parts=leaves,
    )


async def _export_parts(toolkit: Toolkit, args: dict[str, Any], children: list[dict[str, Any]], *,
                        session: str, on_wait=None, sleep=asyncio.sleep, on_part=None,
                        done: list[int] | None = None, depth: int = 1, prefix: str = "") -> ToolResult:
    """Export every child of a refused export_features, splitting again on a new refusal
    until MAX_SPLIT_DEPTH. on_part(result, done, label) fires for each finished leaf part."""
    done = done if done is not None else [0]
    parts: list[ToolResult] = []
    for i, child in enumerate(children):
        label = f"part {prefix}{i + 1}"
        part = await call_until_done(toolkit, "export_features", {**args, "area": child},
                                     session=session, on_wait=on_wait, sleep=sleep)
        if not part.finished and depth < MAX_SPLIT_DEPTH and _children(part):
            part = await _export_parts(toolkit, args, _children(part), session=session,
                                       on_wait=on_wait, sleep=sleep, on_part=on_part, done=done,
                                       depth=depth + 1, prefix=f"{prefix}{i + 1}.")
            if not part.finished:
                return part  # the message names the failed part already
        elif not part.finished:
            return replace(part, message=f"{label} failed: {part.message or part.status}",
                           parts=[*parts, part])
        parts.append(part)
        if not part.parts:  # leaf part; nested splits fire on_part inside
            done[0] += 1
            if on_part:
                on_part(part, done[0], label)
    return _merge_parts(args, parts)


async def call_until_done(toolkit: Toolkit, tool: str, args: dict[str, Any], *, session: str,
                          on_wait=None, sleep=asyncio.sleep) -> ToolResult:
    deadline = time.monotonic() + MAX_WAIT_S
    while True:
        result = await toolkit.call(tool, args, session=session)
        if result.status != "call_again":
            return result
        if time.monotonic() >= deadline:
            result.message = f"still building after {int(MAX_WAIT_S / 60)} minutes: {result.summary}"
            result.status = "error"
            return result
        delay = min(MAX_RETRY_S, max(MIN_RETRY_S, float(result.retry_after_s or 30)))
        if on_wait:
            on_wait(result, delay)
        await sleep(delay)


async def call_step(toolkit: Toolkit, step: recipe.Step, *, session: str,
                    on_wait=None, sleep=asyncio.sleep, on_retry=None, on_part=None) -> ToolResult:
    """One recipe step. An export_grid refused as too large is asked again with a coarser
    cell_m (recipe.coarser_cell_m reads the limits out of the toolkit's message), at most
    MAX_CELL_RETRIES times. on_retry(result, old_cell_m, new_cell_m) fires per retry.
    An export_features refused with children exports every child and merges the parts;
    on_part(result, done, label) fires for each finished part."""
    args = dict(step.args)
    retries = 0
    while True:
        result = await call_until_done(toolkit, step.tool, args, session=session,
                                       on_wait=on_wait, sleep=sleep)
        if result.finished:
            return result
        if step.tool == "export_features" and _children(result):
            return await _export_parts(toolkit, args, _children(result), session=session,
                                       on_wait=on_wait, sleep=sleep, on_part=on_part)
        if step.tool != "export_grid" or retries >= MAX_CELL_RETRIES:
            return result
        coarser = recipe.coarser_cell_m(int(args.get("cell_m") or 0), result.message)
        if coarser is None:
            return result
        if on_retry:
            on_retry(result, args["cell_m"], coarser)
        args = {**args, "cell_m": coarser}
        retries += 1


def _strip_preview(candidate: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in candidate.items() if k != "preview"}


async def locate(
    engine: Engine, project_id: str, job_id: str, toolkit: Toolkit | None = None,
    *, import_queue_id: int | None = None,
) -> str | None:
    project = store.get_project(engine, project_id)
    if project is None:
        return None
    session = f"project:{project_id}:job:{job_id}"
    store.update_job(engine, job_id, state="running", step="find_place", steps_total=2)
    own = toolkit is None
    try:
        toolkit = toolkit or await open_toolkit()
    except ToolkitUnavailable as exc:
        _fail(engine, project_id, job_id, str(exc))
        return None
    try:
        query = {k: v for k, v in (project["query"] or {}).items() if v not in (None, "")}
        found = await call_until_done(toolkit, "find_place", query, session=session)
        store.save_receipt(engine, project_id, job_id, found)
        candidates = ((found.payload or {}).get("candidates") or []) if found.finished else []
        if not candidates:
            message = found.message or "No place with a boundary matched."
            store.update_project(engine, project_id, status="not_found", message=message)
            store.update_job(engine, job_id, state="succeeded", step=None, steps_done=1, message=message)
            return None
        candidate = candidates[0]
        place = {**_strip_preview(candidate), "call_id": found.call_id}
        store.update_project(engine, project_id, boundary_ref=candidate["ref"], place=place)
        if candidate.get("preview"):
            store.set_boundary(engine, project_id, candidate["preview"])

        store.update_job(engine, job_id, step="check_city", steps_done=1)
        checked = await call_until_done(toolkit, "check_city", {"boundary_ref": candidate["ref"]}, session=session)
        store.save_receipt(engine, project_id, job_id, checked)
        if not checked.finished:
            _fail(engine, project_id, job_id, checked.message or "check_city did not finish")
            return None
        summary = check.summarize(checked.payload or {}, checked.call_id, checked.data_version)
        summary["numbers"] = check.numbers(project_id, project["name"], checked.payload or {},
                                           checked.call_id, checked.data_version)
        if import_queue_id is not None:
            if not place.get("bbox"):
                _fail(engine, project_id, job_id, "The city boundary has no bounding box.")
                return None
            return store.continue_to_import(engine, project_id, job_id, import_queue_id, summary)
        store.update_project(engine, project_id, status="located", check=summary, message=None)
        store.update_job(engine, job_id, state="succeeded", step=None, steps_done=2)
    except Exception as exc:  # noqa: BLE001 - the job records why it failed
        log.exception("locate %s failed", project_id)
        _fail(engine, project_id, job_id, f"{type(exc).__name__}: {exc}")
    finally:
        if own and toolkit is not None:
            await toolkit.aclose()
    return None


async def import_city(engine: Engine, project_id: str, job_id: str, toolkit: Toolkit | None = None,
                      sleep=asyncio.sleep, fetcher: Fetcher | None = None) -> None:
    """Run the import recipe and publish a revision. fetcher: open data (default OPENDATA_MODE)."""
    project = store.get_project(engine, project_id)
    if project is None:
        return
    place = project["place"] or {}
    steps = recipe.import_steps(project["boundary_ref"], place["bbox"])
    session = f"project:{project_id}:job:{job_id}"
    store.update_job(engine, job_id, state="running", steps_total=len(steps))
    own = toolkit is None
    try:
        toolkit = toolkit or await open_toolkit()
    except ToolkitUnavailable as exc:
        _fail(engine, project_id, job_id, str(exc), keep_ready=project["current_revision"] is not None)
        return
    try:
        results: dict[str, ToolResult] = {}
        skipped: list[str] = []
        for i, step in enumerate(steps):
            store.update_job(engine, job_id, step=step.title, steps_done=i, message=None)

            def waiting(result: ToolResult, delay: float, step=step) -> None:
                store.update_job(engine, job_id, message=f"PangeAI is building this export; next try in {int(delay)} s. {result.summary or ''}".strip())

            def retried(result: ToolResult, old_m: int, new_m: int, i=i) -> None:
                store.save_receipt(engine, project_id, job_id, result)
                steps[i] = replace(steps[i], args={**steps[i].args, "cell_m": new_m},
                                   title=steps[i].title.replace(f"({old_m} m)", f"({new_m} m)"))
                store.update_job(engine, job_id, step=steps[i].title,
                                 message=f"The grid is too large at {old_m} m; PangeAI is asked again at {new_m} m.")

            def part_done(part: ToolResult, done: int, label: str, step=step) -> None:
                store.save_receipt(engine, project_id, job_id, part)
                store.update_job(engine, job_id,
                                 message=f"{step.title}: {label} exported (area split by PangeAI).")

            result = await call_step(toolkit, step, session=session,
                                     on_wait=waiting, sleep=sleep, on_retry=retried,
                                     on_part=part_done)
            store.save_receipt(engine, project_id, job_id, result)
            if result.finished:
                results[step.key] = result
                continue
            reason = result.message or result.status
            if step.required:
                _fail(engine, project_id, job_id, f"{steps[i].title}: {reason}",
                      keep_ready=project["current_revision"] is not None)
                return
            skipped.append(f"{steps[i].title}: {reason}")

        feature_layers = []
        for kind in recipe.FEATURE_KINDS:
            result = results.get(f"features.{kind}")
            files = [f for f in (result.files if result else []) if f.suffix in (".geojson", ".json")]
            if result and files:
                feature_layers.append((f"osm.{kind}", recipe.FEATURE_TITLES[kind], result.call_ids, files[0]))
        # Grid exports become revision assets; an invalid grid is skipped, not fatal.
        assets, skipped_grids = grid_assets.collect(steps, results)
        skipped += skipped_grids

        receipt_ids = [c for r in results.values() for c in r.call_ids]
        checked = project["check"] or {}
        receipt_ids += [c for c in [place.get("call_id"), checked.get("call_id")] if c]
        versions = {r.data_version for r in results.values() if r.data_version}
        check_numbers = checked.get("numbers") or []

        # Open data for the gaps, 3D city, aerial image, analysis (workflow.pipeline).
        store.update_job(engine, job_id, steps_total=len(steps) + pipeline.STAGES, steps_done=len(steps))
        done = [len(steps)]

        def progress(title: str) -> None:
            store.update_job(engine, job_id, step=title, steps_done=min(done[0], len(steps) + pipeline.STAGES - 1),
                             message=None)
            done[0] += 1

        with tempfile.TemporaryDirectory(prefix=f"import-{project_id}-") as tmp:
            extras = await asyncio.to_thread(
                pipeline.run_stages, project=project, boundary=store.get_boundary(engine, project_id),
                results=results, feature_layers=feature_layers, check_numbers=check_numbers,
                progress=progress, workdir=Path(tmp), fetcher=fetcher)
            for receipt in extras.receipts:
                store.save_source_receipt(engine, project_id, job_id, receipt)
            skipped += extras.skipped
            revision = store.publish_revision(
                engine, project_id, job_id,
                data_version=",".join(sorted(versions)) or checked.get("data_version"),
                receipt_ids=receipt_ids + extras.receipt_ids,
                feature_layers=feature_layers + extras.feature_layers,
                numbers=check_numbers + extras.numbers,
                assets=assets + extras.assets,
                city_parts=extras.city_parts,
                comparisons=extras.comparisons,
            )
        message = ("Skipped: " + " | ".join(skipped)) if skipped else None
        store.update_job(engine, job_id, state="succeeded", step=None, steps_done=len(steps) + pipeline.STAGES,
                         revision=revision, message=message)
    except Exception as exc:  # noqa: BLE001 - the job records why it failed
        log.exception("import %s failed", project_id)
        _fail(engine, project_id, job_id, f"{type(exc).__name__}: {exc}",
              keep_ready=project["current_revision"] is not None)
    finally:
        if own and toolkit is not None:
            await toolkit.aclose()


def _fail(engine: Engine, project_id: str, job_id: str, message: str, keep_ready: bool = False) -> None:
    store.update_job(engine, job_id, state="failed", message=message)
    store.update_project(engine, project_id, status="ready" if keep_ready else "failed", message=message)
