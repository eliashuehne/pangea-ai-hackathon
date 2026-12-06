#!/usr/bin/env python3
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

  1. Domain: the road graph of stage 1 (scripts/build_network.py: vehicle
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

Usage:
  python3 -I scripts/grow_network.py prepare [--districts PATH] [--bbox W,S,E,N]
  python3 -I scripts/grow_network.py run [--I0 2 --gamma 1.8 ...]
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

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import build_network as bn  # noqa: E402  stage 1: same graph, zones, districts, candidate links

OUT = ROOT / "network" / "growth"
PAPER = ("Tero et al. 2010, Rules for biologically inspired adaptive network design, "
         "Science 327:439-442, doi:10.1126/science.1177894")


def log(msg, t0=[time.time()]):
    print(f"[{time.time() - t0[0]:7.1f} s] {msg}", file=sys.stderr, flush=True)


def sha256(path):
    return bn.sha256(path)


# ---------------------------------------------------------------- prepare

def prepare(districts_path: Path, bbox=None):
    """Simplified tube graph for the model, from the stage 1 road graph."""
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
            "candidates": cand_out}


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


def run_model(model, I0=2.0, gamma=1.8, dt=0.1, steps=400, pairs=64, seed=1,
              jitter=0.05, thr=1e-9, n_frames=60, rebuild=0.9, on_frame=None):
    """Tero et al. 2010 on the tube graph. Returns D per tube at the frame
    times and the final state."""
    edges = model["edges"]
    m = len(edges)
    n_full = len(model["nodes"])
    eu = [e["u"] for e in edges]
    ev = [e["v"] for e in edges]
    L = [max(e["length_m"], 1.0) for e in edges]
    food = [(f["node"], f["residents"]) for f in model["food"] if f["node"] is not None]
    ground = food[0][0]
    rng = random.Random(seed)
    D = [1.0 + jitter * (2.0 * rng.random() - 1.0) for _ in range(m)]
    fnodes = [u for u, _ in food]
    cum, tot = [], 0.0
    for _, r in food:
        tot += r
        cum.append(tot)

    def draw():
        import bisect
        while True:
            s = fnodes[bisect.bisect_left(cum, rng.random() * tot)]
            t = fnodes[bisect.bisect_left(cum, rng.random() * tot)]
            if s != t:
                return s, t

    frame_steps = sorted({0} | {round(steps * (k / (n_frames - 1)) ** 2) for k in range(n_frames)})
    frames = []
    solver, n_active = None, None
    t_start = time.time()
    stats = []
    for step in range(steps + 1):
        if step in frame_steps:
            frames.append({"step": step, "t": round(step * dt, 4), "D": D[:]})
            if on_frame:
                on_frame(step, D)
        if step == steps:
            break
        active = [e for e in range(m) if D[e] > thr]
        if solver is None or len(active) < rebuild * n_active:
            solver = Eliminator(n_full, eu, ev, active, ground)
            n_active = len(active)
        act = solver.active
        c = [D[e] / L[e] for e in act]
        solver.factor(c)
        F = [0.0] * len(act)
        idx = solver.idx
        au, av = solver.au, solver.av
        for _ in range(pairs):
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
        if step % 10 == 0:
            alive = sum(1 for e in range(m) if D[e] > 1e-3)
            stats.append({"step": step, "active": len(act), "alive_1e-3": alive, "fill": solver.fill,
                          "s": round(time.time() - t_start, 1)})
            log(f"step {step}: {len(act)} tubes in the solve, {alive} with D > 1e-3, "
                f"fill {solver.fill}, {time.time() - t_start:.1f} s")
    return {"frames": frames, "D": D, "stats": stats}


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
    ns = ap.parse_args()
    if ns.cmd == "prepare":
        cmd_prepare(ns)
    elif ns.cmd == "test":
        cmd_test(ns)
    return 0


if __name__ == "__main__":
    sys.exit(main())
