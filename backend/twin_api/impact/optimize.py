"""Find the best places for an object (docs/impact-model.md, section 5).

1. Anchors: every cell where the object may stand (inside the city, not at the edge,
   not water; housing, shelters and solar fields not in a counted zone), minus the
   player's exclusion and the cells of the object being moved.
2. Suitability: the score of placing the object with a compact footprint around each
   anchor (the anchor and the nearest allowed cells up to the object's size), by delta
   evaluation (``kpis.model_values``). When the city has more anchors than the time
   budget allows, the anchors of a regular lattice are scored and each other anchor
   takes the value of its lattice cell; ``method.anchors_evaluated`` says how many.
3. Footprint: from the best anchors (at least the minimum separation apart), grow the
   footprint cell by cell, always adding the neighbour with the best score.
4. Swap search: move single footprint cells to a neighbouring cell while the score improves.
5. Each candidate is evaluated in full with its locks; a candidate that breaks a lock is
   never proposed. The top k at least ``min_separation_m`` apart are returned.

The surface uses the encoding of the city-grids part: uint8 per 100 m cell, rows north to
south, 0 means not allowed, 1 to 255 maps the lowest to the highest score evaluated.
"""
from __future__ import annotations

import base64
import json
import math
import time

from ..paths import REPO_ROOT
from ..plan.build import rectangles
from . import kpis as K
from .actions import ActionError, build_scenario
from .engine import cell_ha, ha_per_unit
from .locks import check
from .score import total_fast
from .state import C_GRID, C_LAND, CityState

SURFACE_BUDGET_S = 3.0  # planned time of the surface scan
SURFACE_HARD_S = 4.5    # the scan stops here whatever the plan (time since the call started)
GROW_CANDIDATES = 6
SWAP_CANDIDATES = 4
SWAP_PASSES = 2
GROW_MAX = 16  # larger footprints keep their compact shape (greedy growth would cost n * 6 evaluations)
TIME_LIMIT_S = 7.0  # budget of the whole call; the response stays under 10 s on a loaded machine
CLIP_PCT = 0.05  # the surface maps scores below this percentile to 1
ALLOWED_IN_ZONE = {"park": True, "wetland": True, "housing": False, "shelter": False, "solar_field": False}


def footprint_cells(state: CityState, otype: str, size: float) -> int:
    if otype == "shelter":
        return 1
    return max(1, math.ceil(size * ha_per_unit(state, otype) / cell_ha(state) - 1e-9))


SOLAR_REACH = 40  # cells: free ground solar land lies in small parcels, a field may join parcels this far apart


def sorted_offsets(state: CityState, n: int, reach: int | None = None) -> list:
    k = reach or int(math.isqrt(4 * n)) + 4
    offs = [((dx * state.kx) ** 2 + (dy * state.ky) ** 2, dy, dx)
            for dy in range(-k, k + 1) for dx in range(-k, k + 1)]
    offs.sort()
    return [(dx, dy) for _, dy, dx in offs]


def multipolygon(state: CityState, cells: list[int]) -> dict:
    s = state
    polys = []
    for x0, y0, x1, y1 in rectangles(set(cells), s.w):
        lon0, lon1 = s.west + x0 * s.px, s.west + (x1 + 1) * s.px
        lat1, lat0 = s.north - y0 * s.px, s.north - (y1 + 1) * s.px
        ring = [[lon0, lat0], [lon1, lat0], [lon1, lat1], [lon0, lat1], [lon0, lat0]]
        polys.append([[[round(a, 6), round(b, 6)] for a, b in ring]])
    return {"type": "MultiPolygon", "coordinates": polys}


def frame_extent(state: CityState) -> list[float]:
    """Extent of the 100 m grid in the local frame of the city parts (data/city/<project>/meta.json)."""
    from ..city.build import Frame, grid_extent
    meta = json.loads((REPO_ROOT / "data/city" / state.project_id / "meta.json").read_text(encoding="utf-8"))
    o = meta["frame"]["origin"]
    return grid_extent(Frame(o["lon"], o["lat"]),
                       {"west": state.west, "north": state.north, "pixel_deg": state.px,
                        "width": state.w, "height": state.h})


class Search:
    def __init__(self, state: CityState, req: dict):
        s = state
        self.s = s
        self.otype = req["object_type"]
        self.size = float(req["size"])
        self.weights = {g: 1.0 for g in K.WEIGHTED}
        for g, v in (req.get("weights") or {}).items():
            if g in self.weights and v is not None:
                self.weights[g] = float(v)
        self.move_id = req.get("move_object_id")
        self.origin = None
        if self.move_id:
            if self.move_id not in s.objects:
                raise ActionError(f"unknown object {self.move_id}")
            if s.objects[self.move_id]["type"] != self.otype:
                raise ActionError(f"{self.move_id} is a {s.objects[self.move_id]['type']}, not a {self.otype}")
            self.origin = list(s.object_cells(self.move_id))
        # a moved object keeps its number of cells; a new one gets cells for its size
        self.n = len(self.origin) if self.origin else footprint_cells(s, self.otype, self.size)
        excluded = set(s.rasterize(req["exclude"])) if req.get("exclude") else set()
        excluded |= set(self.origin or [])
        zone_ok = ALLOWED_IN_ZONE[self.otype]
        solar = self.otype == "solar_field"
        # solar fields: the ground solar rule decides (its own test that the cell lies inside the city)
        self.allowed = bytearray(
            1 if (s.inside[i] and (solar or not s.edge[i]) and s.plan["use"][i] != "water" and i not in excluded
                  and (zone_ok or not s.any_zone[i])
                  # solar fields: the ground solar rule of systems/energy.py without its resident step, no field yet
                  and (not solar or (s.solar_ok[i] and s.plan["use"][i] != "solar")))
            else 0
            for i in range(s.n))
        self.offsets = sorted_offsets(s, self.n, SOLAR_REACH if solar else None)
        self.evaluations = 0

    def action(self, cells):
        if self.move_id:
            return {"id": "opt", "kind": "move", "object_type": self.otype, "object_id": self.move_id,
                    "from_cells": self.origin, "to_cells": cells,
                    "size": None if self.otype == "housing" else self.size}
        return {"id": "opt", "kind": "place", "object_type": self.otype, "to_cells": cells, "size": self.size}

    def fits(self, scn) -> bool:
        """A new housing block must place all its residents under the density cap."""
        return self.move_id or self.otype != "housing" or scn.added >= self.size - 1e-6

    def score(self, cells) -> float:
        self.evaluations += 1
        scn = build_scenario(self.s, [self.action(cells)])
        if not self.fits(scn):
            return -math.inf
        rows = K.report(self.s, scn)
        return total_fast(self.s, rows, self.weights)

    def full(self, cells):
        scn = build_scenario(self.s, [self.action(cells)])
        rows = K.report(self.s, scn)
        return total_fast(self.s, rows, self.weights) if self.fits(scn) else -math.inf, scn, rows

    def compact(self, anchor):
        s = self.s
        y, x = divmod(anchor, s.w)
        out = []
        for dx, dy in self.offsets:
            xx, yy = x + dx, y + dy
            if 0 <= xx < s.w and 0 <= yy < s.h:
                j = yy * s.w + xx
                if self.allowed[j]:
                    out.append(j)
                    if len(out) == self.n:
                        return out
        return None

    def frontier(self, cells):
        s = self.s
        have = set(cells)
        out = set()
        for i in cells:
            y, x = divmod(i, s.w)
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    yy, xx = y + dy, x + dx
                    if 0 <= yy < s.h and 0 <= xx < s.w:
                        j = yy * s.w + xx
                        if self.allowed[j] and j not in have:
                            out.add(j)
        return out


def optimize(state: CityState, req: dict) -> dict:
    t0 = time.perf_counter()
    K.prepare(state)
    s = state
    se = Search(state, req)
    anchors = [i for i in s.cells if se.allowed[i]]
    notes = []
    if not anchors:
        return _empty(s, se, t0, "No cell of the city may take this object" + (
            ": the ground solar rule of systems/energy.py allows no free cell (bare land or paved yards, outside "
            "every counted zone, no other field)."
            if se.otype == "solar_field" else "."))

    # ---- 2. suitability surface (lattice stride from a timed sample)
    probe = anchors[:: max(1, len(anchors) // 40)][:40]
    warm = se.compact(probe[len(probe) // 2])
    if warm:
        se.score(warm)  # the first evaluation builds the relocation index
    t1 = time.perf_counter()
    for a in probe:
        fp = se.compact(a)
        if fp:
            se.score(fp)
    per_eval = (time.perf_counter() - t1) / max(1, len(probe))
    stride = max(1, math.ceil(math.sqrt(per_eval * len(anchors) / SURFACE_BUDGET_S)))
    value = {}
    # the lattice of twice the stride first, so a scan cut short by the budget still covers the city
    lattice = [a for a in anchors if not (divmod(a, s.w)[0] % stride or divmod(a, s.w)[1] % stride)]
    lattice.sort(key=lambda a: (divmod(a, s.w)[0] // stride % 2 + divmod(a, s.w)[1] // stride % 2 > 0, a))
    surface_cut = False
    for k_a, a in enumerate(lattice):
        if k_a % 25 == 0 and time.perf_counter() - t0 > SURFACE_HARD_S:
            surface_cut = True
            break
        fp = se.compact(a)
        if fp is None:
            continue
        v = se.score(fp)
        if v > -math.inf:
            value[a] = v
    if not value:
        return _empty(s, se, t0, f"No allowed place has room for the object's {se.n} cells.")
    surface = {}
    s2 = 2 * stride
    for a in anchors:
        y, x = divmod(a, s.w)
        rep = (y - y % stride) * s.w + (x - x % stride)
        rep2 = (y - y % s2) * s.w + (x - x % s2)
        if rep in value:
            surface[a] = value[rep]
        elif surface_cut and rep2 in value:
            surface[a] = value[rep2]
    ordered = sorted(value.values())
    lo, hi = ordered[int(CLIP_PCT * (len(ordered) - 1))], ordered[-1]
    data = bytearray(s.n)
    for a, v in surface.items():
        data[a] = 255 if hi - lo < 1e-9 else 1 + round(254 * (max(v, lo) - lo) / (hi - lo))

    # ---- 3. seeds and greedy growth
    sep = float(req.get("min_separation_m") or 0)
    top_k = int(req.get("top_k") or 5)
    seeds = []
    for a in sorted(value, key=lambda a: -value[a]):
        if all(s.dist_m(a, b) >= sep for b in seeds):
            seeds.append(a)
        if len(seeds) >= top_k + 3:
            break
    grown = []
    greedy = se.n <= GROW_MAX
    n_grown = 0
    budget_hit = False
    per_seed = per_eval * (se.n * GROW_CANDIDATES + SWAP_PASSES * se.n * SWAP_CANDIDATES + 2)
    for k_seed, seed in enumerate(seeds):
        compact = se.compact(seed)
        # grow only while the time left covers the growth of this seed and the full checks of all
        reserve = 2 * per_eval * len(seeds) + 0.3
        left = TIME_LIMIT_S - (time.perf_counter() - t0) - reserve
        if not greedy or left < per_seed:
            if compact:
                grown.append(compact)
            continue
        n_grown += 1
        fp = [seed]
        while len(fp) < se.n and time.perf_counter() - t0 < TIME_LIMIT_S - reserve:
            front = sorted(se.frontier(fp), key=lambda j: -surface.get(j, lo))[:GROW_CANDIDATES]
            if not front:
                break
            best = max(front, key=lambda j: se.score(fp + [j]))
            fp.append(best)
        cur = se.score(fp) if len(fp) == se.n else -math.inf
        if compact and value.get(seed, -math.inf) > cur:
            fp, cur = compact, value[seed]  # the compact footprint beats the grown one
        if cur == -math.inf:
            continue
        # ---- 4. swap search
        for _ in range(SWAP_PASSES):
            improved = False
            for k in range(len(fp)):
                if time.perf_counter() - t0 > TIME_LIMIT_S - reserve:
                    budget_hit = True
                    break
                rest = fp[:k] + fp[k + 1:]
                front = sorted(se.frontier(rest) - set(fp), key=lambda j: -surface.get(j, lo))[:SWAP_CANDIDATES]
                for j in front:
                    trial = rest[:k] + [j] + rest[k:]
                    v = se.score(trial)
                    if v > cur + 1e-12:
                        fp, cur, improved = trial, v, True
                        break
            if not improved:
                break
        grown.append(fp)
    out_of_time = greedy and n_grown < len(seeds)

    # ---- 5. full evaluation, locks, separation, top k
    scored = []
    for fp in grown:
        total, scn, rows = se.full(fp)
        by_key = {r["key"]: r for r in rows}
        locks = check(s, by_key)
        scored.append((total, fp, rows, locks))
    scored.sort(key=lambda t: -t[0])
    candidates, chosen, taken = [], [], set()
    broken = 0
    for total, fp, rows, locks in scored:
        if total == -math.inf:
            continue
        if not all(lk["ok"] for lk in locks):
            broken += 1
            continue
        c = _centre(s, fp)
        if any(math.dist(c, d) < sep for d in chosen) or taken & set(fp):
            continue
        chosen.append(c)
        taken.update(fp)
        candidates.append({
            "rank": len(candidates) + 1, "score": round(total, 4), "locks_ok": True,
            "geometry": multipolygon(s, fp), "verified": False, "receipt": None,
            "kpi_deltas": _deltas(s, rows),
        })
        if len(candidates) >= top_k:
            break
    if broken:
        failed = sorted({lk["key"] for _, _, _, locks in scored for lk in locks if not lk["ok"]})
        notes.append(f"{broken} grown footprints break a lock ({', '.join(failed)}) and are not proposed.")
    if se.otype == "housing" and not se.move_id:
        notes.append("A new housing block adds residents, so the everyone-stays lock breaks for every place; "
                     "pass move_object_id to move a district instead.")
    if stride > 1:
        notes.append(f"The surface scores one cell in {stride} in each direction; the other cells take the value "
                     "of their lattice cell.")
    if not greedy:
        notes.append(f"The footprint has {se.n} cells, more than {GROW_MAX}: candidates keep the compact shape "
                     "around the best anchors, without greedy growth and swap search.")
    if se.otype == "solar_field" and candidates:
        cells = [s.rasterize(c["geometry"]) for c in candidates]
        parts = [len(K.components(cs, s.w, s.h)) for cs in cells]
        spans = [max(s.dist_m(a, b) for a in cs for b in cs) for cs in cells]
        if max(parts) > 1:
            notes.append(f"Free ground solar land lies in parcels of 1 to 3 cells, mostly at the city edge, so a field "
                         f"of {se.n} cells joins up to {max(parts)} parcels up to {max(spans) / 1000:.1f} km apart.")
    if surface_cut:
        notes.append(f"The surface scan stopped at {SURFACE_HARD_S:.0f} s after {len(value)} anchors; cells "
                     "without a scored lattice cell take the value of the coarser lattice.")
    if budget_hit:
        notes.append(f"The swap search stopped at the {TIME_LIMIT_S:.0f} s budget of the call.")
    if out_of_time:
        notes.append(f"Greedy growth and swap search ran for {n_grown} of {len(seeds)} seeds within the "
                     f"{TIME_LIMIT_S:.0f} s budget; the other seeds keep their compact footprint.")
    if hi - lo < 1e-9:
        notes.append("Every allowed place gives the same score: no place changes a weighted parameter.")
    receipts = sorted({c for r in scored[0][2] if r["available"] for c in r["spec"]["receipt_ids"]}) if scored else [C_GRID, C_LAND]
    return {
        "project_id": s.project_id,
        "object_type": se.otype,
        "size": se.size,
        "weights": se.weights,
        "suitability": {
            "key": "impact_suitability", "width": s.w, "height": s.h, "extent": frame_extent(s),
            "unit": "score", "encoding": {"scale": round(1 / 255, 6), "score_min": round(lo, 4), "score_max": round(hi, 4)},
            "receipt_ids": receipts,
            "note": (f"Score of placing the object ({se.n} cells) with a compact footprint around each cell; 0 means "
                     f"not allowed, 1 to 255 maps score_min ({lo:.4f}, the {round(CLIP_PCT * 100)}th percentile, lower "
                     f"scores map to 1) to score_max ({hi:.4f}). Same frame and encoding as city-grids."),
            "data": base64.b64encode(bytes(data)).decode("ascii"),
        },
        "candidates": candidates,
        "method": {"name": "suitability scan, greedy footprint growth, swap search",
                   "anchors_evaluated": len(value), "elapsed_ms": round((time.perf_counter() - t0) * 1000)},
        "receipt_ids": receipts,
        "notes": notes,
    }


def _empty(s: CityState, se: Search, t0: float, note: str) -> dict:
    return {
        "project_id": s.project_id, "object_type": se.otype, "size": se.size, "weights": se.weights,
        "suitability": {
            "key": "impact_suitability", "width": s.w, "height": s.h, "extent": frame_extent(s),
            "unit": "score", "encoding": {"scale": round(1 / 255, 6), "score_min": 0.0, "score_max": 0.0},
            "receipt_ids": [C_GRID, C_LAND], "note": "0 everywhere: " + note,
            "data": base64.b64encode(bytes(s.n)).decode("ascii"),
        },
        "candidates": [],
        "method": {"name": "suitability scan, greedy footprint growth, swap search", "anchors_evaluated": 0,
                   "elapsed_ms": round((time.perf_counter() - t0) * 1000)},
        "receipt_ids": [C_GRID, C_LAND],
        "notes": [note],
    }


def _centre(s: CityState, cells):
    xs = [divmod(i, s.w)[1] * s.kx for i in cells]
    ys = [divmod(i, s.w)[0] * s.ky for i in cells]
    return (sum(xs) / len(xs), sum(ys) / len(ys))


def _deltas(s: CityState, rows, limit: int = 10) -> list[dict]:
    from .score import scale
    out = []
    for r in rows:
        if not r["available"] or r["scenario"] is None or r["plan"] is None:
            continue
        d = r["scenario"] - r["plan"]
        dec = r["spec"]["decimals"]
        if abs(d) < 0.5 * 10 ** (-dec):
            continue
        sc = scale(s, r) or 1.0
        out.append((abs(d) / sc, {"key": r["key"], "delta": K.rounded(d, dec)}))
    out.sort(key=lambda t: -t[0])
    return [o for _, o in out[:limit]]
