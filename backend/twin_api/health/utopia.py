"""Auto-utopia proposal generator for any imported city (spec 5.2).

From a loaded :class:`CitySnapshot`, moves residents off the counted worst-case
zones onto safe, already-built, non-green cells up to the city's empirical density
cap, converts the freed hazard cells to hazard-matched parks, sites ground solar
on safe open low-population cells and picks shelter buildings by a greedy 500 m
cover. Deterministic: the same snapshot produces the same proposal state,
intervention features and stats.
"""

from __future__ import annotations

import math
from collections import defaultdict
from typing import Any

import numpy as np

from ..plan.build import fill_nearest, serve_order
from ..systems.common import geom_centroid, polygon_area_m2
from .engine import _cell_geometry, _cell_of, _cover_arrays, _density_cap, _hazard_arrays
from .state_loader import CitySnapshot, ProposalStateBlob

FREED_USE = {
    "flood_river": "floodable_park",
    "flood_coast": "tidal_park",
    "landslide": "slope_forest",
    "wildfire": "firebreak_orchard",
    "liquefaction": "floodable_park",
}
SOLAR_KWP_PER_M2 = 0.0865  # Bolinger and Bolinger 2022, systems/config.json ground rule
SOLAR_MAX_CELLS = 60  # modest: about 46 ha of 100 m cells at Valencia's latitude
SOLAR_MAX_RESIDENTS = 1.0
SOLAR_MIN_OPEN_SHARE = 0.3
SHELTER_RADIUS_M = 500.0
SHELTER_MAX_SITES = 25
SHELTER_CANDIDATES = 2000  # the strongest buildings by floor area compete for sites
STOREY_M = 3.2


def _cell_polygon(meta: dict[str, Any], idx: int, inset_deg: float = 1e-6) -> dict[str, Any]:
    """The square of one grid cell as a GeoJSON polygon, slightly inset."""
    w = meta["width"]
    y, x = divmod(idx, w)
    px = meta["pixel_deg"]
    x0 = meta["west"] + x * px + inset_deg
    x1 = meta["west"] + (x + 1) * px - inset_deg
    y1 = meta["north"] - y * px - inset_deg
    y0 = meta["north"] - (y + 1) * px + inset_deg
    return {"type": "Polygon", "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]}


def _components(cells, w: int, h: int) -> list[list[int]]:
    """8-connected components of a set of cell indices, deterministic order."""
    cells = set(cells)
    out = []
    seen = set()
    for start in sorted(cells):
        if start in seen:
            continue
        comp = []
        stack = [start]
        seen.add(start)
        while stack:
            cur = stack.pop()
            comp.append(cur)
            cy, cx = divmod(cur, w)
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    ny, nx = cy + dy, cx + dx
                    nb = ny * w + nx
                    if 0 <= ny < h and 0 <= nx < w and nb in cells and nb not in seen:
                        seen.add(nb)
                        stack.append(nb)
        out.append(sorted(comp))
    out.sort(key=lambda c: (c[0]))
    return out


def _cells_geometry(meta: dict[str, Any], cells: list[int]) -> dict[str, Any]:
    polys = [_cell_polygon(meta, c)["coordinates"] for c in cells]
    if len(polys) == 1:
        return {"type": "Polygon", "coordinates": polys[0]}
    return {"type": "MultiPolygon", "coordinates": [[ring for ring in p] for p in polys]}


def _greedy_shelters(buildings: list[tuple[float, float, float]],
                     xy_of: dict[int, tuple[float, float]],
                     res: list[float],
                     radius: float, limit: int) -> list[tuple[float, float]]:
    """Pick up to ``limit`` sites that each cover the most not-yet-covered residents
    within ``radius`` metres of straight-line distance (deterministic greedy cover).
    ``buildings``: (x, y, floor area m2) in local metres; ``xy_of``: cell -> (x, y)."""
    inhabited = sorted(xy_of)
    if not inhabited or not buildings:
        return []
    b = radius
    buckets: dict[tuple[int, int], list[int]] = defaultdict(list)
    for i in inhabited:
        x, y = xy_of[i]
        buckets[(int(x // b), int(y // b))].append(i)

    def near(xm: float, ym: float) -> list[int]:
        cx, cy = int(xm // b), int(ym // b)
        out = []
        for ix in (cx - 1, cx, cx + 1):
            for iy in (cy - 1, cy, cy + 1):
                for i in buckets.get((ix, iy), ()):
                    x, y = xy_of[i]
                    if math.hypot(x - xm, y - ym) <= radius:
                        out.append(i)
        return out

    covered: set[int] = set()
    # Candidate order is fixed: the biggest floor area first, so ties never vary.
    ranked = sorted(buildings, key=lambda s: (-s[2], s[0], s[1]))[:SHELTER_CANDIDATES]
    sites: list[tuple[float, float]] = []
    used = [False] * len(ranked)
    while len(sites) < limit:
        best_k = -1
        best_gain = 0.0
        for k, (xm, ym, _a) in enumerate(ranked):
            if used[k]:
                continue
            gain = sum(res[i] for i in near(xm, ym) if i not in covered)
            if gain > best_gain + 1e-9:
                best_gain, best_k = gain, k
        if best_k < 0 or best_gain <= 0:
            break
        used[best_k] = True
        xm, ym, _a = ranked[best_k]
        sites.append((xm, ym))
        covered.update(near(xm, ym))
    return sites


def generate_utopia_proposal(snapshot: CitySnapshot) -> tuple[ProposalStateBlob, list[dict[str, Any]], dict[str, Any]]:
    if "grid.hazards" not in snapshot.grids:
        raise ValueError(f"{snapshot.project_id} has no grid.hazards asset to plan from")
    hz = snapshot.grids["grid.hazards"]
    m = hz.meta
    w, h = m["width"], m["height"]
    n = w * h
    hz_data = _hazard_arrays(snapshot)
    cov = _cover_arrays(snapshot, hz_data["inside"])
    row_ha, frame, kx, ky = _cell_geometry(hz)
    inside = hz_data["inside"]
    max_zone = hz_data["max_zone"]
    zone_share = hz_data["zone_share"]
    pop = hz_data["pop_today"]
    built = hz_data["built_today"]

    cap_per_ha, cap_fallback = _density_cap(pop, inside, row_ha, w)

    # --- 1. relocation -------------------------------------------------------
    sources = [i for i in range(n) if inside[i] and pop[i] > 0 and max_zone[i] > 0]
    need = {i: pop[i] for i in sources}
    builtup = snapshot.grids.get("grid.cover")
    builtup_band = builtup.bands.get("land_cover:built-up") if builtup else None
    green = cov["green"]

    def _receiving_ok(i: int) -> bool:
        if not inside[i] or max_zone[i] > 0 or built[i] <= 0 or green[i] >= 0.5:
            return False
        if builtup_band is not None:
            v = builtup_band[i]
            if not (v != v) and v < 0.5:
                return False
        return True

    receive = [i for i in range(n) if _receiving_ok(i)]
    room = {i: max(0.0, cap_per_ha * row_ha[i // w] - pop[i]) for i in receive}
    # Cell metres of the receiving cells, for the vectorised nearest/candidates
    # hooks of serve_order and fill_nearest (receive is sorted by cell index, so
    # a stable argsort on squared distance keeps the (distance, cell) tie order).
    rcells = np.asarray(receive, dtype=np.int64)
    rx = (rcells % w).astype(np.float64)
    ry = (rcells // w).astype(np.float64)

    def nearest_fn(s: int) -> tuple[float, int]:
        sy, sx = divmod(s, w)
        d2 = ((rx - sx) * kx) ** 2 + ((ry - sy) * ky) ** 2
        j = int(np.argmin(d2))
        return float(d2[j]), int(rcells[j])

    def candidates(s: int):
        sy, sx = divmod(s, w)
        d2 = ((rx - sx) * kx) ** 2 + ((ry - sy) * ky) ** 2
        for j in np.argsort(d2, kind="stable"):
            r = int(rcells[j])
            if room[r] > 0:
                yield float(d2[j]), r

    order, _nearest = serve_order(sources, need, receive, w, kx, ky, nearest_fn=nearest_fn)
    legs, left = fill_nearest(order, need, receive, room, w, kx, ky, candidates=candidates)

    res = list(pop)
    moved = 0.0
    move_sum = 0.0
    max_move = 0.0
    received_in: dict[int, float] = defaultdict(float)
    for s, r, take, metres in legs:
        res[r] += take
        received_in[r] += take
        moved += take
        move_sum += take * metres
        max_move = max(max_move, metres)
    for s in sources:
        res[s] = 0.0
    unplaced = sum(left.values())
    mean_move = move_sum / moved if moved > 0 else 0.0

    # --- 2. freed hazard land ------------------------------------------------
    safe_green = [i for i in range(n)
                  if inside[i] and max_zone[i] == 0 and green[i] >= 0.5 and cov["biomass"][i] > 0]
    bio_per_ha = (
        sum(cov["biomass"][i] for i in safe_green) / sum(row_ha[i // w] for i in safe_green)
        if safe_green and cov.get("has_biomass") else 0.0
    )
    freed = [i for i in range(n) if inside[i] and max_zone[i] > 0 and pop[i] > 0]
    out_green = list(green)
    out_biomass = list(cov["biomass"])
    out_built = list(built)
    use = ["other"] * n
    for i in range(n):
        if not inside[i]:
            continue
        if i in freed and res[i] <= 0:
            out_built[i] = 0.0
            out_green[i] = 1.0
            if cov.get("has_biomass"):
                # Same rule as twin_api.plan.green_balance: a converted cell keeps at
                # least today's biomass density and gains the analog density of the
                # city's safe green cells when that is higher.
                out_biomass[i] = max(cov["biomass"][i], bio_per_ha)
            dominant = max(hz_data["counted"], key=lambda z: zone_share[z][i], default=None)
            use[i] = FREED_USE.get(dominant or "", "floodable_park")
        elif res[i] > 0:
            use[i] = "residential"

    # --- 3. ground solar ------------------------------------------------------
    solar_fields_mwp = 0.0
    solar_fields_gwh = 0.0
    solar_cells: list[int] = []
    has_solar = cov.get("has_solar")
    bare_band = builtup.bands.get("land_cover:bare / sparse vegetation") if builtup else None
    if has_solar and bare_band is not None and builtup_band is not None:
        cand = []
        for i in range(n):
            if not inside[i] or max_zone[i] > 0 or res[i] > SOLAR_MAX_RESIDENTS:
                continue
            if i in freed or out_green[i] >= 0.5:
                continue
            area_m2 = row_ha[i // w] * 1e4
            open_m2 = max(0.0, bare_band[i] * area_m2) + max(0.0, builtup_band[i] * area_m2 - built[i])
            if open_m2 / area_m2 < SOLAR_MIN_OPEN_SHARE:
                continue
            cand.append((cov["solar"][i], i, open_m2))
        cand.sort(key=lambda t: (-t[0], t[1]))
        for pvout, i, open_m2 in cand[:SOLAR_MAX_CELLS]:
            kwp = open_m2 * SOLAR_KWP_PER_M2
            solar_fields_mwp += kwp / 1000.0
            solar_fields_gwh += kwp * pvout * 365.25 / 1e6
            solar_cells.append(i)
            use[i] = "ground_pv"

    # --- 4. shelters ----------------------------------------------------------
    shelters: list[tuple[float, float]] = []
    bld_layer = snapshot.layers.get("osm.buildings")
    if bld_layer and bld_layer.features:
        candidates = []
        for f in bld_layer.features:
            g = f.get("geometry") or {}
            if g.get("type") not in ("Polygon", "MultiPolygon"):
                continue
            lon, lat = geom_centroid(g)
            ci = _cell_of(m, lon, lat)
            if ci is None or not inside[ci] or max_zone[ci] > 0:
                continue
            props = f.get("properties") or {}
            floors = props.get("num_floors")
            height = props.get("height_m") or props.get("height")
            if not isinstance(floors, (int, float)) or floors <= 0:
                floors = (float(height) / STOREY_M) if isinstance(height, (int, float)) and height > 0 else 1.0
            candidates.append((ci, polygon_area_m2(g) * floors, frame.xy(lon, lat), lon, lat))
        cell_xy = {
            i: frame.xy(m["west"] + (divmod(i, w)[1] + 0.5) * m["pixel_deg"],
                        m["north"] - (divmod(i, w)[0] + 0.5) * m["pixel_deg"])
            for i in range(n) if inside[i] and res[i] > 0 and max_zone[i] == 0
        }
        # Keep only the strongest building per cell so the greedy set stays small.
        per_cell: dict[int, tuple[float, float, float, float, float]] = {}
        for ci, area, xy, lon, lat in candidates:
            if area > per_cell.get(ci, (0, 0, 0, 0, -1.0))[4]:
                per_cell[ci] = (xy[0], xy[1], lon, lat, area)
        picked = _greedy_shelters(
            [(x, y, area) for x, y, _lon, _lat, area in per_cell.values()],
            cell_xy, res, SHELTER_RADIUS_M, SHELTER_MAX_SITES)
        by_xy = {(x, y): (lon, lat) for x, y, lon, lat, _a in per_cell.values()}
        shelters = [by_xy[p] for p in picked]

    # --- 5. intervention features ---------------------------------------------
    features: list[dict[str, Any]] = []
    fid = 0

    def _next_id(prefix: str) -> str:
        nonlocal fid
        fid += 1
        return f"{prefix}-{fid:03d}"

    receiving = sorted(received_in)
    for comp in _components(receiving, w, h):
        features.append({
            "type": "Feature",
            "id": _next_id("district"),
            "geometry": _cells_geometry(m, comp),
            "properties": {
                "kind": "relocation_district",
                "cells": len(comp),
                "residents_moved_in": round(sum(received_in[c] for c in comp), 1),
                "cap_per_ha": round(cap_per_ha, 1),
            },
        })
    by_use: dict[str, list[int]] = defaultdict(list)
    for i in freed:
        if res[i] <= 0:
            by_use[use[i]].append(i)
    for use_key in sorted(by_use):
        for comp in _components(by_use[use_key], w, h):
            features.append({
                "type": "Feature",
                "id": _next_id("park"),
                "geometry": _cells_geometry(m, comp),
                "properties": {
                    "kind": use_key,
                    "cells": len(comp),
                    "area_ha": round(sum(row_ha[c // w] for c in comp), 1),
                    "biomass_t": round(sum(out_biomass[c] for c in comp), 1),
                },
            })
    for comp in _components(solar_cells, w, h):
        features.append({
            "type": "Feature",
            "id": _next_id("solar"),
            "geometry": _cells_geometry(m, comp),
            "properties": {"kind": "ground_pv", "cells": len(comp)},
        })
    for lon, lat in shelters:
        features.append({
            "type": "Feature",
            "id": _next_id("shelter"),
            "geometry": {"type": "Point", "coordinates": [lon, lat]},
            "properties": {"kind": "shelter", "walk_radius_m": SHELTER_RADIUS_M},
        })

    parks_10ha = [comp for comp in _components([i for i in range(n) if inside[i] and out_green[i] >= 0.5], w, h)
                  if sum(row_ha[c // w] for c in comp) >= 10.0]

    state = ProposalStateBlob(
        res=res,
        built=out_built,
        green=out_green,
        biomass=out_biomass,
        use=use,
        cap_per_ha=cap_per_ha,
        mean_move_m=mean_move,
        max_move_m=max_move,
        moved_residents=moved,
        unplaced_residents=unplaced,
        new_floor_m2=0.0,
        solar_fields_mwp=solar_fields_mwp,
        solar_fields_gwh=solar_fields_gwh,
        shelters=shelters,
        parks_10ha=parks_10ha,
        receipt_ids=list(snapshot.receipt_ids),
    )
    stats = {
        "residents_exposed_today": round(sum(pop[i] for i in sources)),
        "residents_moved": round(moved),
        "unplaced_residents": round(unplaced),
        "mean_move_m": round(mean_move, 1),
        "max_move_m": round(max_move, 1),
        "receiving_cells": len(receiving),
        "freed_cells": len(freed),
        "freed_area_ha": round(sum(row_ha[i // w] for i in freed if res[i] <= 0), 1),
        "solar_cells": len(solar_cells),
        "solar_fields_mwp": round(solar_fields_mwp, 2),
        "solar_fields_gwh": round(solar_fields_gwh, 2),
        "solar_formula": "kwp = open_m2 x 0.0865; gwh = kwp x solar_pvout x 365.25 / 1e6",
        "shelters": len(shelters),
        "cap_per_ha": round(cap_per_ha, 1),
        "cap_fallback": cap_fallback,
        "interventions": len(features),
    }
    return state, features, stats
