"""The stages of an import after the PangeAI exports: open data, city build, imagery, analysis.

PangeAI is the preferred source (Elias, 2026-12-06). The open-data adapters of
twin_api.opendata only fill gaps: an adapter that stands in for a PangeAI layer is
skipped when list_layers reports that layer available. Every stage is optional: a
failure is reported on the job and the revision is published without that stage's
output. Only the PangeAI exports marked required in recipe.py can fail an import.

Order: open data -> city build (twin_api.city.build) -> ortho image from the
find_scenes scene (workflow.imagery), unless an open-data adapter (PNOA orthophotos
for Spain, twin_api.opendata.pnoa) already gave the ``ortho`` part -> analysis (twin_api.analyze). The output is
an ``Extras`` that run.import_city hands to store.publish_revision.
"""

from __future__ import annotations

import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from ..analyze import analyze
from ..analyze.inputs import AnalyzeInput, Input
from ..city import build as city_build
from ..opendata import Context, open_fetcher, registry
from ..opendata.fetch import Fetcher, SourceReceipt
from ..pangeai.toolkit import ToolResult
from ..storage import LocalStorage, default_storage
from . import imagery

log = logging.getLogger(__name__)


# Progress calls at most: five open-data adapters, city, LiDAR, image, agreement, analysis.
STAGES = 10


@dataclass
class Extras:
    feature_layers: list[tuple[str, str, list[str], Path]] = field(default_factory=list)
    numbers: list[dict[str, Any]] = field(default_factory=list)
    assets: list[dict[str, Any]] = field(default_factory=list)
    city_parts: dict[str, bytes] = field(default_factory=dict)
    receipts: list[SourceReceipt] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    comparisons: list[dict[str, Any]] = field(default_factory=list)

    @property
    def receipt_ids(self) -> list[str]:
        return [r.call_id for r in self.receipts]


def pangeai_available(results: dict[str, ToolResult]) -> set[str]:
    """Layer names list_layers reports as available, empty when it was not called."""
    listed = results.get("list_layers")
    layers = ((listed.payload or {}).get("layers") or []) if listed else []
    return {layer["name"] for layer in layers if layer.get("available") and layer.get("name")}


def built_focus(results: dict[str, ToolResult], cell_deg: float = 0.01) -> tuple[float, float] | None:
    """Centre of the ~1 km cell with the most building footprints in the PangeAI export,
    or None without one. Used to centre detail such as the 25 cm orthophotos."""
    result = results.get("features.buildings")
    files = [f for f in (result.files if result else []) if f.suffix in (".geojson", ".json")]
    if not files:
        return None
    try:
        features = json.loads(files[0].read_text(encoding="utf-8")).get("features") or []
    except (OSError, ValueError):
        return None
    counts: dict[tuple[int, int], int] = {}
    for feature in features:
        coords = (feature.get("geometry") or {}).get("coordinates")
        while isinstance(coords, list) and coords and isinstance(coords[0], list):
            coords = coords[0]
        if not (isinstance(coords, list) and len(coords) >= 2):
            continue
        key = (int(coords[0] // cell_deg), int(coords[1] // cell_deg))
        counts[key] = counts.get(key, 0) + 1
    if not counts:
        return None
    (cx, cy), _ = max(counts.items(), key=lambda kv: kv[1])
    return round((cx + 0.5) * cell_deg, 5), round((cy + 0.5) * cell_deg, 5)


def _json_bytes(part: dict[str, Any]) -> bytes:
    return (json.dumps(part, separators=(",", ":")) + "\n").encode()


def run_stages(*, project: dict[str, Any], boundary: dict[str, Any] | None,
               results: dict[str, ToolResult], feature_layers: list[tuple[str, str, list[str], Path]],
               check_numbers: list[dict[str, Any]], progress: Callable[[str], None], workdir: Path,
               fetcher: Fetcher | None = None, storage: LocalStorage | None = None,
               acquired: tuple[Extras, dict[str, city_build.Source]] | None = None) -> Extras:
    """Run the stages after the PangeAI exports. Never raises for a failed stage.

    Layer files stay in ``workdir``, so the caller keeps it until the revision is published.
    """
    storage = storage or default_storage()
    bbox = (project["place"] or {})["bbox"]
    extras, open_layers = acquired if acquired is not None else download_open_data(
        project=project, boundary=boundary, results=results, progress=progress, workdir=workdir, fetcher=fetcher,
    )
    _city(project, bbox, results, check_numbers, open_layers, progress, extras, workdir, fetcher, storage)
    _agreement(results, extras, progress)
    _analysis(project, bbox, results, feature_layers, open_layers, check_numbers, progress, extras, workdir)
    extras.assets = [_store_asset(a, storage) for a in extras.assets]
    return extras


def _store_asset(asset: dict[str, Any], storage: LocalStorage) -> dict[str, Any]:
    if "storage_key" in asset:
        return asset
    stored = storage.put(asset.pop("path"))
    return {**asset, "storage_key": stored.key, "bytes": stored.bytes, "sha256": stored.sha256}


# --- open data ---------------------------------------------------------------------

# Open-data adapters run side by side (each mostly waits on its own server); a failed
# adapter is tried again after ADAPTER_RETRY_S, ADAPTER_ATTEMPTS times in all.
ADAPTER_WORKERS = 4
ADAPTER_ATTEMPTS = 2
ADAPTER_RETRY_S = 5.0


def needs_exports(adapter: Any) -> bool:
    """Adapters that read the PangeAI exports (PNOA centres its detail on the buildings)
    wait for them; the others start together with the exports."""
    return bool(getattr(adapter, "needs_exports", False))


def download_open_data(*, project, boundary, results, progress, workdir, fetcher=None,
                       which: Callable[[Any], bool] | None = None):
    """Fetch supported supplemental sources before assembling the revision.
    ``which`` picks a subset of the registry's adapters (all by default)."""
    extras = Extras()
    bbox = (project["place"] or {})["bbox"]
    layers = _open_data(project, boundary, bbox, results, progress, extras, workdir, fetcher, which)
    return extras, layers


def merge_open_data(first: tuple[Extras, dict], second: tuple[Extras, dict]) -> tuple[Extras, dict]:
    """One result of two download_open_data calls, first's entries first."""
    a, b = first[0], second[0]
    merged = Extras(
        feature_layers=a.feature_layers + b.feature_layers, numbers=a.numbers + b.numbers,
        assets=a.assets + b.assets, city_parts={**a.city_parts, **b.city_parts},
        receipts=a.receipts + b.receipts, skipped=a.skipped + b.skipped,
        comparisons=a.comparisons + b.comparisons,
    )
    return merged, {**first[1], **second[1]}


def _run_adapter(adapter, ctx: Context, progress):
    progress(f"Open data: {adapter.title}")
    for attempt in range(1, ADAPTER_ATTEMPTS + 1):
        try:
            return adapter.run(ctx), None
        except Exception as exc:  # noqa: BLE001 - one source never fails the import
            log.warning("adapter %s failed (attempt %d): %s", adapter.key, attempt, exc)
            if attempt == ADAPTER_ATTEMPTS:
                return None, exc
            time.sleep(ADAPTER_RETRY_S)
    return None, None


def _open_data(project, boundary, bbox, results, progress, extras: Extras, workdir: Path,
               fetcher: Fetcher | None, which: Callable[[Any], bool] | None = None
               ) -> dict[str, city_build.Source]:
    available = pangeai_available(results)
    candidates = [a for a in registry.ADAPTERS if which is None or which(a)]
    adapters, notes = registry.select(candidates, available)
    extras.skipped += [f"Open data not needed, {n}" for n in notes]
    if not adapters:
        return {}
    try:
        fetcher = fetcher or open_fetcher()
    except Exception as exc:  # noqa: BLE001 - open data is optional
        extras.skipped.append(f"Open data: {exc}")
        return {}
    ctx = Context(project_id=project["id"], name=project["name"], bbox=bbox, boundary=boundary,
                  fetcher=fetcher, workdir=workdir / "opendata", focus=built_focus(results))
    open_layers: dict[str, city_build.Source] = {}
    with ThreadPoolExecutor(max_workers=ADAPTER_WORKERS) as pool:
        runs = [pool.submit(_run_adapter, adapter, ctx, progress) for adapter in adapters]
        outcomes = [run.result() for run in runs]  # registry order, whatever finishes first
    for adapter, (out, exc) in zip(adapters, outcomes):
        if out is None:
            extras.skipped.append(f"{adapter.title}: {type(exc).__name__}: {exc}")
            continue
        extras.receipts += out.receipts
        extras.skipped += [f"{adapter.title}: {s}" for s in out.skipped]
        extras.numbers += out.numbers
        extras.city_parts.update(out.city_parts)
        for layer in out.layers:
            extras.feature_layers.append((layer.key, layer.title, layer.receipt_ids, layer.path))
            open_layers[layer.key] = city_build.Source(layer.path, list(layer.receipt_ids))
        for asset in out.assets:
            extras.assets.append({
                "key": asset.key, "kind": asset.kind, "title": asset.title, "path": asset.path,
                "media_type": asset.media_type, "receipt_ids": list(asset.receipt_ids), "meta": asset.meta,
            })
            if asset.kind == "geojson":
                # GeoJSON assets (catastro.parts) also feed the city build and the analysis.
                open_layers[asset.key] = city_build.Source(asset.path, list(asset.receipt_ids))
    return open_layers


# --- city build and imagery --------------------------------------------------------

def _city(project, bbox, results, check_numbers, open_layers, progress, extras: Extras, workdir: Path,
          fetcher: Fetcher | None, storage: LocalStorage) -> None:
    progress("3D city: buildings, roads, trees and hazard grids")
    try:
        inputs = city_build.inputs_from_import(project["id"], project["boundary_ref"], bbox, results,
                                               check_numbers, open_layers)
        parts = city_build.build_parts(inputs)
    except Exception as exc:  # noqa: BLE001 - the twin is optional for a revision
        log.exception("city build of %s failed", project["id"])
        extras.skipped.append(f"3D city: {type(exc).__name__}: {exc}")
        return
    _manual_lidar(project["id"], parts, progress, extras, workdir, storage)
    scene = results.get("find_scenes")
    if "ortho" in extras.city_parts:
        pass  # PNOA orthophotos (open data) are finer than the 10 m Sentinel-2 image.
    elif scene is not None and (scene.payload or {}).get("scene"):
        progress("3D city: Sentinel-2 aerial image")
        try:
            fetcher = fetcher or open_fetcher()
            ortho, images, receipts = imagery.ortho_from_scene(
                scene.payload, scene.call_id, bbox, parts["meta"]["frame"]["origin"], fetcher,
                workdir / "ortho")
            parts["ortho"] = ortho
            extras.receipts += receipts
            extras.city_parts.update(images)
        except Exception as exc:  # noqa: BLE001
            log.exception("ortho of %s failed", project["id"])
            extras.skipped.append(f"Aerial image: {type(exc).__name__}: {exc}")
    extras.city_parts.update({name: _json_bytes(part) for name, part in parts.items()
                              if name not in extras.city_parts})


def _manual_lidar(project_id: str, parts: dict[str, Any], progress: Callable[[str], None],
                  extras: Extras, workdir: Path, storage: LocalStorage) -> None:
    # The first supported inbox is the Valencia CNIG flight in UTM zone 30N.
    inbox = storage.root / "_inbox" / "valencia"
    if project_id != "valencia" or not (inbox / "manifest.json").is_file():
        return
    progress("3D city: manually acquired Valencia LiDAR")
    try:
        from ..lidar.manual import import_tiles

        meta = parts["meta"]
        assets, receipts, terrain = import_tiles(
            inbox, workdir / "lidar", storage, meta["frame"]["origin"], meta["extent"],
        )
    except Exception as exc:  # noqa: BLE001 - LiDAR is optional for the city
        log.exception("manual LiDAR import of %s failed", project_id)
        extras.skipped.append(f"Manual LiDAR: {type(exc).__name__}: {exc}")
        return
    grids = parts["grids"]["grids"]
    grids[:] = [grid for grid in grids if grid["key"] != "elevation"] + [terrain]
    meta["parts"]["grids"] = {
        "count": len(grids),
        "receipt_ids": sorted({receipt for grid in grids for receipt in grid["receipt_ids"]}),
    }
    extras.assets.extend(assets)
    extras.receipts.extend(receipts)


# --- source agreement --------------------------------------------------------------

def _agreement(results, extras: Extras, progress: Callable[[str], None]) -> None:
    """Compare sources of the same quantity (twin_api.agreement); optional like every stage."""
    progress("Source agreement")
    grids_part = extras.city_parts.get("grids")
    meta_part = extras.city_parts.get("meta")
    if not grids_part or not meta_part:
        return
    try:
        city_grids = json.loads(grids_part)["grids"]
        frame_origin = json.loads(meta_part)["frame"]["origin"]
        pangeai_grids = {}
        for key, result in results.items():
            if not key.startswith("grid.") or not result.call_id:
                continue
            tifs = [f for f in result.files if f.suffix.lower() in (".tif", ".tiff")]
            if tifs:
                pangeai_grids[key] = (tifs[0], [result.call_id])
        from ..agreement.stage import compare_revision

        comparisons, notes = compare_revision(
            pangeai_grids=pangeai_grids, city_grids=city_grids, frame_origin=frame_origin)
    except Exception as exc:  # noqa: BLE001 - a failed stage never fails the import
        log.exception("source agreement failed")
        extras.skipped.append(f"Agreement: {type(exc).__name__}: {exc}")
        return
    extras.comparisons += [c.model_dump(mode="json") for c in comparisons]
    extras.skipped += notes


# --- analysis ----------------------------------------------------------------------

def _analysis(project, bbox, results, feature_layers, open_layers, check_numbers, progress,
              extras: Extras, workdir: Path) -> None:
    progress("Analysis: exposure, buildings, services, green space and heat")
    grids = {}
    for key, result in results.items():
        if not key.startswith("grid."):
            continue
        tifs = [f for f in result.files if f.suffix.lower() in (".tif", ".tiff")]
        if tifs and result.call_id:
            grids[key] = Input(tifs[0], [result.call_id], result.data_version,
                               (result.payload or {}).get("cell_m"))
    features = {key: Input(path, list(receipts)) for key, _title, receipts, path in feature_layers}
    features.update({key: Input(src.path, list(src.receipt_ids)) for key, src in open_layers.items()})
    try:
        out = analyze(AnalyzeInput(project_id=project["id"], name=project["name"], bbox=bbox,
                                   grids=grids, features=features, check_numbers=check_numbers),
                      workdir / "analysis")
    except Exception as exc:  # noqa: BLE001
        log.exception("analysis of %s failed", project["id"])
        extras.skipped.append(f"Analysis: {type(exc).__name__}: {exc}")
        return
    extras.numbers += out.numbers
    extras.feature_layers += out.layers
    extras.skipped += [f"Analysis: {s}" for s in out.skipped]
