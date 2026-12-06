"""The Living City, stage 2: the network grown by the adaptive model of
Tero et al. (2010) on today's roads.

Source of the model: Tero, A., Takagi, S., Saigusa, T., Ito, K., Bebber,
D. P., Fricker, M. D., Yumiki, K., Kobayashi, R., Nakagaki, T. (2010).
Rules for biologically inspired adaptive network design. Science 327,
439-442. doi:10.1126/science.1177894. All equations are on p. 441:

  flux        Q_ij = D_ij (p_i - p_j) / L_ij                       (eq. 1)
  driving     at each time step a random food source (FS) is the source
              with inflow I0, a second random FS is the sink with outflow
              I0, and inflow equals outflow at every other node
  adaptation  dD_ij/dt = f(|Q_ij|) - D_ij,  f(Q) = Q^gamma / (1 + Q^gamma)
  parameters  gamma = 1.8 and I0 = 2 in the typical run of Fig. 4;
              I0 from 0.20 to 7.19 at gamma = 1.80 in Fig. 3;
              I0 = 0.20 with gamma = 1.15 gave the network closest to the
              Tokyo rail network (p. 441, fig. S2B)
  measures    cost TL_MST (total length over the length of the minimum
              spanning tree), transport MD_MST (mean shortest distance
              between FS pairs over the same on the MST) and fault
              tolerance FT (Fig. 3); FT is read as the share of single-link
              failures that leave all FS connected, because Fig. 3B puts
              the MST at FT = 0 and the text says only 4 % of faults in the
              rail network isolate a part (p. 440)

How this script applies the model to Valencia (each point is also written
to network/growth/meta.json under "rules"):

  1. Domain: the road graph of stage 1 (twin_api.safe_network: vehicle
     roads, zones read cell by cell from the 100 m and 50 m grids). Tubes are
     the safe road pieces plus every candidate link of stage 1 (shortest
     paths through a zone or outside the boundary between road parts that
     hold districts, up to 15 per pair of parts). Every other road piece in a
     counted zone is blocked, as the authors blocked sea and lakes with strong
     light (Fig. 2B).
  2. Graph: road junctions, district anchors and the ends of candidate links
     are nodes; the chains of road pieces between them are tubes. Dead ends
     without a district carry no flow in the model and are left out.
  3. Food sources: the district anchors of stage 1. A district is drawn as
     source or sink with a probability proportional to its residents. The
     authors gave Tokyo seven FS "to match the importance of Tokyo" (Fig. 4).
  4. Each time step draws B source and sink pairs and averages f over them.
     With B = 1 this is the authors' rule; B > 1 lowers the noise.
  5. Explicit Euler steps of length dt from D = 1 with seeded random
     fluctuations of +-5 % (the authors used random starting values; their
     amplitude and time step are in the supporting material, which we have
     not read). Tubes whose D falls below 1e-9 leave the pressure solve.
  6. The pressure equation is solved with conjugate gradients and a Jacobi
     preconditioner, potentials per food source warm-started from the last
     step. Pure Python standard library; --workers solve in parallel.

Use as a library (for example to rebuild the Tokyo experiment on a mesh):

  import sys; sys.path.insert(0, "backend")
  from twin_api.network_growth import run_model, network_measures
  model = {"nodes": [[x, y], ...],
           "edges": [{"u": 0, "v": 1, "length_m": 1.0}, ...],
           "food": [{"node": 0, "residents": 7}, {"node": 5, "residents": 1}, ...]}
  res = run_model(model, I0=2.0, gamma=1.8, light=1.0, floor=0.0, pairs=1, dt=0.01, steps=5000)
  res["D_tail"]  # conductance per edge; res["frames"] holds D at the frame steps

  food[0] is the grounded node. pairs=1 is the paper's rule (one source and
  sink pair per step); weights act as the number of food sources at a node.

Usage (from backend/):
  uv run python -m twin_api.network_growth build      tube graph, model run, measures, all files
  uv run python -m twin_api.network_growth sweep      the I0 range of Fig. 3, measures only
  uv run python -m twin_api.network_growth fragment   data/numbers.d/growth.json from meta.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import sys
import time
from array import array
from collections import Counter, defaultdict
from pathlib import Path

from . import safe_network as bn  # stage 1: same graph, zones, districts and candidate links
from .paths import REPO_ROOT as ROOT

OUT = ROOT / "network" / "growth"
PAPER = ("Tero et al. 2010, Rules for biologically inspired adaptive network design, "
         "Science 327:439-442, doi:10.1126/science.1177894")


def log(msg, t0=[time.time()]):
    print(f"[{time.time() - t0[0]:7.1f} s] {msg}", file=sys.stderr, flush=True)


def sha256(path):
    return bn.sha256(path)


# ---------------------------------------------------------------- prepare

def prepare(districts_path: Path, bbox=None, mode="safe"):
    """Simplified tube graph for the model, from the stage 1 road graph.
    mode "safe": safe road pieces plus the candidate links (the model domain).
    mode "all": every vehicle road inside the city, zones open, plus the
    candidate links; used for the worst-case scenario."""
    g100, g50 = bn.Grid(bn.GRID100), bn.Grid(bn.GRID50)
    zones = bn.Zones(g100, g50)
    g, _ = bn.build_graph(bn.ROADS, zones)
    E, N = len(g.eu), len(g.lon)
    cat = ["zone" if g.ezone_any[e] > 0 else "outside" if g.eout[e] > 0 else "safe" for e in range(E)]
    log(f"road graph: {N} vertices, {E} pieces")

    uf = bn.UnionFind(N)
    safe_node = [False] * N
    for e in range(E):
        if cat[e] == "safe":
            uf.union(g.eu[e], g.ev[e])
            safe_node[g.eu[e]] = safe_node[g.ev[e]] = True
    comp_of = [uf.find(n) if safe_node[n] else -1 for n in range(N)]
    comp_size = Counter(c for c in comp_of if c >= 0)
    districts, _ = bn.load_districts(districts_path, g100)
    bn.anchor_districts(districts, g, g100, comp_of, comp_size, safe_node)
    terminal = {comp_of[d["node"]] for d in districts if d["node"] is not None}
    cands = bn.find_links(g, comp_of, terminal, cat)
    chan = bn.channel_line()
    for k, c in enumerate(cands):
        c["detail"] = bn.crossing_detail(g, zones, c)
        c["kind"] = bn.kind_of(c, c["detail"], chan)
        c["cid"] = f"C{k + 1:03d}"
        c["name"] = bn.link_name(g, c["edges"])
    log(f"districts: {len(districts)}, road parts holding them: {len(terminal)}, candidate links: {len(cands)}")

    cand_of = defaultdict(set)
    for k, c in enumerate(cands):
        for e in c["edges"]:
            cand_of[e].add(k)
    if mode == "all":
        domain = [e for e in range(E) if cat[e] in ("safe", "zone") or e in cand_of]
    else:
        domain = [e for e in range(E) if cat[e] == "safe" or e in cand_of]
    if bbox:
        w, s, ea, n_ = bbox
        inb = lambda v: w <= g.lon[v] <= ea and s <= g.lat[v] <= n_
        domain = [e for e in domain if inb(g.eu[e]) and inb(g.ev[e])]

    food_res = defaultdict(float)
    food_ds = defaultdict(list)
    for d in districts:
        if d["node"] is not None:
            food_res[d["node"]] += d["residents"]
            food_ds[d["node"]].append(d["id"])

    inc = defaultdict(list)
    for e in domain:
        if g.eu[e] == g.ev[e]:
            continue
        inc[g.eu[e]].append(e)
        inc[g.ev[e]].append(e)
    # component holding the most residents
    seen, best, best_res = set(), None, -1.0
    for s0 in list(inc):
        if s0 in seen:
            continue
        comp, stack = [], [s0]
        seen.add(s0)
        while stack:
            u = stack.pop()
            comp.append(u)
            for e in inc[u]:
                v = g.ev[e] if g.eu[e] == u else g.eu[e]
                if v not in seen:
                    seen.add(v)
                    stack.append(v)
        r = sum(food_res.get(u, 0.0) for u in comp)
        if r > best_res:
            best, best_res = comp, r
    alive = set(best)
    alive_e = {e for u in alive for e in inc[u]}
    # dead ends without a food source carry no flow: remove them
    deg = Counter()
    for e in alive_e:
        deg[g.eu[e]] += 1
        deg[g.ev[e]] += 1
    stack = [u for u in alive if deg[u] <= 1 and u not in food_res]
    removed = set()
    while stack:
        u = stack.pop()
        if u in removed or u in food_res:
            continue
        es = [e for e in inc[u] if e in alive_e]
        if len(es) > 1:
            continue
        removed.add(u)
        for e in es:
            alive_e.discard(e)
            v = g.ev[e] if g.eu[e] == u else g.eu[e]
            deg[v] -= 1
            if deg[v] <= 1 and v not in food_res:
                stack.append(v)
    alive -= removed
    log(f"domain: {len(alive)} vertices, {len(alive_e)} pieces after removing dead ends")

    ainc = defaultdict(list)
    for e in alive_e:
        ainc[g.eu[e]].append(e)
        ainc[g.ev[e]].append(e)

    def key(e):
        if mode == "all":   # keep zone and safe pieces in separate tubes, so the strike cuts only zone tubes
            return (frozenset(cand_of.get(e, ())), g.ezone_any[e] > 0)
        return frozenset(cand_of.get(e, ()))

    def is_node(u):
        es = ainc[u]
        return len(es) != 2 or u in food_res or key(es[0]) != key(es[1])

    nid = {}
    for u in sorted(alive):
        if is_node(u):
            nid[u] = len(nid)
    tubes, used = [], set()
    for u in sorted(nid):
        for e0 in ainc[u]:
            if e0 in used:
                continue
            verts, pieces, a, e = [u], [], u, e0
            while True:
                used.add(e)
                pieces.append(e)
                b = g.ev[e] if g.eu[e] == a else g.eu[e]
                verts.append(b)
                if b in nid:
                    break
                nxt = [f for f in ainc[b] if f != e]
                a, e = b, nxt[0]
            if verts[-1] == verts[0]:
                continue          # a loop back to the same node carries no flow
            tubes.append((verts, pieces))
    log(f"tube graph: {len(nid)} nodes, {len(tubes)} tubes")

    nodes = [[round(g.lon[u], 6), round(g.lat[u], 6)] for u in sorted(nid, key=nid.get)]
    edges = []
    for verts, pieces in tubes:
        length = sum(g.elen[e] for e in pieces)
        zone = Counter()
        for e in pieces:
            for h, v in g.ezone[e].items():
                zone[h] += v
        cls = Counter()
        names = Counter()
        for e in pieces:
            cls[g.ecls[e]] += g.elen[e]
            if g.ename[e]:
                names[g.ename[e]] += g.elen[e]
        ck = sorted(set().union(*(cand_of.get(e, set()) for e in pieces)))
        edges.append({
            "u": nid[verts[0]], "v": nid[verts[-1]],
            "length_m": round(length, 1),
            "zone_m": round(sum(g.ezone_any[e] for e in pieces), 1),
            "depth_max_m": round(max(g.edepth[e] for e in pieces), 2),
            "outside_m": round(sum(g.eout[e] for e in pieces), 1),
            "hazards": {h: round(v, 1) for h, v in sorted(zone.items())},
            "class": cls.most_common(1)[0][0] if cls else None,
            "name": names.most_common(1)[0][0] if names else None,
            "cand": [cands[k]["cid"] for k in ck],
            "coords": [[round(g.lon[x], 6), round(g.lat[x], 6)] for x in verts],
            "road_ids": sorted({str(g.eroad[e]) for e in pieces if g.eroad[e] is not None}),
        })
    food = []
    for u, r in sorted(food_res.items(), key=lambda kv: -kv[1]):
        food.append({"node": nid.get(u), "residents": r, "districts": sorted(food_ds[u])})
    dist_out = []
    for d in districts:
        dist_out.append({"id": d["id"], "residents": d["residents"], "snap": d.get("snap"),
                         "node": nid.get(d["node"]) if d["node"] is not None else None})
    cand_out = []
    for c in cands:
        cand_out.append({"id": c["cid"], "kind": c["kind"], "name": c["name"],
                         "length_m": round(c["length"], 1), "zone_m": round(c["zone_len"], 1),
                         "outside_m": round(c["outside_len"], 1),
                         "depth_max_m": c["detail"]["depth_max_m"],
                         "ground_m": c["detail"]["ground_m"],
                         "flood_level_m": c["detail"]["flood_level_m"],
                         "anchor": c["detail"]["anchor"],
                         "hazards": {h: round(v, 1) for h, v in sorted(c["zone"].items())}})
    return {"nodes": nodes, "edges": edges, "food": food, "districts": dist_out,
            "candidates": cand_out, "mode": mode}


# ---------------------------------------------------------------- solver

class Laplacian:
    """Weighted graph Laplacian on the active tubes, grounded at one node."""

    def __init__(self, n, eu, ev, ground):
        self.n, self.eu, self.ev, self.ground = n, eu, ev, ground

    def set_active(self, active, c_full):
        """Compact the system to the tubes in active (indices) and the nodes
        they touch; c_full holds D/L for every tube."""
        eu, ev = self.eu, self.ev
        nodes = {self.ground}
        for e in active:
            nodes.add(eu[e])
            nodes.add(ev[e])
        order = sorted(nodes)
        self.idx = {u: i for i, u in enumerate(order)}
        self.order = order
        self.active = list(active)
        self.au = [self.idx[eu[e]] for e in active]
        self.av = [self.idx[ev[e]] for e in active]
        self.g = self.idx[self.ground]
        self.set_c(c_full)

    def set_c(self, c_full):
        self.c = [c_full[e] for e in self.active]
        diag = [0.0] * len(self.order)
        for a, b, ce in zip(self.au, self.av, self.c):
            diag[a] += ce
            diag[b] += ce
        diag[self.g] = 0.0
        self.dinv = [1.0 / d if d > 0 else 0.0 for d in diag]

    def apply(self, x):
        y = [0.0] * len(x)
        for a, b, ce in zip(self.au, self.av, self.c):
            f = ce * (x[a] - x[b])
            y[a] += f
            y[b] -= f
        y[self.g] = 0.0
        return y

    def solve(self, k, x0=None, tol=1e-6, maxit=5000):
        """Potentials for a unit inflow at node k and outflow at the ground."""
        n = len(self.order)
        ki = self.idx.get(k)
        x = list(x0) if x0 is not None else [0.0] * n
        x[self.g] = 0.0
        if ki is None or ki == self.g:
            return [0.0] * n, 0
        ax = self.apply(x)
        r = [-v for v in ax]
        r[ki] += 1.0
        r[self.g] = 0.0
        dinv = self.dinv
        z = [ri * di for ri, di in zip(r, dinv)]
        p = z[:]
        rz = sum(ri * zi for ri, zi in zip(r, z))
        it = 0
        while it < maxit:
            if math.sqrt(sum(ri * ri for ri in r)) < tol:
                break
            ap = self.apply(p)
            pap = sum(pi * qi for pi, qi in zip(p, ap))
            if pap <= 0:
                break
            alpha = rz / pap
            x = [xi + alpha * pi for xi, pi in zip(x, p)]
            r = [ri - alpha * qi for ri, qi in zip(r, ap)]
            z = [ri * di for ri, di in zip(r, dinv)]
            rz_new = sum(ri * zi for ri, zi in zip(r, z))
            beta = rz_new / rz
            rz = rz_new
            p = [zi + beta * pi for zi, pi in zip(z, p)]
            it += 1
        return x, it

    def gaps(self, x):
        """Potential difference along each active tube (u minus v)."""
        return array("d", (x[a] - x[b] for a, b in zip(self.au, self.av)))


class Eliminator:
    """Direct solver for the grounded Laplacian: nodes are eliminated in a
    minimum degree order (star-mesh transform, i.e. Gaussian elimination of
    a symmetric diagonally dominant matrix, which needs no pivoting). The
    order depends only on the tube pattern and is computed once per pattern;
    each time step factors the new conductances in that order."""

    def __init__(self, n_full, eu, ev, active, ground):
        nodes = {ground}
        for e in active:
            nodes.add(eu[e])
            nodes.add(ev[e])
        self.nodes = sorted(nodes)
        self.idx = {u: i for i, u in enumerate(self.nodes)}
        self.n = len(self.nodes)
        self.active = list(active)
        self.au = [self.idx[eu[e]] for e in self.active]
        self.av = [self.idx[ev[e]] for e in self.active]
        self.g = self.idx[ground]
        self.order = self._min_degree()

    def _min_degree(self):
        import heapq
        n, g = self.n, self.g
        adj = [set() for _ in range(n)]
        for a, b in zip(self.au, self.av):
            if a != b:
                adj[a].add(b)
                adj[b].add(a)
        heap = [(len(adj[v]), v) for v in range(n) if v != g]
        heapq.heapify(heap)
        done = [False] * n
        order = []
        while heap:
            d, v = heapq.heappop(heap)
            if done[v]:
                continue
            if d != len(adj[v]):
                heapq.heappush(heap, (len(adj[v]), v))
                continue
            done[v] = True
            order.append(v)
            nb = adj[v]
            for a in nb:
                s = adj[a]
                s.discard(v)
                s.update(nb)
                s.discard(a)
                if a != g:
                    heapq.heappush(heap, (len(s), a))
            adj[v] = set()
        return order

    def factor(self, c):
        """c: conductance D/L per active tube, in the order of self.active."""
        adj = [{} for _ in range(self.n)]
        for a, b, ce in zip(self.au, self.av, c):
            if a == b:
                continue
            da, db = adj[a], adj[b]
            da[b] = da.get(b, 0.0) + ce
            db[a] = db.get(a, 0.0) + ce
        rec = []
        for v in self.order:
            items = list(adj[v].items())
            adj[v] = None
            wv = 0.0
            for _, w in items:
                wv += w
            rec.append((v, wv, items))
            if wv <= 0.0:
                for a, _ in items:
                    del adj[a][v]
                continue
            k = len(items)
            for i in range(k):
                a, wa = items[i]
                da = adj[a]
                del da[v]
                fa = wa / wv
                for j in range(i + 1, k):
                    b, wb = items[j]
                    w = fa * wb
                    db = adj[b]
                    da[b] = da.get(b, 0.0) + w
                    db[a] = db.get(a, 0.0) + w
        self.rec = rec
        self.fill = sum(len(it) for _, _, it in rec)

    def solve(self, b):
        """Potentials x with x[ground] = 0 for net inflow b (compact index)."""
        b = list(b)
        for v, wv, items in self.rec:
            bv = b[v]
            if bv != 0.0 and wv > 0.0:
                f = bv / wv
                for u, w in items:
                    b[u] += w * f
        x = [0.0] * self.n
        for v, wv, items in reversed(self.rec):
            if wv > 0.0:
                s = b[v]
                for u, w in items:
                    s += w * x[u]
                x[v] = s / wv
        return x


# ---------------------------------------------------------------- model

def f_response(q, gamma):
    qg = q ** gamma
    return qg / (1.0 + qg)


FLOOR_RESIDENTS = 1000.0   # every inhabited district counts with at least this many residents


D0 = 0.01   # starting conductance: a thin mesh against f(I0) (f(2) = 0.78), as at t = 0 in Fig. 4


LIGHT = 10.0   # a metre of tube inside a counted zone counts as this many metres of L


def run_model(model, I0=2.0, gamma=1.8, dt=0.1, steps=400, pairs=64, seed=1,
              jitter=0.05, thr=1e-9, n_frames=60, rebuild=0.9, on_frame=None,
              floor=FLOOR_RESIDENTS, d0=D0, tail=0.1, quiet=False, light=LIGHT,
              strike_step=None, blocked=(), light_after=None, revive=None):
    """Tero et al. 2010 on the tube graph. Returns D per tube at the frame
    times and the final state.

    model needs "nodes" (list of [lon, lat]), "edges" (dicts with u, v,
    length_m and zone_m) and "food" (dicts with node and residents, the
    weight of a food source). With strike_step, the tubes in blocked die at
    that step (the worst case strikes), L switches to light_after, and every
    other tube thinner than revive gets back that conductance (a trace the
    network can grow on again)."""
    edges = model["edges"]
    m = len(edges)
    n_full = len(model["nodes"])
    eu = [e["u"] for e in edges]
    ev = [e["v"] for e in edges]

    def lengths(lt):
        return [max(e["length_m"] + (lt - 1.0) * e.get("zone_m", 0.0), 1.0) for e in edges]

    L = lengths(light)
    food = [(f["node"], max(f["residents"], floor) if f["residents"] > 0 else 0.0)
            for f in model["food"] if f["node"] is not None]
    food = [(u, w) for u, w in food if w > 0]
    ground = food[0][0]
    rng = random.Random(seed)
    D = [d0 * (1.0 + jitter * (2.0 * rng.random() - 1.0)) for _ in range(m)]
    tail_from = steps - int(round(tail * steps))
    D_tail = [0.0] * m
    n_tail = 0
    pool = {"nodes": [], "cum": [], "tot": 0.0}

    def set_pool(allowed):
        pool["nodes"], pool["cum"], tot = [], [], 0.0
        for u, w in food:
            if allowed is None or u in allowed:
                tot += w
                pool["nodes"].append(u)
                pool["cum"].append(tot)
        pool["tot"] = tot

    def draw():
        import bisect
        nodes, cum, tot = pool["nodes"], pool["cum"], pool["tot"]
        while True:
            s = nodes[min(len(nodes) - 1, bisect.bisect_left(cum, rng.random() * tot))]
            t = nodes[min(len(nodes) - 1, bisect.bisect_left(cum, rng.random() * tot))]
            if s != t:
                return s, t

    def ground_part(active):
        adj = defaultdict(list)
        for e in active:
            adj[eu[e]].append(ev[e])
            adj[ev[e]].append(eu[e])
        seen, stack = {ground}, [ground]
        while stack:
            u = stack.pop()
            for v in adj[u]:
                if v not in seen:
                    seen.add(v)
                    stack.append(v)
        return seen

    if strike_step:
        na = max(2, n_frames // 2)
        nb = max(2, n_frames - na)
        fs = {round(strike_step * (k / (na - 1)) ** 2) for k in range(na)}
        fs |= {strike_step + round((steps - strike_step) * (k / (nb - 1)) ** 2) for k in range(nb)}
        before_from = strike_step - int(round(tail * strike_step))
    else:
        fs = {round(steps * (k / (n_frames - 1)) ** 2) for k in range(n_frames)}
        before_from = None
    frame_steps = set(fs) | {0}
    D_bacc = [0.0] * m
    n_before = 0
    D_before = None
    frames = []
    solver, n_active = None, None
    cut_food = []
    t_start = time.time()
    stats = []
    for step in range(steps + 1):
        if strike_step and step == strike_step:
            frames.append({"step": step, "t": round(step * dt, 4), "D": D[:], "phase": "grow"})
            D_before = [v / n_before for v in D_bacc] if n_before else D[:]
            gone = set(blocked)
            if revive:
                for e in range(m):
                    if e not in gone and D[e] < revive:
                        D[e] = revive
            for e in gone:
                D[e] = 0.0
            L = lengths(light_after if light_after is not None else light)
            solver = None
            frames.append({"step": step, "t": round(step * dt, 4), "D": D[:], "phase": "strike"})
            if not quiet:
                log(f"step {step}: the worst case strikes, {len(blocked)} tubes in counted zones die")
        elif step in frame_steps:
            ph = "adapt" if not strike_step else ("grow" if step < strike_step else "regrow")
            frames.append({"step": step, "t": round(step * dt, 4), "D": D[:], "phase": ph})
            if on_frame:
                on_frame(step, D)
        if strike_step and before_from <= step < strike_step:
            for e in range(m):
                D_bacc[e] += D[e]
            n_before += 1
        if step >= tail_from:
            for e in range(m):
                D_tail[e] += D[e]
            n_tail += 1
        if step == steps:
            break
        active = [e for e in range(m) if D[e] > thr]
        if solver is None or len(active) < rebuild * n_active:
            part = ground_part(active)
            set_pool(part)
            cut_food = sorted(u for u, _ in food if u not in part)
            solver = Eliminator(n_full, eu, ev, [e for e in active if eu[e] in part], ground)
            n_active = len(active)
        act = solver.active
        c = [D[e] / L[e] for e in act]
        solver.factor(c)
        F = [0.0] * len(act)
        idx = solver.idx
        au, av = solver.au, solver.av
        for _ in range(pairs):
            s, t = draw()
            while s not in idx or t not in idx:   # a source whose tubes all died: draw again
                s, t = draw()
            b = [0.0] * solver.n
            b[idx[s]] += I0
            b[idx[t]] -= I0
            x = solver.solve(b)
            for j, (a, bb, ce) in enumerate(zip(au, av, c)):
                q = ce * (x[a] - x[bb])
                if q < 0.0:
                    q = -q
                if q > 1e-300:
                    qg = q ** gamma
                    F[j] += qg / (1.0 + qg)
        keep = 1.0 - dt
        for e in range(m):
            D[e] *= keep
        w = dt / pairs
        for j, e in enumerate(act):
            D[e] += w * F[j]
        if step % 10 == 0 and not quiet:
            alive = sum(1 for e in range(m) if D[e] > 1e-3)
            stats.append({"step": step, "active": len(act), "alive_1e-3": alive, "fill": solver.fill,
                          "s": round(time.time() - t_start, 1)})
            log(f"step {step}: {len(act)} tubes in the solve, {alive} with D > 1e-3, "
                f"fill {solver.fill}, {time.time() - t_start:.1f} s")
    D_mean = [v / n_tail for v in D_tail] if n_tail else D[:]
    return {"frames": frames, "D": D, "D_tail": D_mean, "D_before": D_before, "tail_steps": n_tail,
            "food_cut_off": cut_food, "stats": stats, "seconds": round(time.time() - t_start, 1)}


# ---------------------------------------------------------------- measures

_CHANNEL = []


def channel():
    """The Turia channel line of stage 1, read once."""
    if not _CHANNEL:
        _CHANNEL.append(bn.channel_line())
    return _CHANNEL[0]


def dijkstra_tubes(adj, L, src, targets=None):
    import heapq
    dist, pred = {src: 0.0}, {src: None}
    heap = [(0.0, src)]
    left = set(targets) if targets else None
    while heap:
        d, u = heapq.heappop(heap)
        if d > dist[u]:
            continue
        if left is not None:
            left.discard(u)
            if not left:
                break
        for v, e in adj[u]:
            nd = d + L[e]
            if nd < dist.get(v, math.inf):
                dist[v] = nd
                pred[v] = e
                heapq.heappush(heap, (nd, v))
    return dist, pred


def network_measures(model, keep):
    """Measures of the network made of the tubes in keep (a set of tube
    indices): length, connected residents, crossings, fault tolerance and
    mean trip length between food sources."""
    edges = model["edges"]
    eu = [e["u"] for e in edges]
    ev = [e["v"] for e in edges]
    L = [e["length_m"] for e in edges]
    n = len(model["nodes"])
    food = [(f["node"], f["residents"]) for f in model["food"] if f["node"] is not None]
    res_at = defaultdict(float)
    for u, r in food:
        res_at[u] += r
    total_res = (sum(d["residents"] for d in model["districts"]) if model.get("districts")
                 else sum(f["residents"] for f in model["food"]))
    adj = [[] for _ in range(n)]
    for e in keep:
        adj[eu[e]].append((ev[e], e))
        adj[ev[e]].append((eu[e], e))
    # parts of the network and the part holding most residents
    comp = [-1] * n
    parts = []
    for s in range(n):
        if comp[s] >= 0 or not adj[s]:
            continue
        k = len(parts)
        stack, comp[s], members = [s], k, [s]
        while stack:
            u = stack.pop()
            for v, _ in adj[u]:
                if comp[v] < 0:
                    comp[v] = k
                    stack.append(v)
                    members.append(v)
        parts.append(members)
    part_res = Counter()
    for u, r in res_at.items():
        if comp[u] >= 0:
            part_res[comp[u]] += r
    main = part_res.most_common(1)[0][0] if part_res else None
    conn_res = part_res[main] if main is not None else 0.0
    model_res = sum(res_at.values())
    # bridges (Tarjan, iterative): a failure of a bridge cuts off the side
    # that holds fewer residents
    tin, low = [-1] * n, [0] * n
    sub_res = [0.0] * n
    timer = 0
    cut_res = {}
    for s in parts[main] if main is not None else []:
        if tin[s] >= 0:
            continue
        tin[s] = low[s] = timer
        timer += 1
        sub_res[s] = res_at.get(s, 0.0)
        stack = [(s, -1, iter(adj[s]))]
        while stack:
            u, pe, it = stack[-1]
            advanced = False
            for v, e in it:
                if e == pe:
                    continue
                if tin[v] < 0:
                    tin[v] = low[v] = timer
                    timer += 1
                    sub_res[v] = res_at.get(v, 0.0)
                    stack.append((v, e, iter(adj[v])))
                    advanced = True
                    break
                low[u] = min(low[u], tin[v])
            if advanced:
                continue
            stack.pop()
            if stack:
                p = stack[-1][0]
                low[p] = min(low[p], low[u])
                sub_res[p] += sub_res[u]
                if low[u] > tin[p]:
                    cut_res[pe] = min(sub_res[u], conn_res - sub_res[u])
    main_tubes = [e for e in keep if main is not None and comp[eu[e]] == main]
    n_main = len(main_tubes)
    cutting = [e for e, r in cut_res.items() if r > 0]
    ft_links = 1.0 - len(cutting) / n_main if n_main else 0.0
    lost = sum(cut_res[e] for e in cutting)
    ft_res = 1.0 - lost / (n_main * conn_res) if n_main and conn_res else 0.0
    len_main = sum(L[e] for e in main_tubes)
    ft_len = 1.0 - sum(L[e] for e in cutting) / len_main if len_main else 0.0
    # crossings: connected runs of kept tubes that pass through a zone or
    # leave the boundary
    hz = [e for e in keep if edges[e].get("zone_m", 0) > 0 or edges[e].get("outside_m", 0) > 0]
    hz_set = set(hz)
    seen, crossings = set(), []
    node_hz = defaultdict(list)
    safe_touch = set()
    for e in keep:
        if e not in hz_set:
            safe_touch.add(eu[e])
            safe_touch.add(ev[e])
    for e in hz:
        for u in (eu[e], ev[e]):
            if u not in safe_touch and u not in res_at:
                node_hz[u].append(e)
    for e0 in hz:
        if e0 in seen:
            continue
        run, stack = [], [e0]
        seen.add(e0)
        while stack:
            e = stack.pop()
            run.append(e)
            for u in (eu[e], ev[e]):
                for f in node_hz[u]:
                    if f not in seen:
                        seen.add(f)
                        stack.append(f)
        crossings.append(run)
    cand_by_id = {c["id"]: c for c in model.get("candidates", [])}
    cross_out = []
    for run in crossings:
        votes = Counter()
        for e in run:
            for cid in edges[e]["cand"]:
                votes[cid] += edges[e]["zone_m"] + edges[e]["outside_m"]
        cid = votes.most_common(1)[0][0] if votes else None
        c = cand_by_id.get(cid, {})
        hazards = Counter()
        for e in run:
            for h, v in edges[e]["hazards"].items():
                hazards[h] += v
        zone_run = sum(edges[e]["zone_m"] for e in run)
        cand_zone = sum(edges[e]["zone_m"] for e in run if edges[e]["cand"])
        if c and (zone_run <= 0 or cand_zone >= 0.5 * zone_run):
            kind, name, depth, anchor = c.get("kind"), c.get("name"), c.get("depth_max_m"), c.get("anchor")
        else:
            # a run on roads that are no candidate link (zones open): classified as stage 1 classifies a link
            deep = max(run, key=lambda e: edges[e].get("depth_max_m", 0.0))
            co = edges[deep]["coords"]
            anchor = co[len(co) // 2]
            depth = max(edges[e].get("depth_max_m", 0.0) for e in run)
            kind = bn.kind_of({"zone": dict(hazards), "zone_len": zone_run},
                              {"anchor": anchor, "depth_max_m": depth}, channel())
            names = Counter()
            for e in run:
                if edges[e]["name"]:
                    names[edges[e]["name"]] += L[e]
            name = names.most_common(1)[0][0] if names else None
            cid = None
        cross_out.append({"tubes": sorted(run), "candidate": cid, "kind": kind,
                          "name": name, "zone_m": round(zone_run, 1),
                          "outside_m": round(sum(edges[e]["outside_m"] for e in run), 1),
                          "length_m": round(sum(L[e] for e in run), 1),
                          "hazards": {h: round(v, 1) for h, v in sorted(hazards.items())},
                          "depth_max_m": depth, "anchor": anchor})
    kinds = Counter(c["kind"] for c in cross_out)
    # trips between food sources on the network (weighted by residents and
    # unweighted, as MD in the paper)
    anchors = sorted(u for u in res_at if main is not None and comp[u] == main)
    adj_main = adj
    wsum = wdist = usum = udist = 0.0
    for i, s in enumerate(anchors):
        rest = anchors[i + 1:]
        if not rest:
            break
        dist, _ = dijkstra_tubes(adj_main, L, s, rest)
        for t in rest:
            if t in dist:
                w = res_at[s] * res_at[t]
                wsum += w
                wdist += w * dist[t]
                usum += 1
                udist += dist[t]
    return {
        "tubes": len(keep), "length_km": round(sum(L[e] for e in keep) / 1000, 2),
        "zone_km": round(sum(edges[e].get("zone_m", 0.0) for e in keep) / 1000, 2),
        "length_main_km": round(len_main / 1000, 2),
        "parts": len(parts), "residents_connected": round(conn_res),
        "residents_connected_share_of_model": round(conn_res / model_res, 6) if model_res else 0,
        "residents_connected_share_of_city": round(conn_res / total_res, 6) if total_res else 0,
        "fault_tolerance_links": round(ft_links, 4),
        "fault_tolerance_length": round(ft_len, 4),
        "fault_tolerance_residents": round(ft_res, 6),
        "cutting_tubes": len(cutting),
        "crossings": sum(1 for c in cross_out if c["kind"] != "outside"),
        "regional_links": sum(1 for c in cross_out if c["kind"] == "outside"),
        "crossings_by_kind": dict(sorted((k, v) for k, v in kinds.items() if k != "outside")),
        "crossing_list": cross_out,
        "trip_mean_m_weighted": round(wdist / wsum, 1) if wsum else None,
        "trip_mean_m": round(udist / usum, 1) if usum else None,
        "pairs": int(usum),
    }


def mst_reference(model, domain):
    """Minimum spanning tree of the food sources over road distances in the
    domain (metric closure), laid on the roads as the union of its shortest
    paths: the cheapest connected reference, as the MST is in the paper."""
    edges = model["edges"]
    n = len(model["nodes"])
    L = [e["length_m"] for e in edges]
    adj = [[] for _ in range(n)]
    for e in domain:
        adj[edges[e]["u"]].append((edges[e]["v"], e))
        adj[edges[e]["v"]].append((edges[e]["u"], e))
    anchors = sorted({f["node"] for f in model["food"] if f["node"] is not None})
    dist_of, pred_of = {}, {}
    for s in anchors:
        dist_of[s], pred_of[s] = dijkstra_tubes(adj, L, s, anchors)
    pairs = sorted((dist_of[s][t], s, t) for i, s in enumerate(anchors) for t in anchors[i + 1:]
                   if t in dist_of[s])
    uf = bn.UnionFind(n)
    tree = set()
    for d, s, t in pairs:
        if uf.union(s, t):
            u = t
            while pred_of[s][u] is not None:
                e = pred_of[s][u]
                tree.add(e)
                u = edges[e]["u"] if edges[e]["v"] == u else edges[e]["v"]
    return tree


# ---------------------------------------------------------------- pictures

def render_svg(model, panels, path, cols=2, panel_w=760, title=None, note=None, dref=None):
    """panels: list of (label, D per tube or None for today's domain); widths
    follow the tube radius (D / dref)^(1/4)."""
    nodes = model["nodes"]
    lons = [p[0] for p in nodes]
    lats = [p[1] for p in nodes]
    lon0, lon1, lat0, lat1 = min(lons), max(lons), min(lats), max(lats)
    kx = math.cos(math.radians((lat0 + lat1) / 2))
    sx = (panel_w - 20) / ((lon1 - lon0) * kx)
    panel_h = int((lat1 - lat0) * sx) + 20 + 26
    rows = (len(panels) + cols - 1) // cols
    head = 40 if title else 0
    foot = 24 if note else 0
    W, H = cols * panel_w, rows * panel_h + head + foot
    food_r = {f["node"]: f["residents"] for f in model["food"] if f["node"] is not None}
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">',
           f'<rect width="{W}" height="{H}" fill="#0e1116"/>']
    if title:
        out.append(f'<text x="14" y="27" fill="#e8e8e8" font-family="Helvetica,Arial" font-size="18">{title}</text>')
    for k, (label, D) in enumerate(panels):
        ox = (k % cols) * panel_w + 10
        oy = head + (k // cols) * panel_h + 36

        def pt(p):
            return f"{ox + (p[0] - lon0) * kx * sx:.1f},{oy + (lat1 - p[1]) * sx:.1f}"

        out.append(f'<text x="{ox + 4}" y="{oy - 12}" fill="#cfd8dc" font-family="Helvetica,Arial" font-size="15">{label}</text>')
        dmax = dref or (max(D) if D else 1.0)
        for j, e in enumerate(model["edges"]):
            d = 1.0 if D is None else min(1.0, D[j] / dmax)
            r = d ** 0.25           # tube radius from D = pi r^4 / (8 eta), eq. 1
            if r < 0.06:
                continue
            w = 0.35 + 3.2 * r ** 2
            op = min(1.0, 0.15 + 0.85 * r)
            col = "#ff5c5c" if e["zone_m"] > 0 else "#ffd23f"
            pts = " ".join(pt(p) for p in e["coords"])
            out.append(f'<polyline points="{pts}" fill="none" stroke="{col}" stroke-opacity="{op:.2f}" '
                       f'stroke-width="{w:.2f}" stroke-linecap="round"/>')
        for u, r in food_r.items():
            x, y = pt(nodes[u]).split(",")
            out.append(f'<circle cx="{x}" cy="{y}" r="{1.2 + 0.012 * math.sqrt(r):.1f}" fill="#4fc3f7"/>')
    if note:
        out.append(f'<text x="14" y="{H - 8}" fill="#90a4ae" font-family="Helvetica,Arial" font-size="12">{note}</text>')
    out.append("</svg>")
    Path(path).write_text("\n".join(out), encoding="utf-8")


# ---------------------------------------------------------------- commands

def cmd_prepare(ns):
    dpath = Path(ns.districts)
    dpath = dpath if dpath.is_absolute() else ROOT / dpath
    bbox = [float(v) for v in ns.bbox.split(",")] if ns.bbox else None
    model = prepare(dpath, bbox)
    model["inputs"] = {
        "roads": {"file": str(bn.ROADS.relative_to(ROOT)), "call_id": bn.CALLS["roads"]},
        "grid_100m": {"file": str(bn.GRID100.relative_to(ROOT)), "call_id": bn.CALLS["grid_100m"]},
        "grid_50m": {"file": str(bn.GRID50.relative_to(ROOT)), "call_id": bn.CALLS["grid_50m"]},
        "districts": {"file": ns.districts, "sha256": sha256(dpath)},
        "bbox": bbox,
    }
    out = Path(ns.out)
    out = out if out.is_absolute() else ROOT / out
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(model, fh, ensure_ascii=False, separators=(",", ":"))
        fh.write("\n")
    log(f"wrote {out} ({out.stat().st_size // 1024} KB)")
    if ns.bench:
        bench(model)


def bench(model):
    n = len(model["nodes"])
    eu = [e["u"] for e in model["edges"]]
    ev = [e["v"] for e in model["edges"]]
    L = [max(e["length_m"], 1.0) for e in model["edges"]]
    ground = model["food"][0]["node"]
    lap = Laplacian(n, eu, ev, ground)
    c = [1.0 / x for x in L]
    lap.set_active(range(len(eu)), c)
    t = time.time()
    x, it = lap.solve(model["food"][1]["node"])
    dt = time.time() - t
    log(f"bench: cold solve {it} iterations, {dt:.2f} s, {1000 * dt / max(it, 1):.1f} ms per iteration")
    t = time.time()
    x2, it2 = lap.solve(model["food"][1]["node"], x0=[v * 1.05 for v in x])
    log(f"bench: warm solve {it2} iterations, {time.time() - t:.2f} s")


ALIVE_REL = 1e-4   # a tube belongs to the grown network if its D is at least this share of the largest D
KIND_ORDER = bn.KIND_ORDER + ["outside", None]
GEOM_SCRIPT = "backend/twin_api/network_growth.py"
ENTRY = "-m twin_api.network_growth"


def coord_pairs(features):
    pairs = set()
    for f in features:
        c = f["geometry"]["coordinates"]
        for a, b in zip(c, c[1:]):
            ka = (round(a[0], 6), round(a[1], 6))
            kb = (round(b[0], 6), round(b[1], 6))
            pairs.add((ka, kb))
            pairs.add((kb, ka))
    return pairs


def tubes_on(model, features):
    """Tubes whose every road piece lies on the given lines (same vertices)."""
    pairs = coord_pairs(features)
    keep, partial = set(), 0
    for j, e in enumerate(model["edges"]):
        cs = [tuple(p) for p in e["coords"]]
        hits = sum(1 for a, b in zip(cs, cs[1:]) if (a, b) in pairs)
        if hits == len(cs) - 1:
            keep.add(j)
        elif hits:
            partial += 1
    return keep, partial


def radius_q(D, dref):
    """Relative tube radius r = (D / dref)^(1/4) as 0 to 255 (D = pi r^4 / 8 eta)."""
    return [min(255, int(round(255.0 * (d / dref) ** 0.25))) if d > 0 else 0 for d in D]


def r6(x):
    return round(x, 6)


def districts_calls(path):
    """Toolkit calls the housing plan names as its sources."""
    try:
        plan = json.load(open(path, encoding="utf-8")).get("plan", {})
    except (OSError, ValueError):
        return []
    # keys ending in _ref name a stored shape or boundary, not a toolkit call
    out = [v for k, v in (plan.get("sources") or {}).items()
           if isinstance(v, str) and len(v) == 16 and not k.endswith("_ref")]
    return out + [c for c in plan.get("save_shapes_calls") or [] if c not in out]


EXPLORE_FRAMES = 12      # frames of the exploration front before the model frames
START_DISTRICT = "D-06-10"  # start of the exploration, as the growth order of stage 1


def reach_tubes(model, start_district=START_DISTRICT):
    """Network distance from the start district to each tube (its nearer end)."""
    start = next((d["node"] for d in model["districts"] if d["id"] == start_district), None)
    if start is None:
        start = model["food"][0]["node"]
    n = len(model["nodes"])
    adj = [[] for _ in range(n)]
    for j, e in enumerate(model["edges"]):
        adj[e["u"]].append((e["v"], j))
        adj[e["v"]].append((e["u"], j))
    reach, _ = dijkstra_tubes(adj, [e["length_m"] for e in model["edges"]], start)
    return reach


def build_frames(model, res, D_final, alive, reach_tube):
    """Frames of format living-city-growth/1: an exploration front over the
    starting mesh, then the model frames. The last frame is the final
    network: r_final for the kept tubes (at least 1), 0 for all others."""
    m = len(model["edges"])
    dref = max(max(max(f["D"]) for f in res["frames"]), max(D_final))
    r0 = radius_q(res["frames"][0]["D"], dref)
    rmax = max((x for x in reach_tube if x is not None), default=1.0)
    frames = []
    for k in range(EXPLORE_FRAMES):
        front = rmax * (k + 1) / EXPLORE_FRAMES
        frames.append({"phase": "explore", "step": 0, "t_model": 0.0,
                       "r": [r0[j] if reach_tube[j] is not None and reach_tube[j] <= front else 0
                             for j in range(m)]})
    for f in res["frames"][1:]:
        frames.append({"phase": f.get("phase", "adapt"), "step": f["step"], "t_model": f["t"],
                       "r": radius_q(f["D"], dref)})
    rf = [max(1, q) if j in alive else 0 for j, q in enumerate(radius_q(D_final, dref))]
    frames[-1]["r"] = rf
    frames[-1]["phase"] = "final"
    nf = len(frames)
    for i, fr in enumerate(frames):
        fr["t"] = round(i / (nf - 1), 4)
    first = [None] * m
    for i, fr in enumerate(frames):
        for j, q in enumerate(fr["r"]):
            if first[j] is None and q > 0:
                first[j] = i
    phases = []
    for i, fr in enumerate(frames):
        if not phases or phases[-1]["name"] != fr["phase"]:
            phases.append({"name": fr["phase"], "from": i, "to": i})
        phases[-1]["to"] = i
    return frames, first, rf, dref, phases


def write_tube_files(out, rel, model, res, D_final, alive, cross, s1_cross_tubes, params, events, label):
    """tubes.geojson, final.geojson, crossings.geojson and frames.json in out."""
    reach = reach_tubes(model)
    reach_tube = []
    for e in model["edges"]:
        x = min(reach.get(e["u"], math.inf), reach.get(e["v"], math.inf))
        reach_tube.append(round(x, 1) if x < math.inf else None)
    frames, first, rf, dref, phases = build_frames(model, res, D_final, alive, reach_tube)
    x_of = {}
    for xid in sorted(s1_cross_tubes, key=lambda x: int(x[1:]) if x[1:].isdigit() else 0):
        for e in s1_cross_tubes[xid]:
            x_of.setdefault(e, xid)
    g_of = {e: c["id"] for c in cross for e in c["tubes"]}
    feats = []
    for j, e in enumerate(model["edges"]):
        a, b = reach.get(e["u"], math.inf), reach.get(e["v"], math.inf)
        coords = e["coords"] if a <= b else e["coords"][::-1]
        feats.append({"type": "Feature", "geometry": {"type": "LineString", "coordinates": coords},
                      "properties": {"id": f"T{j:05d}", "length_m": e["length_m"], "reach_m": reach_tube[j],
                                     "first_frame": first[j], "zone_m": e["zone_m"], "outside_m": e["outside_m"],
                                     "hazards": sorted(e["hazards"]), "class": e["class"], "name": e["name"],
                                     "road_ids": e["road_ids"], "candidates": e["cand"],
                                     "crossing": x_of.get(j), "growth_crossing": g_of.get(j),
                                     "alive": j in alive, "d_final": float(f"{D_final[j]:.4g}"), "r_final": rf[j]}})
    bn.write_json(out / "tubes.geojson", {"type": "FeatureCollection", "name": f"{label}_tubes", "features": feats})
    bn.write_json(out / "final.geojson", {"type": "FeatureCollection", "name": f"{label}_final",
                                          "features": [f for f in feats if f["properties"]["alive"]]})
    cfeats = []
    for c in cross:
        lines = [feats[e]["geometry"]["coordinates"] for e in c["tubes"]]
        cfeats.append({"type": "Feature", "geometry": {"type": "MultiLineString", "coordinates": lines},
                       "properties": {k: v for k, v in c.items() if k != "tubes"}
                       | {"tubes": [f"T{e:05d}" for e in c["tubes"]]}})
    bn.write_json(out / "crossings.geojson", {"type": "FeatureCollection", "name": f"{label}_crossings",
                                              "features": cfeats})
    doc = {"format": "living-city-growth/1", "model": PAPER,
           "tubes": f"{rel}/tubes.geojson", "n_tubes": len(feats), "n_frames": len(frames),
           "order": "r lists one value per tube, in the order of the features in tubes.geojson",
           "value": "r: relative tube radius 0 to 255, r = 255 (D / d_ref)^(1/4), from D = pi r^4 / (8 eta) (eq. 1)",
           "d_ref": float(f"{dref:.6g}"),
           "time": "t: share of the playback from 0 to 1 (by frame); t_model: model time, step * dt",
           "phases": phases, "events": events,
           "final": f"the last frame is the final network: {rel}/final.geojson, equal to r_final in tubes.geojson; tubes with alive false end at 0",
           "crossings": f"{rel}/crossings.geojson; their number is in {rel}/meta.json",
           "params": params,
           "frames": [{"t": fr["t"], "t_model": fr["t_model"], "step": fr["step"], "phase": fr["phase"],
                       "r": fr["r"]} for fr in frames]}
    bn.write_json(out / "frames.json", doc)
    return feats, doc, dref, START_DISTRICT


def cmd_build(ns):
    dpath = Path(ns.districts)
    dpath = dpath if dpath.is_absolute() else ROOT / dpath
    out = Path(ns.out)
    out = out if out.is_absolute() else ROOT / out
    model = prepare(dpath, None)
    m = len(model["edges"])
    params = {"I0": ns.I0, "gamma": ns.gamma, "light": ns.light, "dt": ns.dt, "steps": ns.steps, "pairs": ns.pairs,
              "seed": ns.seed, "d0": D0, "jitter": 0.05, "floor_residents": FLOOR_RESIDENTS,
              "solve_threshold": 1e-9, "tail_share": 0.1, "alive_rel": ns.alive}
    log(f"model run: {json.dumps(params)}")
    res = run_model(model, I0=ns.I0, gamma=ns.gamma, dt=ns.dt, steps=ns.steps, pairs=ns.pairs,
                    seed=ns.seed, n_frames=ns.frames, light=ns.light)
    D = res["D_tail"]
    dmax = max(D)
    alive = {j for j in range(m) if D[j] >= ns.alive * dmax}
    log(f"grown network: {len(alive)} tubes")

    domain = set(range(m))
    mst = mst_reference(model, domain)
    meas = {"grown": network_measures(model, alive),
            "mst": network_measures(model, mst),
            "domain": network_measures(model, domain)}
    stage1_src = None
    s1_cross_tubes = {}
    if ns.stage1:
        s1dir = Path(ns.stage1)
        s1dir = s1dir if s1dir.is_absolute() else ROOT / s1dir
        e1 = json.load(open(s1dir / "edges.geojson", encoding="utf-8"))["features"]
        keep1, partial1 = tubes_on(model, e1)
        meas["stage1"] = network_measures(model, keep1)
        meas["stage1"]["tubes_partly_on_stage1"] = partial1
        both = alive & keep1
        lk = sum(model["edges"][e]["length_m"] for e in both) / 1000
        meas["grown"]["on_stage1_km"] = round(lk, 2)
        meas["grown"]["on_stage1_share"] = round(lk / meas["grown"]["length_km"], 4)
        c1 = json.load(open(s1dir / "crossings.geojson", encoding="utf-8"))["features"]
        for f in c1:
            k, _ = tubes_on(model, [f])
            s1_cross_tubes[f["properties"]["id"]] = k
        m1 = json.load(open(s1dir / "meta.json", encoding="utf-8"))
        # crossings of stage 1 as stage 1 counts them (its own links); the tube groups above stay for reference
        off = m1.get("crossings", {})
        meas["stage1"]["crossings_tube_groups"] = meas["stage1"]["crossings"]
        meas["stage1"]["crossings_by_kind_tube_groups"] = meas["stage1"]["crossings_by_kind"]
        meas["stage1"]["crossings"] = off.get("count")
        meas["stage1"]["crossings_by_kind"] = off.get("by_kind")
        meas["stage1"]["regional_links"] = len(m1.get("regional_links") or [])
        stage1_src = {"dir": ns.stage1, "districts": m1.get("inputs", {}).get("districts"),
                      "length_km": m1.get("network", {}).get("length_km"),
                      "crossings": m1.get("crossings", {}).get("by_kind"),
                      "trip_mean_today_m": m1.get("trips", {}).get("mean_today_m")}
    ref = meas["mst"]
    for x in meas.values():
        x["cost_tl_mst"] = round(x["length_main_km"] / ref["length_main_km"], 3)
        x["transport_md_mst"] = round(x["trip_mean_m"] / ref["trip_mean_m"], 3) if x["trip_mean_m"] else None
        x["transport_md_mst_weighted"] = (round(x["trip_mean_m_weighted"] / ref["trip_mean_m_weighted"], 3)
                                          if x["trip_mean_m_weighted"] else None)
        x["benefit_cost_alpha"] = round(x["fault_tolerance_links"] / x["cost_tl_mst"], 3)

    # crossings of the grown network: ids G1.. by kind and from west to east
    cross = meas["grown"]["crossing_list"]
    cross.sort(key=lambda c: (KIND_ORDER.index(c["kind"]) if c["kind"] in KIND_ORDER else 99,
                              (c["anchor"] or [0, 0])[0]))
    cross_of = {}
    for k, c in enumerate(cross, 1):
        c["id"] = f"G{k}"
        ts = set(c["tubes"])
        c["stage1"] = sorted((x for x, k1 in s1_cross_tubes.items() if ts & k1),
                             key=lambda x: int(x[1:]) if x[1:].isdigit() else 0)
        for e in c["tubes"]:
            cross_of[e] = c["id"]
    for x in meas.values():
        if x is not meas["grown"]:
            x.pop("crossing_list", None)

    out.mkdir(parents=True, exist_ok=True)
    rel = str(out.relative_to(ROOT)) if out.is_relative_to(ROOT) else str(out)
    feats, frames_doc, dref, start_district = write_tube_files(
        out, rel, model, res, D, alive, cross, s1_cross_tubes, params, events=[],
        label="valencia_living_city_growth")

    # picture in four panels, as Fig. 4 of the paper
    fr = res["frames"]
    pick = [fr[0], min(fr, key=lambda f: abs(f["t"] - 2.0)), min(fr, key=lambda f: abs(f["t"] - 10.0))]
    panels = [(f"t = {p['t']:g}", p["D"]) for p in pick] + [(f"t = {fr[-1]['t']:g}: grown network", D)]
    render_svg(model, panels, out / "panels.svg", dref=dref, cols=4, panel_w=620,
               title=f"Valencia, adaptive network of Tero et al. 2010 on today's safe roads (I0 = {ns.I0:g}, gamma = {ns.gamma:g})",
               note="Yellow: tubes on safe roads, red: tubes through a counted zone, blue: districts of the submitted housing plan (dot area by residents). Width follows the tube radius (D / D_max)^(1/4).")

    meta = {
        "name": "valencia_living_city_growth",
        "generated_by": f"uv run python {ENTRY} build " + " ".join(sys.argv[2:]),
        "data_version": bn.DATA_VERSION,
        "paper": {
            "source": PAPER,
            "copy_read": "https://pdodds.w3.uvm.edu/files/papers/others/2010/tero2010a.pdf",
            "flux": "Q_ij = D_ij (p_i - p_j) / L_ij (eq. 1, p. 441)",
            "driving": "each time step a random food source is the source with inflow I0 and a second one the sink with outflow I0; inflow equals outflow at every other node (p. 441)",
            "adaptation": "dD_ij/dt = f(|Q_ij|) - D_ij, f(Q) = Q^gamma / (1 + Q^gamma) (p. 441)",
            "values": {"typical_run": {"I0": 2.0, "gamma": 1.8, "where": "Fig. 4 and p. 441"},
                       "range_fig3": {"I0": [0.20, 7.19], "gamma": 1.80, "where": "Fig. 3"},
                       "closest_to_tokyo_rail": {"I0": 0.20, "gamma": 1.15, "where": "p. 441, fig. S2B"}},
            "measures": "TL_MST, MD_MST and FT as in Fig. 3; FT read as the share of single-link failures that leave all food sources connected (Fig. 3B puts the MST at 0; p. 440: 4 % of faults isolate a part of the rail network)",
            "reported": {"rail": {"TL_MST": 1.8, "MD_MST": 0.85, "faults_isolating": 0.04},
                         "physarum": {"TL_MST": [1.75, 0.30], "faults_isolating_illuminated": [0.14, 0.04]},
                         "model_I0_2_gamma_1_8": {"alpha": 0.7, "MD_MST": 0.85}},
            "not_read": "supporting online material (time step, starting values, mesh)",
        },
        "rules": [
            "Domain: the stage 1 road graph (vehicle roads; zones read cell by cell from the 100 m and 50 m grids). Tubes are the safe road pieces and every candidate link of stage 1 (shortest paths through a zone or outside the boundary between road parts that hold districts, up to 15 per pair of parts). All other road pieces in counted zones are blocked, as the authors blocked sea and lakes with strong light (Fig. 2B).",
            "Graph: junctions, district anchors and the ends of candidate links are nodes; chains of road pieces between them are tubes; dead ends without a district are left out because they carry no flow.",
            f"Food sources: the district anchors of stage 1; a district is drawn as source or sink with probability proportional to its residents, at least {FLOOR_RESIDENTS:g} for every inhabited district (without the floor, tubes to districts with 1 to 30 residents die because they are almost never drawn).",
            f"Each time step draws {ns.pairs} source and sink pairs and averages f over them; with 1 pair this is the paper's rule.",
            f"Light: a metre of tube inside a counted zone counts as {ns.light:g} metres of L in the model, so the network crosses zones on short paths. The authors kept the plasmodium off lit areas (Fig. 2B); here the candidate links stay passable but cost more. Lengths in the measures are real metres.",
            f"Explicit Euler steps dt = {ns.dt:g}, {ns.steps} steps, start D = {D0:g} with random fluctuations of +-5 % (seed {ns.seed}). Tubes below D = 1e-9 leave the pressure solve.",
            "Pressure: grounded Laplacian solved by direct elimination in minimum degree order, pure Python.",
            f"Grown network: tubes whose mean D over the last {res['tail_steps']} steps is at least {ns.alive:g} of the largest mean D.",
            "Cost reference: minimum spanning tree of the food sources over road distances in the domain, laid on the roads as the union of its shortest paths.",
            "Fault tolerance: share of single-tube failures in the main part that leave all food sources connected (links), the same weighted by tube length (length), and the mean share of connected residents that stay connected after a single tube failure (residents).",
        ],
        "inputs": {
            "roads": {"file": str(bn.ROADS.relative_to(ROOT)), "call_id": bn.CALLS["roads"]},
            "grid_100m": {"file": str(bn.GRID100.relative_to(ROOT)), "call_id": bn.CALLS["grid_100m"]},
            "grid_50m": {"file": str(bn.GRID50.relative_to(ROOT)), "call_id": bn.CALLS["grid_50m"]},
            "waterways": {"file": str(bn.WATERWAYS.relative_to(ROOT)), "call_id": bn.CALLS["waterways"]},
            "districts": {"file": ns.districts, "git": ns.districts_git, "sha256": sha256(dpath),
                          "call_ids": districts_calls(dpath)},
            "stage1": stage1_src,
        },
        "graph": {"nodes": len(model["nodes"]), "tubes": m, "candidate_links": len(model["candidates"]),
                  "food_nodes": sum(1 for f in model["food"] if f["node"] is not None),
                  "residents_on_food_nodes": round(sum(f["residents"] for f in model["food"] if f["node"] is not None)),
                  "districts_without_node": [d["id"] for d in model["districts"] if d["node"] is None],
                  "start_district": start_district, "exploration_frames": EXPLORE_FRAMES},
        "params": params,
        "measures": meas,
        "candidates": model["candidates"],
        "run": {"seconds": res["seconds"], "stats": res["stats"], "model_frames": len(res["frames"]),
                "frames": frames_doc["n_frames"], "food_cut_off": res["food_cut_off"]},
        "final": {"network": "network/growth/final.geojson",
                  "rule": "tubes whose mean D over the last tenth of the run is at least alive_rel of the largest",
                  "crossings": "measures.grown.crossings (through zones) and measures.grown.regional_links"},
    }
    bn.write_json(out / "meta.json", meta, indent=1)
    write_fragment(ns, meta)
    log(f"wrote {out}")


REVIVE = 1e-6   # trace conductance every tube outside the zones gets back when the worst case strikes


def cmd_strike(ns):
    """The worst case strikes: the network grows on all roads of the city with
    the zones open; then the tubes in counted zones die, except the candidate
    links of stage 1, and the network grows on and reorganises."""
    dpath = Path(ns.districts)
    dpath = dpath if dpath.is_absolute() else ROOT / dpath
    out = Path(ns.out)
    out = out if out.is_absolute() else ROOT / out
    model = prepare(dpath, None, mode="all")
    m = len(model["edges"])
    edges = model["edges"]
    blocked = [j for j, e in enumerate(edges) if e["zone_m"] > 0 and not e["cand"]]
    steps = ns.before + ns.after
    params = {"I0": ns.I0, "gamma": ns.gamma, "light_before": 1.0, "light_after": ns.light, "dt": ns.dt,
              "steps_before": ns.before, "steps_after": ns.after, "pairs": ns.pairs, "seed": ns.seed,
              "d0": D0, "jitter": 0.05, "floor_residents": FLOOR_RESIDENTS, "solve_threshold": 1e-9,
              "revive": REVIVE, "tail_share": 0.1, "alive_rel": ns.alive, "blocked_tubes": len(blocked)}
    log(f"worst case run: {json.dumps(params)}")
    res = run_model(model, I0=ns.I0, gamma=ns.gamma, dt=ns.dt, steps=steps, pairs=ns.pairs, seed=ns.seed,
                    n_frames=ns.frames, light=1.0, strike_step=ns.before, blocked=blocked,
                    light_after=ns.light, revive=REVIVE)
    Db, Da = res["D_before"], res["D_tail"]
    alive_b = {j for j in range(m) if Db[j] >= ns.alive * max(Db)}
    alive_a = {j for j in range(m) if Da[j] >= ns.alive * max(Da)}
    before = network_measures(model, alive_b)
    after = network_measures(model, alive_a)
    L = [e["length_m"] for e in edges]
    # stage 1 for the crossing ids and the official count
    s1dir = Path(ns.stage1)
    s1dir = s1dir if s1dir.is_absolute() else ROOT / s1dir
    m1 = json.load(open(s1dir / "meta.json", encoding="utf-8"))
    s1_cross_tubes = {}
    for f in json.load(open(s1dir / "crossings.geojson", encoding="utf-8"))["features"]:
        k, _ = tubes_on(model, [f])
        s1_cross_tubes[f["properties"]["id"]] = k
    # how much of the network after the strike lies on the network grown on safe roads (build)
    gpath = ROOT / "network/growth/final.geojson"
    if gpath.exists():
        on_grown, _ = tubes_on(model, json.load(open(gpath, encoding="utf-8"))["features"])
        lk = sum(L[e] for e in alive_a & on_grown) / 1000
        after["on_grown_km"] = round(lk, 2)
        after["on_grown_share"] = round(lk / after["length_km"], 4) if after["length_km"] else None
    for meas, prefix in ((before, "B"), (after, "G")):
        cl = meas["crossing_list"]
        cl.sort(key=lambda c: (KIND_ORDER.index(c["kind"]) if c["kind"] in KIND_ORDER else 99,
                               (c["anchor"] or [0, 0])[0]))
        for k, c in enumerate(cl, 1):
            c["id"] = f"{prefix}{k}"
            ts = set(c["tubes"])
            c["stage1"] = sorted((x for x, k1 in s1_cross_tubes.items() if ts & k1),
                                 key=lambda x: int(x[1:]) if x[1:].isdigit() else 0)
    river_kinds = ("old_riverbed", "river_channel", "river_shallow", "river_plain")
    comparison = {
        "old_riverbed_before": before["crossings_by_kind"].get("old_riverbed", 0),
        "river_before": sum(before["crossings_by_kind"].get(k, 0) for k in river_kinds),
        "old_riverbed_after": after["crossings_by_kind"].get("old_riverbed", 0),
        "river_after": sum(after["crossings_by_kind"].get(k, 0) for k in river_kinds),
        "old_riverbed_stage1": (m1.get("crossings", {}).get("by_kind") or {}).get("old_riverbed"),
        "crossings_stage1": m1.get("crossings", {}).get("count"),
        "zone_km_before": before["zone_km"], "zone_km_after": after["zone_km"],
    }
    strike_idx = next(i for i, f in enumerate(res["frames"]) if f.get("phase") == "strike")
    out.mkdir(parents=True, exist_ok=True)
    rel = str(out.relative_to(ROOT)) if out.is_relative_to(ROOT) else str(out)
    events = [{"frame": EXPLORE_FRAMES + strike_idx - 1, "t_model": round(ns.before * ns.dt, 4),
               "what": "the worst case strikes: tubes in counted zones die, except the candidate links of stage 1"}]
    cross = after["crossing_list"]
    feats, frames_doc, dref, start_district = write_tube_files(
        out, rel, model, res, Da, alive_a, cross, s1_cross_tubes, params, events,
        label="valencia_living_city_worst_case")
    events[0]["t"] = frames_doc["frames"][events[0]["frame"]]["t"]
    frames_doc["events"] = events
    bn.write_json(out / "frames.json", frames_doc)
    fr = res["frames"]
    hit = fr[strike_idx]
    panels = [(f"t = 0, all roads, zones open", fr[0]["D"]),
              (f"t = {ns.before * ns.dt:g}: grown with the zones open", Db),
              (f"t = {hit['t']:g}: the worst case strikes", hit["D"]),
              (f"t = {steps * ns.dt:g}: reorganised", Da)]
    render_svg(model, panels, out / "panels.svg", dref=dref, cols=4, panel_w=620,
               title=f"Valencia: the worst case strikes (adaptive network of Tero et al. 2010, I0 = {ns.I0:g}, gamma = {ns.gamma:g})",
               note="Yellow: tubes on safe roads. Red: tubes through a counted zone. Blue: districts of the submitted housing plan. Width follows the tube radius.")
    for meas in (before, after):
        meas["crossing_list"] = [{k: v for k, v in c.items() if k != "tubes"} | {"tubes": len(c["tubes"])}
                                 for c in meas["crossing_list"]]
    meta = {
        "name": "valencia_living_city_worst_case",
        "generated_by": f"uv run python {ENTRY} strike " + " ".join(sys.argv[2:]),
        "data_version": bn.DATA_VERSION,
        "paper": PAPER,
        "rules": [
            "Domain: every vehicle road inside the city from the stage 1 road graph (zones open) plus the candidate links of stage 1; road pieces leaving the boundary only where they belong to a candidate link.",
            "Tubes are split where a road enters or leaves a counted zone, so the strike removes only road inside zones.",
            f"Phase 1: {ns.before} steps with the zones open (every metre counts once in L).",
            f"Strike: every tube in a counted zone that is not part of a candidate link of stage 1 dies (D = 0). Candidate links stay, with each metre inside a zone counted {ns.light:g} times in L, as in the build. Every other tube thinner than D = {REVIVE:g} gets back that conductance, so the network can grow on roads it had left; without it, tubes that died in phase 1 could not carry flow again.",
            f"Phase 2: {ns.after} steps.",
            "Model, food sources, parameters and measures as in the build (network/growth/meta.json). Before: mean D over the last tenth of phase 1; after: mean D over the last tenth of the run.",
            "Crossings: connected runs of kept tubes through a zone, classified with kind_of of stage 1 (from the candidate link where the run follows one, else from the run itself).",
        ],
        "inputs": {"roads": {"file": str(bn.ROADS.relative_to(ROOT)), "call_id": bn.CALLS["roads"]},
                   "grid_100m": {"file": str(bn.GRID100.relative_to(ROOT)), "call_id": bn.CALLS["grid_100m"]},
                   "grid_50m": {"file": str(bn.GRID50.relative_to(ROOT)), "call_id": bn.CALLS["grid_50m"]},
                   "waterways": {"file": str(bn.WATERWAYS.relative_to(ROOT)), "call_id": bn.CALLS["waterways"]},
                   "districts": {"file": ns.districts, "sha256": sha256(dpath), "call_ids": districts_calls(dpath)},
                   "stage1": {"dir": ns.stage1, "crossings": m1.get("crossings", {}).get("by_kind")}},
        "graph": {"nodes": len(model["nodes"]), "tubes": m, "blocked_tubes": len(blocked),
                  "food_nodes": sum(1 for f in model["food"] if f["node"] is not None),
                  "start_district": start_district, "exploration_frames": EXPLORE_FRAMES},
        "params": params,
        "measures": {"before": before, "after": after},
        "comparison": comparison,
        "final": {"network": f"{rel}/final.geojson", "crossings": "measures.after.crossings"},
        "run": {"seconds": res["seconds"], "stats": res["stats"], "frames": frames_doc["n_frames"],
                "food_cut_off": res["food_cut_off"]},
    }
    bn.write_json(out / "meta.json", meta, indent=1)
    log(f"wrote {out}: {json.dumps(comparison)}")


def write_fragment(ns, meta):
    """Register fragment, schema v1 of data/numbers.d (area growth)."""
    g, s1, mst = meta["measures"]["grown"], meta["measures"].get("stage1"), meta["measures"]["mst"]
    # the canonical place of the housing plan; the run may have read a copy taken from a branch (git, sha256 in meta)
    inputs = [meta["inputs"][k]["file"] for k in ("roads", "grid_100m", "grid_50m", "waterways")] + ["plan/districts.geojson"]
    call_ids = [meta["inputs"][k]["call_id"] for k in ("roads", "grid_100m", "grid_50m", "waterways")]
    call_ids += [c for c in meta["inputs"]["districts"].get("call_ids", []) if c not in call_ids]
    cmd = f"uv run python {ENTRY} build" + (f" --stage1 {ns.stage1}" if ns.stage1 != "network" else "") + " (from backend/)"
    plan_note = (f" Districts: housing plan file with sha256 {meta['inputs']['districts']['sha256'][:12]}"
                 + (f" ({meta['inputs']['districts']['git']})." if meta["inputs"]["districts"].get("git") else "."))

    def e(nid, path, unit, text, step, value=None, scale=None, rnd=None, src_meta=None,
          output="network/growth/meta.json", command=None):
        cur = src_meta or meta
        for part in path.split("."):
            cur = cur[part]
        src = {"kind": "script", "script": GEOM_SCRIPT, "command": command or cmd, "inputs": inputs,
               "call_ids": call_ids, "step": step + plan_note, "output": output, "path": path}
        if scale is not None:
            src["scale"] = scale
        if rnd is not None:
            src["round"] = rnd
        val = cur if value is None else value
        return {"id": f"valencia.growth.{nid}", "value": val, "unit": unit, "text": text, "source": src}

    nums = [
        e("grown.length_km", "measures.grown.length_km", "km",
          "Length of the network grown by the adaptive model of Tero et al. 2010 on Valencia's safe roads.",
          "Sum of the lengths of the tubes whose mean conductance D over the last tenth of the run is at least 1e-4 of the largest."),
        e("grown.tubes.count", "measures.grown.tubes", "count",
          "Road chains between junctions that the grown network keeps.", "Count of tubes in the grown network."),
        e("grown.crossings.count", "measures.grown.crossings", "count",
          "Places where the grown network passes through a counted zone.",
          "Connected runs of kept tubes with zone length above 0, split where a kept safe tube or a district joins."),
        e("grown.regional_links.count", "measures.grown.regional_links", "count",
          "Places where the grown network leaves the city boundary on roads outside every zone.",
          "Connected runs of kept tubes outside the boundary with no zone length."),
        e("grown.zone_road_km", "measures.grown.zone_km", "km",
          "Length of road inside counted zones that the grown network uses and that would need hardening.",
          "Sum over the kept tubes of their length inside counted zones, from the cell-by-cell zone reading of stage 1."),
        e("grown.residents_connected_pct", "measures.grown.residents_connected_share_of_city", "%",
          "Share of Valencia's residents in the submitted plan whose district hangs on the main part of the grown network.",
          "Residents of districts whose anchor lies in the part of the grown network with most residents, over 860,025, times 100.",
          value=round(100 * g["residents_connected_share_of_city"], 2), scale=100, rnd=2),
        e("grown.fault_tolerance_pct", "measures.grown.fault_tolerance_links", "%",
          "Share of single tube failures after which all districts of the grown network stay connected.",
          "1 minus the share of tubes in the main part that are bridges with districts on both sides, times 100.",
          value=round(100 * g["fault_tolerance_links"], 1), scale=100, rnd=1),
        e("grown.fault_tolerance_residents_pct", "measures.grown.fault_tolerance_residents", "%",
          "Mean share of connected residents that stay connected when one tube of the grown network fails.",
          "Mean over all tubes of the main part of the residents still on the larger side after removing that tube, over the connected residents, times 100.",
          value=round(100 * g["fault_tolerance_residents"], 2), scale=100, rnd=2),
        e("grown.cost_tl_mst", "measures.grown.cost_tl_mst", "ratio",
          "Length of the grown network over the length of the cheapest tree that joins all districts on the same roads (TL_MST in Tero et al. 2010).",
          "Main part length of the grown network divided by the length of the minimum spanning tree of the district anchors over road distances, laid on the roads."),
        e("grown.trip_mean_m", "measures.grown.trip_mean_m_weighted", "m",
          "Mean trip length between districts on the grown network, weighted by the residents of both districts.",
          "Shortest paths between all pairs of district anchors on the grown network, mean weighted by the product of residents."),
    ]
    for kind, k in sorted(g["crossings_by_kind"].items(), key=lambda kv: str(kv[0])):
        if kind and kind != "outside":
            nums.append(e(f"grown.crossings_{kind}.count", f"measures.grown.crossings_by_kind.{kind}", "count",
                          f"Crossings of the grown network of kind {kind}.",
                          "Crossings classified by the candidate link of stage 1 they follow (kind_of in twin_api.safe_network)."))
    if s1:
        nums += [
            e("shortest_paths.length_km", "measures.stage1.length_km", "km",
              "Length of the stage 1 network (shortest safe paths) on the same tube graph and districts.",
              "Tubes whose every road piece lies on network/edges.geojson of stage 1, summed."),
            e("shortest_paths.fault_tolerance_pct", "measures.stage1.fault_tolerance_links", "%",
              "Share of single tube failures after which all districts of the stage 1 network stay connected.",
              "As for the grown network, on the stage 1 tubes.", value=round(100 * s1["fault_tolerance_links"], 1),
              scale=100, rnd=1),
            e("shortest_paths.fault_tolerance_residents_pct", "measures.stage1.fault_tolerance_residents", "%",
              "Mean share of connected residents that stay connected when one tube of the stage 1 network fails.",
              "As for the grown network, on the stage 1 tubes.", value=round(100 * s1["fault_tolerance_residents"], 2),
              scale=100, rnd=2),
            e("shortest_paths.cost_tl_mst", "measures.stage1.cost_tl_mst", "ratio",
              "Length of the stage 1 network over the length of the cheapest tree on the same roads.",
              "As for the grown network, on the stage 1 tubes."),
        ]
    if s1:
        nums += [
            e("shortest_paths.trip_mean_m", "measures.stage1.trip_mean_m_weighted", "m",
              "Mean trip length between districts on the stage 1 network, weighted by the residents of both districts.",
              "As for the grown network, on the stage 1 tubes."),
            e("grown.on_shortest_paths_pct", "measures.grown.on_stage1_share", "%",
              "Share of the grown network's length that lies on the stage 1 network.",
              "Length of the tubes in both networks over the length of the grown network, times 100.",
              value=round(100 * g["on_stage1_share"], 1), scale=100, rnd=1),
            {"id": "valencia.growth.grown.length_share_of_shortest_paths_pct", "unit": "%",
             "text": "Length of the grown network as a share of the length of the stage 1 network on the same districts.",
             "value": round(100 * g["length_km"] / s1["length_km"], 1),
             "source": {"kind": "calc", "expr": "100 * grown / stage1", "round": 1,
                        "inputs": {"grown": "valencia.growth.grown.length_km",
                                   "stage1": "valencia.growth.shortest_paths.length_km"}}},
        ]
    nums.append(e("mst.length_km", "measures.mst.length_km", "km",
                  "Length of the cheapest tree that joins all districts on Valencia's safe roads and candidate crossings.",
                  "Minimum spanning tree of the district anchors over shortest road distances in the model domain, laid on the roads as the union of its paths."))
    spath = ROOT / "network/growth/strike/meta.json"
    if spath.exists():
        sm = json.load(open(spath, encoding="utf-8"))
        so = "network/growth/strike/meta.json"
        sc = f"uv run python {ENTRY} strike (from backend/)"

        def se(nid, path, unit, text, step, **kw):
            return e(nid, path, unit, text, step, src_meta=sm, output=so, command=sc, **kw)

        nums += [
            se("strike_before.length_km", "measures.before.length_km", "km",
               "Length of the network grown on all of Valencia's roads with the hazard zones open, before the worst case strikes.",
               "Tubes with a mean D over the last tenth of phase 1 of at least 1e-4 of the largest, summed."),
            se("strike_before.zone_road_km", "measures.before.zone_km", "km",
               "Road inside counted zones that the network uses before the worst case strikes.",
               "Sum over the kept tubes of their length inside counted zones."),
            se("strike_before.crossings.count", "measures.before.crossings", "count",
               "Places where the network passes through a counted zone before the worst case strikes.",
               "Connected runs of kept tubes through a zone, split where a kept safe tube or a district joins."),
            se("strike_before.crossings_river.count", "comparison.river_before", "count",
               "Places where the network passes through the river flood zone before the worst case strikes.",
               "Crossings of kind old_riverbed, river_channel, river_shallow or river_plain (kind_of of stage 1)."),
            se("strike_after.length_km", "measures.after.length_km", "km",
               "Length of the network after the worst case struck and the network grew on.",
               "Tubes with a mean D over the last tenth of the run of at least 1e-4 of the largest, summed."),
            se("strike_after.crossings.count", "measures.after.crossings", "count",
               "Places where the reorganised network passes through a counted zone after the worst case struck.",
               "As before the strike, on the network at the end of the run."),
            se("strike_after.crossings_old_riverbed.count", "comparison.old_riverbed_after", "count",
               "Crossings of the old Turia riverbed in the reorganised network after the worst case struck.",
               "Crossings of kind old_riverbed (kind_of of stage 1)."),
            se("strike_after.crossings_river.count", "comparison.river_after", "count",
               "Places where the reorganised network passes through the river flood zone after the worst case struck.",
               "Crossings of kind old_riverbed, river_channel, river_shallow or river_plain."),
            se("strike_after.residents_connected_pct", "measures.after.residents_connected_share_of_city", "%",
               "Share of Valencia's residents in the submitted plan whose district hangs on the reorganised network.",
               "Residents of districts in the main part of the network after the strike over 860,025, times 100.",
               value=round(100 * sm["measures"]["after"]["residents_connected_share_of_city"], 2), scale=100, rnd=2),
        ]
        if sm["measures"]["after"].get("on_grown_share") is not None:
            nums.append(se("strike_after.on_grown_pct", "measures.after.on_grown_share", "%",
                           "Share of the reorganised network's length that lies on the network grown on safe roads from the start.",
                           "Length of the tubes on network/growth/final.geojson over the length of the reorganised network, times 100.",
                           value=round(100 * sm["measures"]["after"]["on_grown_share"], 1), scale=100, rnd=1))
    frag = {"area": "growth", "numbers": nums}
    path = Path(ns.fragment)
    path = path if path.is_absolute() else ROOT / path
    bn.write_json(path, frag, indent=1)


SWEEP = [(0.2, 1.8), (0.5, 1.8), (1.0, 1.8), (2.0, 1.8), (4.0, 1.8), (7.19, 1.8), (0.2, 1.15)]


def _sweep_one(args):
    model, I0, gamma, steps, pairs, seed, alive_rel, light = args
    res = run_model(model, I0=I0, gamma=gamma, steps=steps, pairs=pairs, seed=seed, n_frames=2, quiet=True,
                    light=light)
    D = res["D_tail"]
    dmax = max(D)
    keep = {j for j, d in enumerate(D) if d >= alive_rel * dmax}
    meas = network_measures(model, keep)
    cross = meas.pop("crossing_list")
    meas["crossing_candidates"] = sorted(c["candidate"] for c in cross if c["candidate"])
    return {"I0": I0, "gamma": gamma, "light": light, "seconds": res["seconds"], **meas}


def svg_scatter(path, rows, title):
    """Two panels as Fig. 3A and 3B of the paper: cost against transport and
    against fault tolerance."""
    W, H, pad = 980, 430, 60
    pw = (W - 3 * pad) / 2
    ph = H - 2 * pad - 20
    xs = [r["x"] for r in rows]
    x0, x1 = 0.9, max(xs) * 1.08
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">',
           f'<rect width="{W}" height="{H}" fill="#ffffff"/>',
           f'<text x="{pad}" y="28" font-family="Helvetica,Arial" font-size="15" fill="#222">{title}</text>']
    for k, (key, label, y0, y1) in enumerate((("md", "Transport MD_MST (lower is better)", 0.4, 1.05),
                                              ("ft", "Fault tolerance FT (share of single failures)", 0.0, 1.0))):
        ox, oy = pad + k * (pw + pad), pad + 10
        out.append(f'<rect x="{ox}" y="{oy}" width="{pw}" height="{ph}" fill="none" stroke="#999"/>')
        out.append(f'<text x="{ox}" y="{oy - 8}" font-family="Helvetica,Arial" font-size="12" fill="#333">{label}</text>')
        out.append(f'<text x="{ox + pw / 2}" y="{oy + ph + 34}" text-anchor="middle" font-family="Helvetica,Arial" font-size="12" fill="#333">Cost TL_MST (length over the length of the minimum spanning tree)</text>')
        for t in range(5):
            xv = x0 + (x1 - x0) * t / 4
            yv = y0 + (y1 - y0) * t / 4
            out.append(f'<text x="{ox + pw * t / 4}" y="{oy + ph + 16}" text-anchor="middle" font-family="Helvetica,Arial" font-size="10" fill="#555">{xv:.2f}</text>')
            out.append(f'<text x="{ox - 6}" y="{oy + ph - ph * t / 4 + 4}" text-anchor="end" font-family="Helvetica,Arial" font-size="10" fill="#555">{yv:.2f}</text>')
        placed = []
        for r in rows:
            y = r[key]
            if y is None:
                continue
            px = ox + pw * (r["x"] - x0) / (x1 - x0)
            py = oy + ph - ph * (y - y0) / (y1 - y0)
            ly = py - 6
            while any(abs(ly - q) < 12 and abs(px - qx) < 60 for qx, q in placed):
                ly += 12
            placed.append((px, ly))
            out.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="5" fill="{r["color"]}" fill-opacity="0.85"/>')
            out.append(f'<text x="{px + 7:.1f}" y="{ly:.1f}" font-family="Helvetica,Arial" font-size="10" fill="#333">{r["label"]}</text>')
    out.append("</svg>")
    Path(path).write_text("\n".join(out), encoding="utf-8")


def sweep_rows(doc):
    ref, runs, stage1 = doc["mst"], doc["runs"], doc.get("stage1")
    rows = [{"x": r["cost_tl_mst"], "md": r["transport_md_mst"], "ft": r["fault_tolerance_links"],
             "label": f"I0 {r['I0']:g}" + (f", g {r['gamma']:g}" if r["gamma"] != 1.8 else ""),
             "color": "#d62728"} for r in runs]
    rows.append({"x": 1.0, "md": 1.0, "ft": ref["fault_tolerance_links"], "label": "MST", "color": "#555"})
    if stage1:
        rows.append({"x": stage1["cost_tl_mst"], "md": stage1["transport_md_mst"],
                     "ft": stage1["fault_tolerance_links"], "label": "stage 1", "color": "#1f77b4"})
    return rows


SWEEP_TITLE = "Valencia: cost, transport and fault tolerance of the grown networks (as Fig. 3 of Tero et al. 2010)"


def cmd_sweep(ns):
    from multiprocessing import Pool
    out = Path(ns.out)
    out = out if out.is_absolute() else ROOT / out
    if ns.replot:
        doc = json.load(open(out / "sweep.json", encoding="utf-8"))
        svg_scatter(out / "sweep.svg", sweep_rows(doc), SWEEP_TITLE)
        log(f"wrote {out / 'sweep.svg'}")
        return
    dpath = Path(ns.districts)
    dpath = dpath if dpath.is_absolute() else ROOT / dpath
    model = prepare(dpath, None)
    m = len(model["edges"])
    ref = network_measures(model, mst_reference(model, set(range(m))))
    ref.pop("crossing_list")
    stage1 = None
    if ns.stage1:
        s1dir = Path(ns.stage1)
        s1dir = s1dir if s1dir.is_absolute() else ROOT / s1dir
        keep1, _ = tubes_on(model, json.load(open(s1dir / "edges.geojson", encoding="utf-8"))["features"])
        stage1 = network_measures(model, keep1)
        stage1.pop("crossing_list")
    jobs = [(model, I0, g, ns.steps, ns.pairs, ns.seed, ns.alive, ns.light) for I0, g in SWEEP]
    log(f"sweep: {len(jobs)} runs on {min(len(jobs), ns.workers)} processes")
    with Pool(min(len(jobs), ns.workers)) as pool:
        runs = pool.map(_sweep_one, jobs)
    for x in runs + [ref] + ([stage1] if stage1 else []):
        x["cost_tl_mst"] = round(x["length_main_km"] / ref["length_main_km"], 3)
        x["transport_md_mst"] = round(x["trip_mean_m"] / ref["trip_mean_m"], 3)
        x["benefit_cost_alpha"] = round(x["fault_tolerance_links"] / x["cost_tl_mst"], 3)
    doc = {"name": "valencia_living_city_growth_sweep", "paper": PAPER,
           "generated_by": f"uv run python {ENTRY} sweep " + " ".join(sys.argv[2:]),
           "note": "Runs of the model for the I0 range of Fig. 3 (gamma 1.8) and the Tokyo-like values (I0 0.2, gamma 1.15); same tube graph, districts and seed as the build.",
           "params": {"steps": ns.steps, "pairs": ns.pairs, "seed": ns.seed, "dt": 0.1, "alive_rel": ns.alive,
                      "districts": ns.districts, "districts_git": ns.districts_git, "districts_sha256": sha256(dpath)},
           "runs": runs, "mst": ref, "stage1": stage1}
    bn.write_json(out / "sweep.json", doc, indent=1)
    svg_scatter(out / "sweep.svg", sweep_rows(doc), SWEEP_TITLE)
    log(f"wrote {out / 'sweep.json'}")


def cmd_fragment(ns):
    """Write the register fragment again from network/growth/meta.json, without a model run."""
    meta = json.load(open(ROOT / "network/growth/meta.json", encoding="utf-8"))
    write_fragment(ns, meta)
    log(f"wrote {ns.fragment}")


def cmd_test(ns):
    model = json.load(open(ns.graph, encoding="utf-8"))
    res = run_model(model, I0=ns.I0, gamma=ns.gamma, dt=ns.dt, steps=ns.steps, pairs=ns.pairs,
                    seed=ns.seed, n_frames=ns.frames)
    with open(ns.out, "w", encoding="utf-8") as fh:
        json.dump({"params": vars(ns), "frames": [{"step": f["step"], "t": f["t"],
                   "D": [round(v, 6) for v in f["D"]]} for f in res["frames"]],
                   "stats": res["stats"]}, fh, separators=(",", ":"))
    log(f"wrote {ns.out}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare", help="build the tube graph from roads, zones and districts")
    p.add_argument("--districts", default="plan/districts.geojson")
    p.add_argument("--bbox", default=None, help="W,S,E,N: test on a cutout")
    p.add_argument("--out", default="network/growth/graph.json")
    p.add_argument("--bench", action="store_true")
    p = sub.add_parser("test", help="run the model on a prepared graph")
    p.add_argument("--graph", default="network/growth/graph.json")
    p.add_argument("--out", required=True)
    p.add_argument("--I0", type=float, default=2.0)
    p.add_argument("--gamma", type=float, default=1.8)
    p.add_argument("--dt", type=float, default=0.1)
    p.add_argument("--steps", type=int, default=400)
    p.add_argument("--pairs", type=int, default=64)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--frames", type=int, default=60)
    p = sub.add_parser("build", help="tube graph, model run, measures and all output files")
    p.add_argument("--districts", default="plan/districts.geojson")
    p.add_argument("--districts-git", default=None, help="git ref the districts file was taken from")
    p.add_argument("--stage1", default="network", help="folder with the stage 1 network for the comparison")
    p.add_argument("--out", default="network/growth")
    p.add_argument("--fragment", default="data/numbers.d/growth.json")
    p.add_argument("--I0", type=float, default=2.0)
    p.add_argument("--gamma", type=float, default=1.8)
    p.add_argument("--dt", type=float, default=0.1)
    p.add_argument("--steps", type=int, default=500)
    p.add_argument("--pairs", type=int, default=64)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--frames", type=int, default=60)
    p.add_argument("--alive", type=float, default=ALIVE_REL)
    p.add_argument("--light", type=float, default=LIGHT)
    p = sub.add_parser("sweep", help="model runs for the I0 range of Fig. 3, measures only")
    p.add_argument("--districts", default="plan/districts.geojson")
    p.add_argument("--districts-git", default=None)
    p.add_argument("--stage1", default="network")
    p.add_argument("--out", default="network/growth")
    p.add_argument("--steps", type=int, default=500)
    p.add_argument("--pairs", type=int, default=64)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--alive", type=float, default=ALIVE_REL)
    p.add_argument("--light", type=float, default=LIGHT)
    p.add_argument("--workers", type=int, default=7)
    p.add_argument("--replot", action="store_true", help="only redraw sweep.svg from sweep.json")
    p = sub.add_parser("strike", help="worst-case scenario: grow on all roads, strike, grow on")
    p.add_argument("--districts", default="plan/districts.geojson")
    p.add_argument("--stage1", default="network")
    p.add_argument("--out", default="network/growth/strike")
    p.add_argument("--I0", type=float, default=2.0)
    p.add_argument("--gamma", type=float, default=1.8)
    p.add_argument("--dt", type=float, default=0.1)
    p.add_argument("--before", type=int, default=300)
    p.add_argument("--after", type=int, default=300)
    p.add_argument("--pairs", type=int, default=64)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--frames", type=int, default=60)
    p.add_argument("--alive", type=float, default=ALIVE_REL)
    p.add_argument("--light", type=float, default=LIGHT)
    p = sub.add_parser("fragment", help="write data/numbers.d/growth.json again from network/growth/meta.json")
    p.add_argument("--stage1", default="network")
    p.add_argument("--fragment", default="data/numbers.d/growth.json")
    ns = ap.parse_args()
    if ns.cmd == "prepare":
        cmd_prepare(ns)
    elif ns.cmd == "test":
        cmd_test(ns)
    elif ns.cmd == "build":
        cmd_build(ns)
    elif ns.cmd == "sweep":
        cmd_sweep(ns)
    elif ns.cmd == "fragment":
        cmd_fragment(ns)
    elif ns.cmd == "strike":
        cmd_strike(ns)
    return 0


if __name__ == "__main__":
    sys.exit(main())
