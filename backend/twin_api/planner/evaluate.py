"""Shared deterministic proposal evaluation and scorecard caching (Phase 3)."""

from __future__ import annotations

import hashlib
import json
import math
import uuid
from datetime import datetime, timezone
from typing import Any

import numpy as np
from sqlalchemy import desc, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import Connection, Engine

from ..db import blobs, derivation_outputs, derived_numbers, derivations, projects, refs
from ..grid import COMPARED
from ..history import query as history_query
from ..history.commits import BASELINE, PROPOSAL_PREFIX
from ..history.hashing import canonical
from ..history.objects import get_tree, put_blob
from ..network import M_LAT, M_LON, connect, node_near, sample_road
from ..plan.build import GREEN
from ..save_city.evaluate import Inputs, MissingInputs, _band, _lines, _anchor
from ..save_city.snapshot import RevisionSource
from ..sources import DataSource, PostGISSource
from ..workflow.tiling import boundary_mask
from .models import ObjectiveWeights, ProposalAuthor, ProposalKind, ProposalSummary, Scorecard, ScorecardMetrics
from .proposals import resolve_selected_proposal

KIND = "proposal_scorecard"
RECIPE = "twin_api.planner.evaluate@1"
OUTPUT_NAME = "scorecard.json"


def _params_hash(baseline_tree: bytes, weights: ObjectiveWeights) -> str:
    payload = {"baseline_tree": baseline_tree.hex(), "weights": weights.model_dump(mode="json")}
    return hashlib.sha256(canonical(payload)).hexdigest()


def _blob_json(connection: Connection, project_id: str, root: Any, entry_name: str) -> dict[str, Any] | list[Any] | None:
    entry = root.entries.get(entry_name)
    if entry is None or entry[0] != "blob":
        return None
    row = connection.execute(
        select(blobs.c.body).where(blobs.c.project_id == project_id, blobs.c.hash == entry[1])
    ).first()
    if row is None or row.body is None:
        return None
    try:
        return json.loads(bytes(row.body).decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None


def _proposal_layer(connection: Connection, project_id: str, commit: bytes, key: str,
                    legacy: str | None = None) -> dict[str, Any] | None:
    found = history_query.layer_geojson(connection, project_id, commit, key)
    if found is not None:
        return found
    return history_query.layer_geojson(connection, project_id, commit, legacy) if legacy else None


def _rasterize_proposal_moves(
    grid: Any,
    districts_fc: dict[str, Any] | None,
    freed_fc: dict[str, Any] | None,
    baseline_pop: np.ndarray,
) -> tuple[np.ndarray, float, float, float | None, float | None, set[int]]:
    """Estimate cell-level population and freed cells from plan GeoJSON layers (for v0e or hand-edited plans)."""
    pop = np.nan_to_num(baseline_pop.copy())
    freed_cells: set[int] = set()
    moved = 0.0

    if freed_fc:
        for feat in freed_fc.get("features") or ():
            geom = feat.get("geometry")
            if not geom or geom.get("type") not in {"Polygon", "MultiPolygon"}:
                continue
            mask = boundary_mask(geom, grid.west, grid.north, grid.px, grid.px, grid.w, grid.h).ravel()
            idxs = np.flatnonzero(mask)
            for idx in idxs:
                freed_cells.add(int(idx))
                if pop[idx] > 0:
                    moved += float(pop[idx])
                    pop[idx] = 0.0

    added_total = 0.0
    if districts_fc:
        for feat in districts_fc.get("features") or ():
            geom = feat.get("geometry")
            props = feat.get("properties") or {}
            if not geom or geom.get("type") not in {"Polygon", "MultiPolygon"}:
                continue
            moved_in = float(props.get("residents_moved_in") or props.get("residents") or 0.0)
            if moved_in <= 0 and props.get("action") != "receive":
                continue
            mask = boundary_mask(geom, grid.west, grid.north, grid.px, grid.px, grid.w, grid.h).ravel()
            idxs = np.flatnonzero(mask)
            if len(idxs) and moved_in > 0:
                per_cell = moved_in / len(idxs)
                pop[idxs] += per_cell
                added_total += moved_in

    moved = max(moved, added_total)
    return pop, moved, 0.0, None, None, freed_cells


def _green_delta_ha(
    grid: Any,
    cover_grid: Any | None,
    freed_fc: dict[str, Any] | None,
    plantings_fc: dict[str, Any] | None,
    freed_cells: set[int],
) -> float:
    cell_ha = (grid.cell_area(0) / 10_000.0) if grid.n else 1.0
    delta_ha = 0.0
    if freed_fc and cover_grid is not None:
        green_today = np.zeros(grid.n, dtype=np.float64)
        for name in GREEN:
            key = f"land_cover:{name}"
            if cover_grid.has(key):
                green_today += np.nan_to_num(np.asarray(cover_grid.bands[key]))
        for idx in freed_cells:
            delta_ha += max(0.0, 1.0 - float(green_today[idx])) * cell_ha
    elif freed_cells:
        delta_ha += len(freed_cells) * cell_ha * 0.5
    if plantings_fc:
        delta_ha += len(plantings_fc.get("features") or ()) * 0.25
    return round(delta_ha, 2)


def _compute_scorecard(
    connection: Connection,
    engine: Engine,
    project_id: str,
    proposal_ref: str,
    commit: bytes,
    baseline_commit: bytes,
    revision: int,
    weights: ObjectiveWeights,
) -> tuple[Scorecard, dict[str, tuple[float, list[str]]]]:
    root = history_query.root_of(connection, project_id, commit)
    rev_source = RevisionSource(engine, project_id, revision)
    inputs = Inputs(rev_source, project_id)
    limitations: list[str] = []

    try:
        hazards_grid = inputs.raster("grid.hazards", set(COMPARED) | {"population", "built_surface", "flood_river", "hot_days", "quake_pga"})
    except MissingInputs as exc:
        raise ValueError(str(exc)) from None

    baseline_pop = np.nan_to_num(_band(hazards_grid, "population"))
    exposed_mask = np.zeros(hazards_grid.n, dtype=bool)
    for name in COMPARED:
        if hazards_grid.has(name):
            vals = np.asarray(hazards_grid.bands[name])
            if name == "liquefaction:in_zone" and hazards_grid.has("quake_pga"):
                quake = np.asarray(hazards_grid.bands["quake_pga"])
                vals = np.where(~np.isfinite(vals) & (quake < 0.1), 0, vals)
            exposed_mask |= np.nan_to_num(vals) > 0
    if not exposed_mask.any() and hazards_grid.has("flood_river"):
        exposed_mask |= np.nan_to_num(np.asarray(hazards_grid.bands["flood_river"])) > 0

    exposed_before = round(float(baseline_pop[exposed_mask].sum()))

    districts_fc = _proposal_layer(connection, project_id, commit, "plan.districts")
    freed_fc = _proposal_layer(connection, project_id, commit, "plan.freed_land")
    crossings_fc = _proposal_layer(connection, project_id, commit, "plan.crossings", "save-city.roads")
    parks_fc = _proposal_layer(connection, project_id, commit, "plan.parks", "save-city.parks")
    shelters_fc = _proposal_layer(connection, project_id, commit, "plan.shelters", "save-city.shelters")
    plantings_fc = _proposal_layer(connection, project_id, commit, "plan.plantings", "save-city.heat")
    hardened_fc = _proposal_layer(connection, project_id, commit, "plan.hardened_lines", "save-city.transmission")
    if districts_fc is None:
        districts_fc = _proposal_layer(connection, project_id, commit, "save-city.housing")

    state_blob = _blob_json(connection, project_id, root, "blobs/planner.state")
    moves_blob = _blob_json(connection, project_id, root, "blobs/plan.moves")
    meta_blob = _blob_json(connection, project_id, root, "blobs/plan.meta")

    freed_cells: set[int] = set()
    mean_move_m: float | None = None
    max_move_m: float | None = None
    unplaced = 0.0
    moved = 0.0
    clean_power_mwp = 0.0
    flood_storage_m3 = 0.0

    if isinstance(state_blob, dict) and isinstance(state_blob.get("population"), list) and len(state_blob["population"]) == hazards_grid.n:
        pop_after = np.asarray(state_blob["population"], dtype=np.float64)
        moved = float(state_blob.get("moved_residents", 0.0))
        unplaced = float(state_blob.get("unplaced_residents", 0.0))
        mean_move_m = state_blob.get("mean_move_m")
        max_move_m = state_blob.get("max_move_m")
        freed_cells = set(int(i) for i in state_blob.get("freed_cells", ()))
        clean_power_mwp = float(state_blob.get("clean_power_mwp", 0.0))
        flood_storage_m3 = float(state_blob.get("flood_storage_m3", 0.0))
    else:
        pop_after, moved, unplaced, mean_move_m, max_move_m, freed_cells = _rasterize_proposal_moves(
            hazards_grid, districts_fc, freed_fc, baseline_pop
        )
        if isinstance(meta_blob, dict):
            moved = float(meta_blob.get("residents_moved", moved))
            mean_move_m = meta_blob.get("move_distance_mean_m", mean_move_m)
            max_move_m = meta_blob.get("move_distance_max_m", max_move_m)
        elif isinstance(moves_blob, list) and moves_blob:
            moved = float(sum(float(item.get("residents", 0)) for item in moves_blob if isinstance(item, dict)))

    if freed_fc and not clean_power_mwp and not flood_storage_m3:
        for feat in freed_fc.get("features") or ():
            props = feat.get("properties") or {}
            clean_power_mwp += float(props.get("clean_power_mwp") or 0.0)
            flood_storage_m3 += float(props.get("flood_storage_m3") or 0.0)

    exposed_after = round(float(pop_after[exposed_mask].sum()))
    total_pop = float(pop_after.sum())

    # Road connectivity during river flood (including proposed crossings).
    road_connected_pct: float | None = None
    try:
        river_name = "flood_river:in_zone" if hazards_grid.has("flood_river:in_zone") else "flood_river"
        river_band = _band(hazards_grid, river_name)
        roads = inputs.features("osm.roads")
        safe_segs = []
        for line, props in _lines(roads):
            kind = props.get("highway") or props.get("class")
            if kind in {"footway", "steps", "path", "bridleway", "cycleway", "construction"}:
                continue
            seg = sample_road(line, hazards_grid.cell_of, river_band)
            if seg["cells"] and seg["len_any"] <= 0:
                safe_segs.append(seg)
        if crossings_fc:
            for line, _ in _lines(crossings_fc.get("features") or ()):
                seg = sample_road(line, hazards_grid.cell_of, river_band)
                if seg["cells"]:
                    safe_segs.append(seg)
        if safe_segs:
            uf, cell_node = connect(safe_segs)
            comp_pop: dict[Any, float] = {}
            for i in np.flatnonzero(pop_after > 0):
                node = node_near(cell_node, int(i), hazards_grid.w, hazards_grid.h)
                if node is not None:
                    root_n = uf.find(node)
                    comp_pop[root_n] = comp_pop.get(root_n, 0.0) + float(pop_after[i])
            if comp_pop and total_pop > 0:
                road_connected_pct = round(100.0 * max(comp_pop.values()) / total_pop, 1)
    except MissingInputs:
        limitations.append("Road network or river flood grid missing for connectivity.")

    # Spatial proximity helper (300m park, 1000m shelter, 500m transit).
    lat0 = hazards_grid.north - hazards_grid.h * hazards_grid.px / 2
    cos_lat = math.cos(math.radians(lat0))

    def _access_pct(anchors: list[tuple[float, float]], radius_m: float, mask_idxs: np.ndarray | None = None) -> float | None:
        idxs = mask_idxs if mask_idxs is not None else np.flatnonzero(pop_after > 0)
        denom = float(pop_after[idxs].sum())
        if denom <= 0 or not anchors:
            return 0.0 if denom > 0 else None
        centres = np.array([hazards_grid.center(int(i)) for i in idxs])
        rx = centres[:, 0] * M_LON * cos_lat
        ry = centres[:, 1] * M_LAT
        r2 = radius_m ** 2
        covered = np.zeros(len(idxs), dtype=bool)
        for lon, lat in anchors:
            sx, sy = lon * M_LON * cos_lat, lat * M_LAT
            covered |= (rx - sx) ** 2 + (ry - sy) ** 2 <= r2
        return round(100.0 * float(pop_after[idxs][covered].sum()) / denom, 1)

    park_access_pct: float | None = None
    try:
        park_anchors = [a for f in inputs.features("osm.parks") if (a := _anchor(f)) is not None]
        if parks_fc:
            park_anchors.extend(a for f in parks_fc.get("features") or () if (a := _anchor(f)) is not None)
        if freed_fc:
            for f in freed_fc.get("features") or ():
                use = str((f.get("properties") or {}).get("new_use") or "")
                if "park" in use or "forest" in use or "wetland" in use:
                    if (a := _anchor(f)) is not None:
                        park_anchors.append(a)
        park_access_pct = _access_pct(park_anchors, 300.0)
    except MissingInputs:
        limitations.append("OSM parks missing for park access check.")

    shelter_access_pct: float | None = None
    try:
        shelter_anchors = [a for f in inputs.features("osm.shelters") if (a := _anchor(f)) is not None]
        if shelters_fc:
            shelter_anchors.extend(a for f in shelters_fc.get("features") or () if (a := _anchor(f)) is not None)
        shelter_access_pct = _access_pct(shelter_anchors, 1000.0)
    except MissingInputs:
        limitations.append("OSM shelters missing for shelter reach check.")

    transit_access_pct: float | None = None
    try:
        transit_anchors = [a for f in inputs.features("osm.transit_stops") if (a := _anchor(f)) is not None]
        transit_access_pct = _access_pct(transit_anchors, 500.0)
    except MissingInputs:
        limitations.append("OSM transit stops missing for transit access check.")

    # Heat without shade
    heat_unshaded: int | None = None
    try:
        heat_grid = inputs.raster("grid.heat", {"hot_days", "tree_height"})
        if heat_grid.n == hazards_grid.n and heat_grid.has("hot_days") and heat_grid.has("tree_height"):
            hot = np.asarray(heat_grid.bands["hot_days"])
            canopy = np.asarray(heat_grid.bands["tree_height"])
            valid = np.isfinite(hot) & np.isfinite(canopy) & (pop_after > 0)
            if valid.any():
                thresh = float(np.percentile(hot[valid], 75))
                shaded = set()
                if plantings_fc:
                    for f in plantings_fc.get("features") or ():
                        if (a := _anchor(f)) is not None and (ci := hazards_grid.cell_of(*a)) is not None:
                            shaded.add(int(ci))
                unshaded = valid & (hot >= thresh) & (canopy < 3.0)
                if shaded:
                    mask_arr = np.ones(hazards_grid.n, dtype=bool)
                    mask_arr[list(shaded)] = False
                    unshaded &= mask_arr
                heat_unshaded = round(float(pop_after[unshaded].sum()))
    except MissingInputs:
        pass

    cover_grid = None
    try:
        cover_grid = inputs.raster("grid.cover", {"land_cover:" + g for g in GREEN})
    except MissingInputs:
        pass
    green_delta = _green_delta_ha(hazards_grid, cover_grid, freed_fc, plantings_fc, freed_cells)

    if hardened_fc and not limitations:
        pass  # receipt already captured below

    # Composite 0..100 score
    safety_ratio = 1.0 if exposed_before == 0 else max(0.0, 1.0 - exposed_after / max(1.0, float(exposed_before)))
    place_ratio = 1.0 if (moved + unplaced) <= 0 else max(0.0, 1.0 - unplaced / max(1.0, moved + unplaced))
    conn_score = (road_connected_pct / 100.0) if road_connected_pct is not None else 0.7
    park_score = (park_access_pct / 100.0) if park_access_pct is not None else 0.6
    shelter_score = (shelter_access_pct / 100.0) if shelter_access_pct is not None else 0.6
    transit_score = (transit_access_pct / 100.0) if transit_access_pct is not None else 0.6
    green_score = 1.0 if green_delta >= 0 else max(0.0, 1.0 + green_delta / 50.0)
    move_penalty = min(0.15, (mean_move_m or 0.0) / 50_000.0)

    overall = (
        45.0 * safety_ratio
        + 15.0 * place_ratio
        + 12.0 * conn_score
        + 10.0 * park_score
        + 8.0 * shelter_score
        + 5.0 * transit_score
        + 5.0 * green_score
        - 100.0 * move_penalty
    )
    overall = round(max(0.0, min(100.0, overall)), 1)
    compliant = exposed_after <= exposed_before and green_delta >= -0.01

    receipt_ids = sorted(inputs.receipts)
    if not receipt_ids:
        # Collect commit receipts if grid inputs had none recorded in assets
        c_row = connection.execute(
            select(history_query.commits.c.receipt_ids).where(
                history_query.commits.c.project_id == project_id,
                history_query.commits.c.hash == commit,
            )
        ).first()
        if c_row and c_row.receipt_ids:
            receipt_ids = sorted(set(c_row.receipt_ids))

    metrics = ScorecardMetrics(
        residents_exposed_before=exposed_before,
        residents_exposed_after=exposed_after,
        residents_moved=round(moved),
        unplaced_residents=round(unplaced),
        mean_move_m=round(mean_move_m, 1) if mean_move_m is not None else None,
        max_move_m=round(max_move_m, 1) if max_move_m is not None else None,
        road_connected_pct=road_connected_pct,
        park_access_pct=park_access_pct,
        shelter_access_pct=shelter_access_pct,
        transit_access_pct=transit_access_pct,
        heat_unshaded_residents=heat_unshaded,
        green_delta_ha=green_delta,
        clean_power_mwp=round(clean_power_mwp, 2),
        flood_storage_m3=round(flood_storage_m3, 1),
    )
    scorecard = Scorecard(
        proposal_ref=proposal_ref,
        commit_hash=commit.hex(),
        baseline_commit=baseline_commit.hex(),
        overall_score=overall,
        compliant=compliant,
        weights=weights.model_dump(),
        metrics=metrics,
        receipt_ids=receipt_ids,
        limitations=limitations,
        evaluated_at=datetime.now(timezone.utc).isoformat(),
    )
    numbers: dict[str, tuple[float, list[str]]] = {}
    if receipt_ids:
        numbers = {
            "planner.overall_score": (overall, receipt_ids),
            "planner.residents_exposed_after": (float(exposed_after), receipt_ids),
            "planner.residents_moved": (float(round(moved)), receipt_ids),
        }
    return scorecard, numbers


def cached_scorecard(
    connection: Connection,
    project_id: str,
    tree_hash: bytes,
    baseline_tree: bytes,
    *,
    weights: ObjectiveWeights | None = None,
) -> Scorecard | None:
    """Return a cached scorecard from ``derivations`` if present."""
    w = weights or ObjectiveWeights()
    p_hash = _params_hash(baseline_tree, w)
    deriv_id = connection.scalar(
        select(derivations.c.id).where(
            derivations.c.project_id == project_id,
            derivations.c.kind == KIND,
            derivations.c.tree_hash == tree_hash,
            derivations.c.recipe == RECIPE,
            derivations.c.params_hash == p_hash,
            derivations.c.state == "succeeded",
        ).limit(1)
    )
    if deriv_id is None:
        return None
    blob_hash = connection.scalar(
        select(derivation_outputs.c.blob_hash).where(
            derivation_outputs.c.project_id == project_id,
            derivation_outputs.c.derivation_id == deriv_id,
            derivation_outputs.c.name == OUTPUT_NAME,
        )
    )
    if blob_hash is None:
        return None
    body = connection.scalar(select(blobs.c.body).where(blobs.c.project_id == project_id, blobs.c.hash == blob_hash))
    return Scorecard.model_validate_json(bytes(body)) if body else None


def evaluate_proposal(
    source: DataSource,
    project_id: str,
    proposal_ref: str,
    *,
    weights: ObjectiveWeights | None = None,
    force: bool = False,
) -> Scorecard:
    """Evaluate any proposal commit against its city baseline and cache the scorecard."""
    if not isinstance(source, PostGISSource):
        raise ValueError("Proposal evaluation requires PostGIS storage")
    w = weights or ObjectiveWeights()
    with source.engine.begin() as connection:
        row = connection.execute(
            select(projects.c.current_revision).where(projects.c.id == project_id)
        ).first()
        if row is None or row.current_revision is None:
            raise LookupError("Unknown project or missing baseline revision")
        revision = int(row.current_revision)
        resolved = resolve_selected_proposal(connection, project_id, proposal_ref)
        if resolved is None:
            raise LookupError(f"Unknown proposal {proposal_ref}")
        ref_name, commit = resolved
        baseline_ref = history_query.get_ref(connection, project_id, BASELINE)
        if baseline_ref is None:
            raise LookupError("Baseline branch missing")
        baseline_commit = bytes(baseline_ref["commit_hash"])

        c_row = connection.execute(
            select(history_query.commits.c.tree_hash).where(
                history_query.commits.c.project_id == project_id,
                history_query.commits.c.hash == commit,
            )
        ).first()
        b_row = connection.execute(
            select(history_query.commits.c.tree_hash).where(
                history_query.commits.c.project_id == project_id,
                history_query.commits.c.hash == baseline_commit,
            )
        ).first()
        if c_row is None or b_row is None:
            raise LookupError("Commit tree missing")
        tree_hash = bytes(c_row.tree_hash)
        baseline_tree = bytes(b_row.tree_hash)

        if not force:
            cached = cached_scorecard(connection, project_id, tree_hash, baseline_tree, weights=w)
            if cached is not None:
                return cached.model_copy(update={"proposal_ref": ref_name, "commit_hash": commit.hex()})

        scorecard, numbers = _compute_scorecard(
            connection, source.engine, project_id, ref_name, commit, baseline_commit, revision, w
        )
        p_hash = _params_hash(baseline_tree, w)
        deriv_id = uuid.uuid4().hex
        now = datetime.now(timezone.utc)
        connection.execute(pg_insert(derivations).values(
            project_id=project_id, id=deriv_id, kind=KIND, tree_hash=tree_hash, commit_hash=commit,
            recipe=RECIPE, params={"baseline_tree": baseline_tree.hex(), "weights": w.model_dump()},
            params_hash=p_hash, state="succeeded", created_at=now, finished_at=now,
        ))
        out_hash = put_blob(connection, project_id, scorecard.model_dump_json().encode("utf-8"), "application/json")
        connection.execute(pg_insert(derivation_outputs).values(
            project_id=project_id, derivation_id=deriv_id, name=OUTPUT_NAME, blob_hash=out_hash,
        ))
        for num_id, (val, call_ids) in numbers.items():
            connection.execute(pg_insert(derived_numbers).values(
                project_id=project_id, derivation_id=deriv_id, id=num_id,
                entry={"id": num_id, "value": val, "unit": "score", "call_ids": call_ids},
                call_ids=call_ids,
            ))
        return scorecard


def _classify_proposal(ref_name: str) -> ProposalKind:
    short = ref_name.removeprefix(PROPOSAL_PREFIX)
    if short.startswith("quick-"):
        return "quick"
    if short.startswith("smart-"):
        return "smart"
    if short == "v0e":
        return "v0e"
    if short.startswith("save-city-"):
        return "save_city"
    if short.startswith("auto-"):
        return "auto"
    return "manual"


def list_proposals(engine: Engine, project_id: str) -> tuple[str | None, list[ProposalSummary]]:
    """List all proposal branches of a project with cached scorecards and metadata."""
    with engine.connect() as connection:
        proj = connection.execute(
            select(projects.c.id, projects.c.selected_proposal).where(projects.c.id == project_id)
        ).first()
        if proj is None:
            raise LookupError("Unknown project")
        resolved = resolve_selected_proposal(connection, project_id)
        active_ref = resolved[0] if resolved else proj.selected_proposal

        baseline_ref = history_query.get_ref(connection, project_id, BASELINE)
        baseline_tree: bytes | None = None
        if baseline_ref is not None:
            b_tree = connection.scalar(
                select(history_query.commits.c.tree_hash).where(
                    history_query.commits.c.project_id == project_id,
                    history_query.commits.c.hash == bytes(baseline_ref["commit_hash"]),
                )
            )
            baseline_tree = bytes(b_tree) if b_tree is not None else None

        rows = connection.execute(
            select(
                refs.c.name, refs.c.title, refs.c.commit_hash, refs.c.updated_at,
                history_query.commits.c.tree_hash, history_query.commits.c.message,
                history_query.commits.c.author_kind, history_query.commits.c.author,
                history_query.commits.c.created_at,
            )
            .select_from(refs.join(
                history_query.commits,
                (history_query.commits.c.project_id == refs.c.project_id)
                & (history_query.commits.c.hash == refs.c.commit_hash),
            ))
            .where(refs.c.project_id == project_id, refs.c.kind == "branch", refs.c.name.like(f"{PROPOSAL_PREFIX}%"))
            .order_by(desc(refs.c.updated_at), refs.c.name)
        ).mappings().all()

        out: list[ProposalSummary] = []
        for row in rows:
            ref_name = row["name"]
            commit = bytes(row["commit_hash"])
            tree_hash = bytes(row["tree_hash"])
            root = get_tree(connection, project_id, tree_hash)
            spec = _blob_json(connection, project_id, root, "blobs/planner.spec") if root else None
            expl = _blob_json(connection, project_id, root, "blobs/planner.explanation") if root else None
            sc = cached_scorecard(connection, project_id, tree_hash, baseline_tree) if baseline_tree else None
            if sc is not None:
                sc = sc.model_copy(update={"proposal_ref": ref_name, "commit_hash": commit.hex()})
            out.append(ProposalSummary(
                ref=ref_name,
                commit=commit.hex(),
                title=row["title"],
                message=row["message"],
                kind=_classify_proposal(ref_name),
                author=ProposalAuthor(kind=row["author_kind"], name=row["author"]),
                created_at=row["created_at"],
                selected=(ref_name == active_ref),
                strategy_name=spec.get("name") if isinstance(spec, dict) else None,
                explanation=expl.get("explanation") if isinstance(expl, dict) else None,
                scorecard=sc,
            ))
        return active_ref, out
