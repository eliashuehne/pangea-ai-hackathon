"""Find the best places for an object (docs/impact-model.md, section 5).

1. Anchors: every cell where the object may stand (inside the city, not at the edge,
   not water; housing, shelters and solar fields not in a counted zone), minus the
   player's exclusion and the cells of the object being moved.
2. Suitability: the score of placing the object with a compact footprint around each
   anchor (the anchor and the nearest allowed cells up to the object's size), by delta
   evaluation (``kpis.model_values``). When the city has more anchors than the budget
   allows, the anchors of a regular lattice are scored and each other anchor takes the
   value of its lattice cell; ``method.anchors_evaluated`` says how many.
3. Footprint: from the best anchors (at least the minimum separation apart), grow the
   footprint cell by cell, always adding the neighbour with the best score.
4. Swap search: move single footprint cells to a neighbouring cell while the score improves.
   First for each seed over the best ``SWAP_CANDIDATES`` neighbours; then a second search over
   the whole frontier (``Search.polish``), on the footprints in order of their score, until no
   swap improves or the budget ``POLISH_WORK`` is used. A footprint the second search improves
   is added to the candidates next to the one it started from, so no place found is lost.
5. Each candidate is evaluated in full with its locks; a candidate that breaks a lock is
   never proposed. The top k at least ``min_separation_m`` apart are returned.

Reproducible: no step of the search reads the clock (only ``method.elapsed_ms`` does) or
draws a random number. The budgets count cell
evaluations (one evaluation of a footprint that changes w cells counts w, see
``Search.work``): the lattice stride is the smallest whose lattice has at most
``SURFACE_WORK / w`` anchors, and greedy growth runs for as many seeds as
``GROW_WORK`` covers at their largest cost, and the second swap search stops after
``POLISH_WORK`` cell evaluations. Ties go to the lower cell index. The same
request on the same data gives the same surface and candidates on any machine, however
fast; only ``method.elapsed_ms`` differs.

The surface uses the encoding of the city-grids part: uint8 per 100 m cell, rows north to
south, 0 means not allowed, 1 to 255 maps the lowest to the highest score evaluated. With a
lattice, an allowed cell whose own lattice cell has no score takes the nearest scored lattice
cell at most ``FILL_STEPS`` steps away; it stays 0 only when none is that near.

Limits that hold before any search: a new object needs a size above 0 and covers at most
``MAX_NEW_CELLS`` cells (a larger one gets no candidates and a note), and an ``exclude`` that is
no polygon is an ``ActionError`` (HTTP 422).
"""
from __future__ import annotations

import base64
import json
import math
import time

from ..plan.build import rectangles
from . import kpis as K
from .actions import ActionError, build_scenario, rasterize
from .engine import OBJECT_TYPES, cell_ha, ha_per_unit
from .locks import check
from .score import group_weights, total_fast
from .state import C_GRID, C_LAND, CityState

# Budgets in cell evaluations instead of seconds, so the result does not depend on the machine.
SURFACE_WORK = 15000  # surface scan: lattice anchors x cells one evaluation changes
MIN_SURFACE = 40      # lattice anchors at least, so a very large object still gets a coarse surface
GROW_WORK = 12000     # greedy growth and swap search over all seeds, at their largest cost
GROW_CANDIDATES = 6
SWAP_CANDIDATES = 4
SWAP_PASSES = 2
GROW_MAX = 16  # larger footprints keep their compact shape (greedy growth would cost n * 6 evaluations)
# Second swap search, over the whole frontier. Measured on 2026-12-06 without it, against a search
# without budget: best score of a new park of 5 ha 1.3072 against 1.7921, of 10 ha 1.9174 against 3.3047.
POLISH_WORK = 30000  # its budget in cell evaluations, each counted with Search.polish_work
POLISH_PASSES = 8    # passes over the footprint at most; it stops earlier when no swap improves
POLISH_REGION = 15   # a move counts one cell per 15 cells of the green spaces at its origin in this search
CLIP_PCT = 0.05  # the surface maps scores below this percentile to 1
# A new object may cover this many cells at most: with more, the budget of the surface scan no longer
# covers its MIN_SURFACE anchors. Measured on 2026-12-06 for new parks: 400 ha (522 cells) took 6 s,
# 800 ha 44 s, 3,000 ha more than 6 minutes, with the state lock held and the impact API waiting.
MAX_NEW_CELLS = SURFACE_WORK // MIN_SURFACE
MOVE_REGION = 40  # a housing move counts at least one cell per 40 cells of the green spaces at its origin (Search.work)
FILL_STEPS = 2    # the drawn surface: a cell without a scored lattice cell of its own takes the nearest one this many lattice steps away
NEAR = [(dx, dy) for dy in (-1, 0, 1) for dx in (-1, 0, 1)]  # a cell and its eight neighbours
ALLOWED_IN_ZONE = {"park": True, "wetland": True, "housing": False, "shelter": False, "solar_field": False}


def footprint_cells(state: CityState, otype: str, size: float) -> int:
    if otype == "shelter":
        return 1
    return max(1, math.ceil(size * ha_per_unit(state, otype) / cell_ha(state) - 1e-9))


SOLAR_REACH = 40  # cells: free ground solar land lies in small parcels, a field may join parcels this far apart


def sorted_offsets(state: CityState, n: int, reach: int | None = None) -> list:
    k = min(reach or int(math.isqrt(4 * n)) + 4, max(state.w, state.h))  # never beyond the grid
    offs = [((dx * state.kx) ** 2 + (dy * state.ky) ** 2, dy, dx)
            for dy in range(-k, k + 1) for dx in range(-k, k + 1)]
    offs.sort()
    return [(dx, dy) for _, dy, dx in offs]


def lattice_stride(state: CityState, anchors: list[int], budget: int) -> int:
    """The smallest stride whose lattice (cells with x and y divisible by it) holds at most
    ``budget`` of the anchors."""
    w = state.w
    stride = max(1, math.isqrt(len(anchors) // max(1, budget)))
    while sum(1 for a in anchors if not (a // w % stride or a % w % stride)) > budget:
        stride += 1
    return stride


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
    meta = json.loads((state.root / "data/city" / state.project_id / "meta.json").read_text(encoding="utf-8"))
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
        self.weights = group_weights(req.get("weights"))
        self.move_id = req.get("move_object_id")
        if not self.move_id and not (math.isfinite(self.size) and self.size > 0):
            raise ActionError("a new object needs a size above 0")
        self.origin = None
        if self.move_id:
            if self.move_id not in s.objects:
                raise ActionError(f"unknown object {self.move_id}")
            if s.objects[self.move_id]["type"] != self.otype:
                raise ActionError(f"{self.move_id} is a {s.objects[self.move_id]['type']}, not a {self.otype}")
            self.origin = list(s.object_cells(self.move_id))
        # a moved object keeps its number of cells; a new one gets cells for its size
        self.n = len(self.origin) if self.origin else footprint_cells(s, self.otype, self.size)
        excluded = set(rasterize(s, req["exclude"], "exclude")) if req.get("exclude") else set()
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
        # a new object above the budget is declined before any search (optimize)
        self.too_large = not self.move_id and self.n > MAX_NEW_CELLS
        self.offsets = [] if self.too_large else sorted_offsets(s, self.n, SOLAR_REACH if solar else None)
        self.evaluations = 0

    def action(self, cells):
        if self.move_id:
            # the action the planner sends when the player applies the candidate: the object keeps
            # its own size (a district its residents, a solar field its MWp), whatever the request says
            return {"id": "opt", "kind": "move", "object_type": self.otype, "object_id": self.move_id,
                    "from_cells": self.origin, "to_cells": cells, "size": None}
        return {"id": "opt", "kind": "place", "object_type": self.otype, "to_cells": cells, "size": self.size}

    def work(self) -> int:
        """Cells one evaluation changes directly: the footprint, and for a move also the origin.
        Moving a park or wetland away also recomputes the plan's green spaces that touch the
        origin (``kpis.GreenAccess.delta_cov``); they count one cell per 100 of their cells.
        Measured on 2026-12-05 for moves of the eight wetlands, four flood parks and a district,
        the time per counted cell then lies between 0.02 and 0.13 ms; without that term wetland
        moves took up to 0.9 ms per counted cell. The budgets count evaluations times this number.

        A housing move recomputes the same green spaces when its origin holds public green: the
        origin is cleared for the swap, so its green cells leave their green space on every
        evaluation. For a district of a few cells that is nearly all of the cost, so its work is
        at least one cell per ``MOVE_REGION`` cells of those green spaces. Measured on 2026-12-06
        without this floor: 8 of the 128 districts took more than 10 s, the slowest D-08-14 and
        D-11-22 (1 cell each, at the green space of 2,892 cells) 45 s and 39 s; with it every
        district takes under 4 s, and a larger district, whose own cells already count more, keeps
        its lattice."""
        w = self.n + len(self.origin or [])
        if self.origin and self.otype in ("park", "wetland", "housing"):
            region = self.origin_green()
            w = max(w, region // MOVE_REGION) if self.otype == "housing" else w + region // 100
        return w

    def origin_green(self) -> int:
        """Cells of the plan's green spaces that touch the origin of a move."""
        s = self.s
        K.prepare(s)
        gp = s._green_plan
        comps = {gp.comp[j] for i in self.origin for j in s.neighbours(i, NEAR) if gp.comp[j] >= 0}
        return sum(len(gp.comps[c]) for c in comps)

    def polish_work(self) -> int:
        """Cells one evaluation counts in the second swap search. The best footprints of a moved
        park, wetland or district lie at green spaces, where an evaluation recomputes the green
        spaces of origin and target; measured on 2026-12-06 it then takes about 16 ms for a moved
        wetland, against 0.5 ms for a new park of 7 cells and 1 ms for one of 14. With one cell per
        ``POLISH_REGION`` cells of the green spaces at the origin, the budget ``POLISH_WORK`` buys
        about the same run time for a move as for a new object."""
        w = self.work()
        if self.origin and self.otype in ("park", "wetland", "housing"):
            w = max(w, self.n + len(self.origin) + self.origin_green() // POLISH_REGION)
        return w

    def polish(self, fp, cur: float, limit: int):
        """Swap search over the whole frontier: each cell in turn goes to the neighbouring cell
        that raises the score most, until a pass changes nothing, ``POLISH_PASSES`` passes are
        done or ``self.evaluations`` reaches ``limit``. A footprint of one cell moves to its own
        neighbours. Returns the footprint and its score."""
        fp = list(fp)
        for _ in range(POLISH_PASSES):
            improved = False
            for k in range(len(fp)):
                rest = fp[:k] + fp[k + 1:]
                best = None
                for j in sorted(self.frontier(rest or fp) - set(fp)):  # ties: lower cell index first
                    if self.evaluations >= limit:
                        break
                    v = self.score(rest[:k] + [j] + rest[k:])
                    if v > cur + 1e-12 and (best is None or v > best[0]):
                        best = (v, j)
                if best:
                    cur, fp, improved = best[0], rest[:k] + [best[1]] + rest[k:], True
                if self.evaluations >= limit:
                    return fp, cur
            if not improved:
                break
        return fp, cur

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
    if se.too_large:
        info = next(o for o in OBJECT_TYPES if o["key"] == se.otype)
        most = MAX_NEW_CELLS * cell_ha(s) / ha_per_unit(s, se.otype)
        return _empty(s, se, t0, f"The object covers {se.n:,} cells of 100 m. The search places new objects of up to "
                                 f"{MAX_NEW_CELLS} cells ({most:,.0f} {info['size_unit']}); a larger one is placed by hand.")
    if anchors and se.n > len(anchors):
        return _empty(s, se, t0, f"The object covers {se.n:,} cells; only {len(anchors):,} cells of the city may "
                                 "take it.")
    if not anchors:
        return _empty(s, se, t0, "No cell of the city may take this object" + (
            ": the ground solar rule of systems/energy.py allows no free cell (bare land or paved yards, outside "
            "every counted zone, no other field)."
            if se.otype == "solar_field" else "."))

    # ---- 2. suitability surface (lattice stride from the budget in cell evaluations, not from the clock)
    work = se.work()
    stride = lattice_stride(s, anchors, max(MIN_SURFACE, SURFACE_WORK // work))
    value = {}
    for a in anchors:
        if a // s.w % stride or a % s.w % stride:
            continue
        fp = se.compact(a)
        if fp is None:
            continue
        v = se.score(fp)
        if v > -math.inf:
            value[a] = v
    if not value:
        return _empty(s, se, t0, f"No allowed place has room for the object's {se.n} cells.")
    surface = {}
    for a in anchors:
        y, x = divmod(a, s.w)
        rep = (y - y % stride) * s.w + (x - x % stride)
        if rep in value:
            surface[a] = value[rep]
    ordered = sorted(value.values())
    lo, hi = ordered[int(CLIP_PCT * (len(ordered) - 1))], ordered[-1]
    # The drawn surface: with a lattice, a cell whose own lattice cell has no score (the object may
    # not stand on it, or has no room around it) takes the nearest scored lattice cell at most
    # FILL_STEPS steps away, so an allowed cell is not drawn as not allowed. The search below keeps
    # ``surface``.
    drawn = dict(surface)
    if stride > 1:
        for a in anchors:
            if a in surface:
                continue
            y, x = divmod(a, s.w)
            y0, x0 = y - y % stride, x - x % stride
            near = None
            for dy in range(-FILL_STEPS, FILL_STEPS + 1):
                for dx in range(-FILL_STEPS, FILL_STEPS + 1):
                    yy, xx = y0 + dy * stride, x0 + dx * stride
                    if 0 <= yy < s.h and 0 <= xx < s.w and yy * s.w + xx in value:
                        d = ((xx - x) * s.kx) ** 2 + ((yy - y) * s.ky) ** 2
                        if near is None or (d, yy * s.w + xx) < near:
                            near = (d, yy * s.w + xx)
            if near:
                drawn[a] = value[near[1]]
    data = bytearray(s.n)
    for a, v in drawn.items():
        data[a] = 255 if hi - lo < 1e-9 else 1 + round(254 * (max(v, lo) - lo) / (hi - lo))

    # ---- 3. seeds and greedy growth
    sep = float(req.get("min_separation_m") or 0)
    top_k = int(req.get("top_k") or 5)
    seeds = []
    for a in sorted(value, key=lambda a: (-value[a], a)):  # ties: lower cell index first
        if all(s.dist_m(a, b) >= sep for b in seeds):
            seeds.append(a)
        if len(seeds) >= top_k + 3:
            break
    first = []  # (score, footprint) per seed after growth and the first swap search
    greedy = se.n <= GROW_MAX
    # evaluations of one seed's growth and swap search at most, times the cells each one changes
    per_seed = (se.n * GROW_CANDIDATES + SWAP_PASSES * se.n * SWAP_CANDIDATES + 2) * work
    n_grown = min(len(seeds), max(1, GROW_WORK // per_seed)) if greedy else 0
    for k_seed, seed in enumerate(seeds):
        compact = se.compact(seed)
        if k_seed >= n_grown:
            if compact:
                first.append((value[seed], compact))
            continue
        fp = [seed]
        while len(fp) < se.n:
            front = sorted(se.frontier(fp), key=lambda j: (-surface.get(j, lo), j))[:GROW_CANDIDATES]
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
                rest = fp[:k] + fp[k + 1:]
                front = sorted(se.frontier(rest) - set(fp),
                               key=lambda j: (-surface.get(j, lo), j))[:SWAP_CANDIDATES]
                for j in front:
                    trial = rest[:k] + [j] + rest[k:]
                    v = se.score(trial)
                    if v > cur + 1e-12:
                        fp, cur, improved = trial, v, True
                        break
            if not improved:
                break
        first.append((cur, fp))

    # ---- 4b. second swap search over the whole frontier, best footprints first
    grown = [fp for _, fp in first]
    tried = better = 0
    if greedy:
        limit = se.evaluations + POLISH_WORK // se.polish_work()
        for cur, fp in sorted(first, key=lambda t: -t[0]):  # stable: equal scores keep the seed order
            if se.evaluations >= limit:
                break
            tried += 1
            fp2, cur2 = se.polish(fp, cur, limit)
            if cur2 > cur + 1e-12:
                grown.append(fp2)  # next to the footprint it started from, which stays a candidate
                better += 1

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
    if greedy and n_grown < len(seeds):
        notes.append(f"Greedy growth and swap search ran for {n_grown} of {len(seeds)} seeds within the budget of "
                     f"{GROW_WORK:,} cell evaluations; the other seeds keep their compact footprint.")
    if greedy and tried < len(first):
        notes.append(f"The second swap search, over the whole frontier, ran for {tried} of {len(first)} footprints "
                     f"within its budget of {POLISH_WORK:,} cell evaluations and improved {better}.")
    if hi - lo < 1e-9:
        notes.append("Every allowed place gives the same score: no place changes a weighted parameter.")
    elif candidates and all(c["score"] == 0 and not c["kpi_deltas"] for c in candidates):
        notes.append("No place found changes a parameter by an amount that shows after rounding: the candidates "
                     "score 0.0000 and leave every parameter at its plan value.")
    if candidates and candidates[0]["score"] < 0:
        notes.append(f"The best place found scores {candidates[0]['score']:.4f}, below the 0 of the unchanged "
                     "plan: by these weights no place found improves on the plan.")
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
                     f"not allowed or no scored place nearby, 1 to 255 maps score_min ({lo:.4f}, the {round(CLIP_PCT * 100)}th percentile, lower "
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
