"""Deterministic quick planner: min-cost flow, data-driven capacity & land use, joint loop (Phases 5 & 7)."""

from __future__ import annotations

import json
import math
import uuid
from collections import Counter, defaultdict
from typing import Any

import numpy as np
from sqlalchemy import select, update
from sqlalchemy.engine import Engine

from ..db import projects
from ..grid import COMPARED
from ..history import query as history_query
from ..history.commits import BASELINE, PROPOSAL_PREFIX, Author, commit_state
from ..network import M_LAT, M_LON, metres
from ..plan.build import GREEN, rectangles
from ..save_city.evaluate import Inputs, MissingInputs, _anchor, _band, _feature, _lines, _point, _polygon, evaluate_step
from ..save_city.snapshot import RevisionSource
from ..sources import PostGISSource
from ..workflow.tiling import boundary_mask
from .evaluate import evaluate_proposal
from .flow import solve_min_cost_flow
from .models import Scorecard, StrategySpec

AUTHOR = Author("agent", "Quick planner")


def _build_districts(grid: Any, baseline_pop: np.ndarray, pop_after: np.ndarray,
                     moves: list[tuple[int, int, float, float]]) -> list[dict[str, Any]]:
    arrivals: Counter[int] = Counter()
    for _, target, count, _ in moves:
        arrivals[target] += count
    if not arrivals:
        return []
    block = 10
    by_block: dict[tuple[int, int], list[int]] = defaultdict(list)
    for cell in sorted(arrivals):
        r, c = divmod(cell, grid.w)
        by_block[(r // block, c // block)].append(cell)

    features: list[dict[str, Any]] = []
    for (br, bc), cells in sorted(by_block.items()):
        polys = []
        for left, top, right, bottom in rectangles(set(cells), grid.w):
            w, _, _, n = grid.bounds(top * grid.w + left)
            _, s, e, _ = grid.bounds(bottom * grid.w + right)
            polys.append([[[w, s], [e, s], [e, n], [w, n], [w, s]]])
        moved_in = sum(arrivals[c] for c in cells)
        res_after = sum(float(pop_after[c]) for c in cells)
        area_ha = sum(grid.cell_area(c) / 10_000.0 for c in cells)
        features.append({
            "type": "Feature",
            "id": f"D-{br:02d}-{bc:02d}",
            "geometry": {"type": "MultiPolygon", "coordinates": polys},
            "properties": {
                "action": "receive",
                "district": f"{br:02d}-{bc:02d}",
                "cells": len(cells),
                "area_ha": round(area_ha, 2),
                "residents_before": round(sum(float(baseline_pop[c]) for c in cells)),
                "residents_moved_in": round(moved_in),
                "residents_after": round(res_after),
                "density_per_ha": round(res_after / max(0.01, area_ha), 1),
            },
        })
    return features


def _assign_freed_land(
    grid: Any,
    origins: list[int],
    hazards: dict[str, np.ndarray],
    spec: StrategySpec,
    *,
    solar_band: np.ndarray | None,
    elev_band: np.ndarray | None,
    greenness_band: np.ndarray | None,
    waterway_cells: set[int],
    protected_cells: set[int],
    cover_green: np.ndarray,
) -> tuple[list[dict[str, Any]], float, float]:
    """Assign freed cells to flood storage, habitat, park, clean power, or open use."""
    if not origins:
        return [], 0.0, 0.0

    fav = spec.favoured_freed_use
    solar_vals = solar_band[origins] if solar_band is not None else np.array([])
    solar_thresh = float(np.nanpercentile(solar_vals[np.isfinite(solar_vals)], 65)) if len(solar_vals) and np.isfinite(solar_vals).any() else math.inf
    elev_vals = elev_band[origins] if elev_band is not None else np.array([])
    elev_low = float(np.nanpercentile(elev_vals[np.isfinite(elev_vals)], 40)) if len(elev_vals) and np.isfinite(elev_vals).any() else math.inf

    by_use: dict[str, list[int]] = defaultdict(list)
    total_mwp = 0.0
    total_storage_m3 = 0.0
    cell_area_m2 = grid.cell_area(0) if grid.n else 10_000.0

    for cell in origins:
        if cell in protected_cells or (greenness_band is not None and np.isfinite(greenness_band[cell]) and greenness_band[cell] >= 0.65):
            scores = {"habitat": 3.0, "park": 1.5, "flood_storage": 1.0, "clean_power": 0.0}
        else:
            r_flood = float(hazards.get("flood_river:in_zone", np.zeros(1))[cell]) if "flood_river:in_zone" in hazards else 0.0
            c_flood = float(hazards.get("flood_coast", np.zeros(1))[cell]) if "flood_coast" in hazards else 0.0
            w_fire = float(hazards.get("wildfire:in_zone", np.zeros(1))[cell]) if "wildfire:in_zone" in hazards else 0.0
            near_water = cell in waterway_cells or (elev_band is not None and np.isfinite(elev_band[cell]) and elev_band[cell] <= elev_low)
            solar_ok = solar_band is not None and np.isfinite(solar_band[cell]) and solar_band[cell] >= solar_thresh and r_flood <= 0 and c_flood <= 0

            scores = {
                "flood_storage": (2.5 if r_flood > 0 or c_flood > 0 else 0.4) + (1.0 if near_water else 0.0),
                "habitat": (2.0 if w_fire > 0 or cover_green[cell] >= 0.3 else 0.8),
                "park": 1.6,
                "clean_power": 2.4 if solar_ok else 0.2,
            }
        if fav in scores:
            scores[fav] += 1.5
        best_use = max(scores, key=lambda k: (scores[k], k))
        by_use[best_use].append(cell)
        if best_use == "clean_power":
            open_share = max(0.25, 1.0 - float(cover_green[cell]))
            total_mwp += (cell_area_m2 * open_share * 0.0865) / 1000.0
        elif best_use == "flood_storage":
            total_storage_m3 += cell_area_m2 * 0.45

    label_map = {
        "flood_storage": "floodable river & detention park",
        "habitat": "restored habitat & firebreak forest",
        "park": "neighbourhood resilience park",
        "clean_power": "solar & clean energy reserve",
    }
    features: list[dict[str, Any]] = []
    for use_key, cells in sorted(by_use.items()):
        polys = []
        for left, top, right, bottom in rectangles(set(cells), grid.w):
            w, _, _, n = grid.bounds(top * grid.w + left)
            _, s, e, _ = grid.bounds(bottom * grid.w + right)
            polys.append([[[w, s], [e, s], [e, n], [w, n], [w, s]]])
        area_ha = sum(grid.cell_area(c) / 10_000.0 for c in cells)
        props: dict[str, Any] = {
            "action": "freed_land",
            "new_use": label_map.get(use_key, use_key),
            "use_code": use_key,
            "cells": len(cells),
            "area_ha": round(area_ha, 2),
        }
        if use_key == "clean_power":
            props["clean_power_mwp"] = round(total_mwp, 2)
        if use_key == "flood_storage":
            props["flood_storage_m3"] = round(total_storage_m3, 1)
        features.append({
            "type": "Feature",
            "id": f"F-{use_key}",
            "geometry": {"type": "MultiPolygon", "coordinates": polys},
            "properties": props,
        })
    return features, total_mwp, total_storage_m3


def _nearest_distance_penalties(
    grid: Any,
    cells: list[int],
    anchors: list[tuple[float, float]],
    scale: float,
) -> dict[int, float]:
    if not cells or not anchors or scale <= 0:
        return {}
    lat0 = grid.north - grid.h * grid.px / 2
    cos_lat = math.cos(math.radians(lat0))
    ax = np.array([lon * M_LON * cos_lat for lon, _ in anchors])
    ay = np.array([lat * M_LAT for _, lat in anchors])
    out: dict[int, float] = {}
    for cell in cells:
        lon, lat = grid.center(int(cell))
        cx, cy = lon * M_LON * cos_lat, lat * M_LAT
        d_min = float(np.min(np.hypot(ax - cx, ay - cy)))
        out[cell] = scale * min(d_min, 3000.0)
    return out


def _protected_mask(inputs: Inputs, grid: Any) -> set[int]:
    out: set[int] = set()
    try:
        for feat in inputs.features("osm.protected_areas"):
            geom = feat.get("geometry")
            if geom and geom.get("type") in {"Polygon", "MultiPolygon"}:
                m = boundary_mask(geom, grid.west, grid.north, grid.px, grid.px, grid.w, grid.h).ravel()
                out.update(int(i) for i in np.flatnonzero(m))
    except MissingInputs:
        pass
    return out


def _waterway_cells(inputs: Inputs, grid: Any) -> set[int]:
    out: set[int] = set()
    try:
        for line, _ in _lines(inputs.features("osm.waterways")):
            for pt in line:
                ci = grid.cell_of(*pt[:2])
                if ci is not None:
                    out.add(int(ci))
    except MissingInputs:
        pass
    return out


def _optional_band(inputs: Inputs, key: str, band: str, expected_len: int) -> np.ndarray | None:
    try:
        g = inputs.raster(key, {band})
        if g.n == expected_len and g.has(band):
            return np.asarray(g.bands[band])
    except MissingInputs:
        pass
    return None


def solve_quick_plan(
    engine: Engine,
    project_id: str,
    revision: int,
    *,
    branch: str | None = None,
    spec: StrategySpec | None = None,
    explanation: str | None = None,
    select_if_unset: bool = True,
) -> tuple[str, bytes, Scorecard]:
    """Run the deterministic quick planner for a project revision and commit a proposal branch."""
    spec = spec or StrategySpec(id="quick", name="Quick balanced plan")
    source = RevisionSource(engine, project_id, revision)
    inputs = Inputs(source, project_id)

    grid = inputs.raster("grid.hazards", set(COMPARED) | {"population", "built_surface", "flood_river", "quake_pga"})
    boundary = inputs.boundary()
    resident = np.nan_to_num(_band(grid, "population"))
    built = np.nan_to_num(_band(grid, "built_surface"))

    try:
        cover = inputs.raster("grid.cover", {"land_cover:built-up"} | {"land_cover:" + g for g in GREEN})
        built_up = np.nan_to_num(_band(cover, "land_cover:built-up"))
        cover_green = sum(np.nan_to_num(_band(cover, "land_cover:" + g)) for g in GREEN)
    except MissingInputs:
        built_up = np.where(built > 0, 1.0, 0.0)
        cover_green = np.zeros(grid.n, dtype=np.float64)

    hazards: dict[str, np.ndarray] = {}
    exposed = np.zeros(grid.n, dtype=bool)
    known = np.ones(grid.n, dtype=bool)
    for name in COMPARED:
        if grid.has(name):
            vals = np.asarray(grid.bands[name])
            if name == "liquefaction:in_zone" and grid.has("quake_pga"):
                quake = np.asarray(grid.bands["quake_pga"])
                vals = np.where(~np.isfinite(vals) & (quake < 0.1), 0, vals)
            hazards[name] = np.nan_to_num(vals)
            exposed |= np.nan_to_num(vals) > 0
            known &= np.isfinite(vals)
    if not exposed.any() and grid.has("flood_river"):
        vals = np.asarray(grid.bands["flood_river"])
        hazards["flood_river:in_zone"] = np.nan_to_num(vals)
        exposed |= np.nan_to_num(vals) > 0

    inside = boundary_mask(boundary, grid.west, grid.north, grid.px, grid.px, grid.w, grid.h).ravel()
    occupied = resident > 0
    origins = [int(i) for i in np.flatnonzero(occupied & (exposed | ~inside))]
    areas = np.repeat([grid.cell_area(r * grid.w) / 10_000.0 for r in range(grid.h)], grid.w)
    densities = resident[occupied & inside] / np.maximum(0.01, areas[occupied & inside])
    base_cap = float(np.percentile(densities, 90, method="nearest")) if len(densities) else 250.0

    # Data-driven receiving capacity: incorporate building heights if present.
    height_band = _optional_band(inputs, "grid.buildings", "building_height_100m", grid.n)
    protected = _protected_mask(inputs, grid)
    waterways = _waterway_cells(inputs, grid)
    solar_band = _optional_band(inputs, "grid.energy", "solar_pvout", grid.n)
    elev_band = _optional_band(inputs, "grid.terrain", "elevation", grid.n)
    greenness_band = _optional_band(inputs, "grid.habitat", "greenness", grid.n)

    receive_mask = inside & known & ~exposed & (cover_green < 0.5)
    for p_cell in protected:
        receive_mask[p_cell] = False
    if spec.allow_brownfield_growth:
        receive_mask &= (built > 0) | (built_up >= 0.25)
    else:
        receive_mask &= (built > 0) & (built_up >= 0.5)

    room: dict[int, float] = {}
    cap_mult = spec.density_cap_multiplier
    for idx in np.flatnonzero(receive_mask):
        cell_cap = base_cap * cap_mult
        if height_band is not None and np.isfinite(height_band[idx]) and height_band[idx] > 0:
            # Taller existing districts accommodate higher density safely; low-rise capped slightly lower.
            cell_cap = max(base_cap * 0.75, min(base_cap * 1.4, base_cap * (height_band[idx] / 12.0) * cap_mult))
        avail = cell_cap * float(areas[idx]) - float(resident[idx])
        if avail > 0.5:
            room[int(idx)] = avail

    demand = {i: float(resident[i]) for i in origins if resident[i] > 0}
    lat0 = math.radians(grid.north - grid.px * grid.h / 2)
    kx, ky = grid.px * M_LON * math.cos(lat0), grid.px * M_LAT

    transit_anchors: list[tuple[float, float]] = []
    try:
        transit_anchors = [a for f in inputs.features("osm.transit_stops") if (a := _anchor(f)) is not None]
    except MissingInputs:
        pass
    service_anchors: list[tuple[float, float]] = []
    try:
        service_anchors = [a for f in inputs.features("osm.amenities") if (a := _anchor(f)) is not None]
    except MissingInputs:
        pass
    park_anchors: list[tuple[float, float]] = []
    try:
        park_anchors = [a for f in inputs.features("osm.parks") if (a := _anchor(f)) is not None]
    except MissingInputs:
        pass

    # Joint loop (Phase 7): iterate relocation -> freed land -> interventions -> refine access penalties.
    receive_cells = sorted(room)
    best_obj = math.inf
    best_bundle: dict[str, Any] | None = None
    dynamic_parks = list(park_anchors)

    for _it in range(3):
        t_scale = (0.35 if spec.prefer_transit_corridors else 0.12) * (spec.weights.transit_access / 350.0)
        s_scale = 0.08 * (spec.weights.service_access / 250.0)
        p_scale = 0.08 * (spec.weights.park_access / 200.0)

        pen_t = _nearest_distance_penalties(grid, receive_cells, transit_anchors, t_scale)
        pen_s = _nearest_distance_penalties(grid, receive_cells, service_anchors, s_scale)
        pen_p = _nearest_distance_penalties(grid, receive_cells, dynamic_parks, p_scale)
        combined_pen = {
            c: pen_t.get(c, 0.0) + pen_s.get(c, 0.0) + pen_p.get(c, 0.0)
            for c in receive_cells
        }

        flow = solve_min_cost_flow(
            demand, room, grid.w, kx, ky,
            target_penalty=combined_pen,
            max_move_m=spec.max_move_m,
        )
        pop_after = resident.copy()
        for oc, tc, amt, _ in flow.moves:
            pop_after[oc] -= amt
            pop_after[tc] += amt
        for oc in flow.unplaced:
            pass  # unplaced stay in place

        freed_cells = [i for i in origins if pop_after[i] <= 0.5]
        freed_features, clean_mwp, flood_m3 = _assign_freed_land(
            grid, freed_cells, hazards, spec,
            solar_band=solar_band, elev_band=elev_band, greenness_band=greenness_band,
            waterway_cells=waterways, protected_cells=protected, cover_green=cover_green,
        )
        for feat in freed_features:
            if (a := _anchor(feat)) is not None and "park" in str((feat.get("properties") or {}).get("new_use", "")):
                dynamic_parks.append(a)

        # Ranked domain interventions using shared evaluators.
        prior_moves = [(oc, tc, amt) for oc, tc, amt, _ in flow.moves]
        housing_prior = {"housing": {"outputs": {"moves": prior_moves}, "receipt_ids": sorted(inputs.receipts)}}
        crossings_feats: list[dict[str, Any]] = []
        parks_feats: list[dict[str, Any]] = []
        shelters_feats: list[dict[str, Any]] = []
        plantings_feats: list[dict[str, Any]] = []
        hardened_feats: list[dict[str, Any]] = []
        extra_receipts: set[str] = set()

        for step_key, cap_limit, target_list in (
            ("roads", spec.max_crossings, crossings_feats),
            ("parks", 3, parks_feats),
            ("shelters", spec.max_shelters, shelters_feats),
            ("heat", spec.max_plantings, plantings_feats),
            ("transmission", spec.max_hardened_lines, hardened_feats),
        ):
            if cap_limit <= 0:
                continue
            res = evaluate_step(source, project_id, revision, step_key, prior={**housing_prior, "roads": {"outputs": {}, "receipt_ids": []}})
            extra_receipts.update(res.get("receipt_ids", ()))
            sc = res.get("scene")
            if sc and sc.get("features", {}).get("features"):
                target_list.extend(sc["features"]["features"][:cap_limit])

        total_unplaced = sum(flow.unplaced.values())
        moved = sum(amt for _, _, amt, _ in flow.moves)
        mean_m = (sum(amt * d for _, _, amt, d in flow.moves) / moved) if moved > 0 else 0.0
        max_m = max((d for _, _, _, d in flow.moves), default=0.0)
        obj = (
            spec.weights.hazard_exposure * total_unplaced
            + spec.weights.move_distance * mean_m * max(1.0, moved) * 0.001
            - spec.weights.clean_power * clean_mwp
            - spec.weights.flood_storage * (flood_m3 / 10_000.0)
        )
        bundle = {
            "flow": flow,
            "pop_after": pop_after,
            "moved": moved,
            "unplaced": total_unplaced,
            "mean_m": mean_m,
            "max_m": max_m,
            "freed_cells": freed_cells,
            "freed_features": freed_features,
            "clean_mwp": clean_mwp,
            "flood_m3": flood_m3,
            "crossings": crossings_feats,
            "parks": parks_feats,
            "shelters": shelters_feats,
            "plantings": plantings_feats,
            "hardened": hardened_feats,
            "receipts": sorted(inputs.receipts | extra_receipts),
        }
        if obj < best_obj - 1e-3:
            best_obj = obj
            best_bundle = bundle
        else:
            break

    assert best_bundle is not None
    flow = best_bundle["flow"]
    districts = _build_districts(grid, resident, best_bundle["pop_after"], flow.moves)
    moves_payload = [
        {"from_cell": oc, "to_cell": tc, "residents": round(amt, 2), "distance_m": round(d, 1)}
        for oc, tc, amt, d in flow.moves
    ]
    state_payload = {
        "population": [round(float(v), 3) for v in best_bundle["pop_after"]],
        "moved_residents": round(best_bundle["moved"], 2),
        "unplaced_residents": round(best_bundle["unplaced"], 2),
        "mean_move_m": round(best_bundle["mean_m"], 1) if best_bundle["moved"] > 0 else None,
        "max_move_m": round(best_bundle["max_m"], 1) if best_bundle["moved"] > 0 else None,
        "freed_cells": best_bundle["freed_cells"],
        "clean_power_mwp": round(best_bundle["clean_mwp"], 2),
        "flood_storage_m3": round(best_bundle["flood_m3"], 1),
        "coarsen_factor": flow.coarsen_factor,
    }
    layers: dict[str, list[dict[str, Any]]] = {
        "plan.districts": districts,
        "plan.freed_land": best_bundle["freed_features"],
    }
    if best_bundle["crossings"]:
        layers["plan.crossings"] = best_bundle["crossings"]
    if best_bundle["parks"]:
        layers["plan.parks"] = best_bundle["parks"]
    if best_bundle["shelters"]:
        layers["plan.shelters"] = best_bundle["shelters"]
    if best_bundle["plantings"]:
        layers["plan.plantings"] = best_bundle["plantings"]
    if best_bundle["hardened"]:
        layers["plan.hardened_lines"] = best_bundle["hardened"]

    blobs: dict[str, tuple[bytes, str]] = {
        "blobs/plan.moves": (json.dumps(moves_payload, separators=(",", ":")).encode("utf-8"), "application/json"),
        "blobs/planner.state": (json.dumps(state_payload, separators=(",", ":")).encode("utf-8"), "application/json"),
        "blobs/planner.spec": (spec.model_dump_json().encode("utf-8"), "application/json"),
    }
    if explanation:
        blobs["blobs/planner.explanation"] = (
            json.dumps({"explanation": explanation}, separators=(",", ":")).encode("utf-8"),
            "application/json",
        )

    branch_name = branch or f"{PROPOSAL_PREFIX}quick-{uuid.uuid4().hex[:10]}"
    with engine.begin() as connection:
        base_ref = history_query.get_ref(connection, project_id, BASELINE)
        if base_ref is None:
            raise ValueError(f"Project {project_id} has no baseline commit")
        base_commit = bytes(base_ref["commit_hash"])
        commit = commit_state(
            connection,
            project_id,
            branch_name,
            base_commit,
            layers=layers,
            blobs=blobs,
            author=AUTHOR,
            message=f"{spec.name}: {round(best_bundle['moved']):,} moved, {round(best_bundle['unplaced']):,} unplaced",
            receipt_ids=best_bundle["receipts"],
        )
        if select_if_unset:
            cur_sel = connection.scalar(select(projects.c.selected_proposal).where(projects.c.id == project_id))
            if cur_sel is None:
                connection.execute(update(projects).where(projects.c.id == project_id).values(selected_proposal=branch_name))

    scorecard = evaluate_proposal(PostGISSource(engine), project_id, branch_name, weights=spec.weights)
    return branch_name, commit, scorecard
