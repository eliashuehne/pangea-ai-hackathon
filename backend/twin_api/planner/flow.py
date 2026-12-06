"""Deterministic min-cost flow relocation solver with spatial coarsening."""

from __future__ import annotations

import heapq
import math
from dataclasses import dataclass

import numpy as np

UNPLACED_COST_PER_PERSON = 10_000_000.0


@dataclass(frozen=True)
class FlowResult:
    """Cell-level relocation flows produced by min-cost flow."""

    moves: list[tuple[int, int, float, float]]  # (origin_cell, target_cell, residents, distance_m)
    unplaced: dict[int, float]
    total_cost: float
    coarsen_factor: int


def _coarsen_cells(
    indices: list[int],
    values: dict[int, float],
    width: int,
    factor: int,
) -> tuple[dict[tuple[int, int], list[int]], dict[tuple[int, int], float]]:
    """Group grid cell indices into ``factor x factor`` macro-cells."""
    groups: dict[tuple[int, int], list[int]] = {}
    totals: dict[tuple[int, int], float] = {}
    for cell in sorted(indices):
        r, c = divmod(cell, width)
        key = (r // factor, c // factor)
        groups.setdefault(key, []).append(cell)
        totals[key] = totals.get(key, 0.0) + float(values.get(cell, 0.0))
    return groups, totals


def solve_min_cost_flow(
    demand: dict[int, float],
    room: dict[int, float],
    width: int,
    kx: float,
    ky: float,
    *,
    target_penalty: dict[int, float] | None = None,
    max_move_m: float | None = None,
    max_nodes: int = 1800,
    k_nearest: int = 24,
) -> FlowResult:
    """Solve resident relocation as a sparse min-cost max-flow problem.

    Coarsens origins and receivers to ``factor x factor`` macro-cells when needed
    so node count stays bounded on large cities, then disaggregates flows back to
    original 100 m cells proportionally without exceeding any cell capacity.
    """
    active_origins = [i for i, v in demand.items() if v > 0.5]
    active_targets = [j for j, v in room.items() if v > 0.5]
    if not active_origins:
        return FlowResult([], {}, 0.0, 1)
    if not active_targets:
        return FlowResult([], dict(demand), sum(demand.values()) * UNPLACED_COST_PER_PERSON, 1)

    factor = 1
    while True:
        o_groups, o_totals = _coarsen_cells(active_origins, demand, width, factor)
        t_groups, t_totals = _coarsen_cells(active_targets, room, width, factor)
        if len(o_groups) + len(t_groups) <= max_nodes or factor >= 8:
            break
        factor *= 2

    o_keys = sorted(o_groups)
    t_keys = sorted(t_groups)
    n_o = len(o_keys)
    n_t = len(t_keys)

    def _centroid(cells: list[int]) -> tuple[float, float]:
        xs = [(c % width) * kx for c in cells]
        ys = [(c // width) * ky for c in cells]
        return sum(xs) / len(xs), sum(ys) / len(ys)

    o_pos = np.array([_centroid(o_groups[k]) for k in o_keys], dtype=np.float64)
    t_pos = np.array([_centroid(t_groups[k]) for k in t_keys], dtype=np.float64)

    t_pen_macro = np.zeros(n_t, dtype=np.float64)
    if target_penalty:
        for ti, k in enumerate(t_keys):
            cells = t_groups[k]
            t_pen_macro[ti] = sum(target_penalty.get(c, 0.0) for c in cells) / len(cells)

    # Graph layout: 0 = SRC, 1..n_o = origins, 1+n_o..n_o+n_t = targets, SINK = 1+n_o+n_t
    src = 0
    o_off = 1
    t_off = 1 + n_o
    sink = 1 + n_o + n_t
    n_nodes = sink + 1

    # Integer units (1 unit = 1 resident, rounded safely to preserve capacity invariants).
    adj: list[list[list[float]]] = [[] for _ in range(n_nodes)]

    def add_edge(u: int, v: int, cap: int, cost: float) -> int:
        fwd_idx = len(adj[u])
        rev_idx = len(adj[v])
        adj[u].append([v, cap, cost, rev_idx])
        adj[v].append([u, 0, -cost, fwd_idx])
        return fwd_idx

    total_supply = 0
    origin_supplies: list[int] = []
    for oi, k in enumerate(o_keys):
        supply = max(0, round(o_totals[k]))
        origin_supplies.append(supply)
        total_supply += supply
        if supply > 0:
            add_edge(src, o_off + oi, supply, 0.0)

    target_caps: list[int] = []
    for ti, k in enumerate(t_keys):
        cap = max(0, int(math.floor(t_totals[k] + 1e-6)))
        target_caps.append(cap)
        if cap > 0:
            add_edge(t_off + ti, sink, cap, 0.0)

    if total_supply == 0 or sum(target_caps) == 0:
        return FlowResult([], dict(demand), sum(demand.values()) * UNPLACED_COST_PER_PERSON, factor)

    # Sparse k-nearest feasible edges per origin, plus overflow edge to sink.
    # Use a complete bipartite edge set when small enough, or k_pick >= 80 otherwise.
    k_pick = n_t if n_o * n_t <= 30_000 else min(max(k_nearest, 80), n_t)
    origin_edges: list[tuple[int, int, int, float]] = []  # (oi, ti, adj_idx, dist_m)
    for oi in range(n_o):
        if origin_supplies[oi] <= 0:
            continue
        dx = t_pos[:, 0] - o_pos[oi, 0]
        dy = t_pos[:, 1] - o_pos[oi, 1]
        dists = np.hypot(dx, dy)
        if max_move_m is not None:
            valid = np.flatnonzero((dists <= max_move_m) & (np.array(target_caps) > 0))
        else:
            valid = np.flatnonzero(np.array(target_caps) > 0)
        if len(valid):
            costs = dists[valid] + t_pen_macro[valid]
            if len(valid) > k_pick:
                pick = valid[np.argpartition(costs, k_pick)[:k_pick]]
            else:
                pick = valid
            # Sort deterministically by cost then index.
            pick = pick[np.lexsort((pick, dists[pick] + t_pen_macro[pick]))]
            for ti in pick:
                ti_int = int(ti)
                edge_cost = float(dists[ti_int] + t_pen_macro[ti_int])
                idx = add_edge(o_off + oi, t_off + ti_int, origin_supplies[oi], edge_cost)
                origin_edges.append((oi, ti_int, idx, float(dists[ti_int])))
        # Fallback overflow edge so every flow terminates cleanly.
        add_edge(o_off + oi, sink, origin_supplies[oi], UNPLACED_COST_PER_PERSON)

    # Successive Shortest Path with Johnson potentials.
    potential = [0.0] * n_nodes
    total_cost = 0.0
    inf = float("inf")
    remaining = total_supply
    while remaining > 0:
        dist = [inf] * n_nodes
        parent_v = [-1] * n_nodes
        parent_e = [-1] * n_nodes
        dist[src] = 0.0
        pq: list[tuple[float, int]] = [(0.0, src)]
        while pq:
            d, u = heapq.heappop(pq)
            if d > dist[u] + 1e-9:
                continue
            pu = potential[u]
            for ei, (v, cap, cost, _) in enumerate(adj[u]):
                if cap <= 0:
                    continue
                nd = d + cost + pu - potential[v]
                if nd < dist[v] - 1e-9:
                    dist[v] = nd
                    parent_v[v] = u
                    parent_e[v] = ei
                    heapq.heappush(pq, (nd, v))
        if dist[sink] == inf:
            break
        for i in range(n_nodes):
            if dist[i] < inf:
                potential[i] += dist[i]
        push = remaining
        v = sink
        while v != src:
            u = parent_v[v]
            ei = parent_e[v]
            push = min(push, int(adj[u][ei][1]))
            v = u
        v = sink
        while v != src:
            u = parent_v[v]
            ei = parent_e[v]
            rev = int(adj[u][ei][3])
            adj[u][ei][1] -= push
            adj[v][rev][1] += push
            total_cost += push * float(adj[u][ei][2])
            v = u
        remaining -= push

    # Disaggregate macro flows back to 100 m cells without exceeding cell room.
    rem_demand = {c: float(demand[c]) for c in active_origins}
    rem_room = {c: float(room[c]) for c in active_targets}
    moves: list[tuple[int, int, float, float]] = []

    for oi, ti, idx, _ in origin_edges:
        flow_amount = float(origin_supplies[oi] - adj[o_off + oi][idx][1])
        if flow_amount <= 0:
            continue
        o_cells = [c for c in o_groups[o_keys[oi]] if rem_demand.get(c, 0.0) > 1e-6]
        t_cells = [c for c in t_groups[t_keys[ti]] if rem_room.get(c, 0.0) > 1e-6]
        o_idx = t_idx = 0
        left = flow_amount
        while left > 1e-6 and o_idx < len(o_cells) and t_idx < len(t_cells):
            oc = o_cells[o_idx]
            tc = t_cells[t_idx]
            take = min(left, rem_demand[oc], rem_room[tc])
            if take > 1e-6:
                dx = ((tc % width) - (oc % width)) * kx
                dy = ((tc // width) - (oc // width)) * ky
                moves.append((oc, tc, take, math.hypot(dx, dy)))
                rem_demand[oc] -= take
                rem_room[tc] -= take
                left -= take
            if rem_demand[oc] <= 1e-6:
                o_idx += 1
            if rem_room[tc] <= 1e-6:
                t_idx += 1

    # If sparse k-nearest left any unplaced supply while targets still have room,
    # route the remainder greedily to nearest remaining cells with room.
    for oc in active_origins:
        if rem_demand[oc] <= 1e-6:
            continue
        ox, oy = (oc % width) * kx, (oc // width) * ky
        avail_targets = [tc for tc in active_targets if rem_room[tc] > 1e-6]
        avail_targets.sort(key=lambda tc: math.hypot(((tc % width) - (oc % width)) * kx,
                                                     ((tc // width) - (oc // width)) * ky))
        for tc in avail_targets:
            if rem_demand[oc] <= 1e-6:
                break
            d = math.hypot((tc % width) * kx - ox, (tc // width) * ky - oy)
            if max_move_m is not None and d > max_move_m:
                break
            take = min(rem_demand[oc], rem_room[tc])
            if take > 1e-6:
                moves.append((oc, tc, take, d))
                rem_demand[oc] -= take
                rem_room[tc] -= take

    unplaced = {c: v for c, v in rem_demand.items() if v > 1e-3}
    return FlowResult(moves=moves, unplaced=unplaced, total_cost=total_cost, coarsen_factor=factor)
