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
import logging
import os
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

from sqlalchemy.engine import Engine

from ..opendata.fetch import Fetcher
from ..pangeai.toolkit import Toolkit, ToolkitUnavailable, ToolResult, open_toolkit
from . import assets as grid_assets
from . import check, pipeline, recipe, store, tiling

log = logging.getLogger(__name__)

# The toolkit asks to call again after retry_after_s while exports build.
MAX_WAIT_S = float(os.environ.get("PANGEAI_MAX_WAIT_S", 45 * 60))
MIN_RETRY_S, MAX_RETRY_S = 5.0, 120.0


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


# Splitting stops after this many levels (each level splits a refused part again).
MAX_SPLIT_DEPTH = 3


def _area_bbox(step_args: dict[str, Any], bbox: list[float]) -> list[float]:
    area = step_args.get("area") or {}
    return list(area.get("bbox") or bbox)


async def fetch_sized(toolkit: Toolkit, step: recipe.Step, bbox: list[float], *, session: str,
                      boundary: dict[str, Any] | None, workdir: Path, save, on_wait=None,
                      sleep=asyncio.sleep, on_part=None) -> ToolResult:
    """Call a step; when the toolkit refuses it as too large, fetch it in tiles and merge.

    export_grid parts are planned from the refusal's cell and band counts
    (workflow.tiling.grid_tiles), export_features parts by quadrants; a refused part is
    split again, up to MAX_SPLIT_DEPTH levels. Every part is saved as a receipt and the
    merged result lists all their call ids. Other tools are returned unchanged.
    """
    result = await call_until_done(toolkit, step.tool, step.args, session=session, on_wait=on_wait, sleep=sleep)
    save(result)
    if result.finished or step.tool not in ("export_grid", "export_features") \
            or not tiling.is_size_refusal(result.message):
        return result

    def plan(area: list[float], refused: ToolResult) -> list[list[float]]:
        if step.tool == "export_features":
            return tiling.quadrants(area)
        size = tiling.refused_size(refused.message) or tiling.estimate_size(
            area, float(step.args.get("cell_m") or 100), len(step.args.get("layers") or [1]))
        tiles = tiling.grid_tiles(area, *size)
        return tiles if len(tiles) > 1 else tiling.quadrants(area)

    parts: list[ToolResult] = []

    async def fetch(area: list[float], refused: ToolResult, depth: int) -> str | None:
        tiles = plan(area, refused)
        for n, tile in enumerate(tiles):
            if on_part:
                on_part(f"part {len(parts) + 1}, level {depth}, tile {n + 1} of {len(tiles)}")
            args = {**step.args, "area": {"bbox": tile}}
            part = await call_until_done(toolkit, step.tool, args, session=session, on_wait=on_wait, sleep=sleep)
            save(part)
            if part.finished:
                parts.append(part)
                continue
            if tiling.is_size_refusal(part.message) and depth < MAX_SPLIT_DEPTH:
                problem = await fetch(tile, part, depth + 1)
                if problem:
                    return problem
                continue
            return part.message or part.status
        return None

    problem = await fetch(_area_bbox(step.args, bbox), result, 1)
    if problem:
        result.message = f"split into tiles after the toolkit refused the size; a tile failed: {problem}"
        return result
    workdir.mkdir(parents=True, exist_ok=True)
    first = parts[0]
    if step.tool == "export_grid":
        files = [next(f for f in p.files if f.suffix.lower() in (".tif", ".tiff")) for p in parts]
        out = workdir / f"{step.key}.tif"
        merged = await asyncio.to_thread(tiling.mosaic, files, out, boundary)
        payload = {**(first.payload or {}), "width": merged["width"], "height": merged["height"],
                   "tiles": len(parts)}
    else:
        files = [next(f for f in p.files if f.suffix in (".geojson", ".json")) for p in parts]
        out = workdir / f"{step.key}.geojson"
        count = await asyncio.to_thread(tiling.merge_features, files, out)
        payload = {**(first.payload or {}), "count": count, "tiles": len(parts)}
    return ToolResult(
        tool=step.tool, args=step.args, status="finished", call_id=first.call_id,
        data_version=first.data_version,
        summary=f"merged from {len(parts)} tiles under the toolkit's size limits",
        payload=payload, retry_after_s=None, message=None, files=[out],
        file_records=[], ts_utc=first.ts_utc, part_call_ids=[p.call_id for p in parts if p.call_id],
    )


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
    tiles_dir = Path(tempfile.mkdtemp(prefix=f"tiles-{project_id}-"))
    try:
        results: dict[str, ToolResult] = {}
        skipped: list[str] = []
        boundary = store.get_boundary(engine, project_id)
        for i, step in enumerate(steps):
            store.update_job(engine, job_id, step=step.title, steps_done=i, message=None)

            def waiting(result: ToolResult, delay: float, step=step) -> None:
                store.update_job(engine, job_id, message=f"PangeAI is building this export; next try in {int(delay)} s. {result.summary or ''}".strip())

            def part(note: str, step=step) -> None:
                store.update_job(engine, job_id, step=f"{step.title}: too large for one call, {note}")

            result = await fetch_sized(
                toolkit, step, place["bbox"], session=session, boundary=boundary, workdir=tiles_dir,
                save=lambda r: store.save_receipt(engine, project_id, job_id, r),
                on_wait=waiting, sleep=sleep, on_part=part)
            if result.finished:
                results[step.key] = result
                continue
            reason = result.message or result.status
            if step.required:
                _fail(engine, project_id, job_id, f"{step.title}: {reason}",
                      keep_ready=project["current_revision"] is not None)
                return
            skipped.append(f"{step.title}: {reason}")

        feature_layers = []
        for kind in recipe.FEATURE_KINDS:
            result = results.get(f"features.{kind}")
            files = [f for f in (result.files if result else []) if f.suffix in (".geojson", ".json")]
            if result and files:
                feature_layers.append((f"osm.{kind}", recipe.FEATURE_TITLES[kind], result.receipt_ids, files[0]))
        # Grid exports become revision assets; an invalid grid is skipped, not fatal.
        assets, skipped_grids = grid_assets.collect(steps, results)
        skipped += skipped_grids

        receipt_ids = [c for r in results.values() for c in r.receipt_ids]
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
        shutil.rmtree(tiles_dir, ignore_errors=True)
        if own and toolkit is not None:
            await toolkit.aclose()


def _fail(engine: Engine, project_id: str, job_id: str, message: str, keep_ready: bool = False) -> None:
    store.update_job(engine, job_id, state="failed", message=message)
    store.update_project(engine, project_id, status="ready" if keep_ready else "failed", message=message)
