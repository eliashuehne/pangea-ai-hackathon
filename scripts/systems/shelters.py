#!/usr/bin/env python3
"""Shelters and routes out for Valencia: existing large buildings on safe
ground, chosen so that every resident after the move reaches one within
500 m on foot, plus the shortest ways out of each zone onto safe ground.

Rules:
- Safe point: inside the city boundary (100 m grid 6b9539797ece4388 has a
  population value), river and coastal flood 0 on the 50 m grid
  b208de52e1b9ee72 (flood_river:in_zone, flood_coast; a missing value counts
  as unsafe) and liquefaction, landslide and wildfire in_zone 0 on the
  100 m grid. Flood is read at 50 m because the 100 m cells along the old
  and new Turia and the coast are only partly in the zone.
- Safe building: every grid cell touched by its bounding box, widened by
  30 m on each side (one coastal-flood pixel), is safe as above.
- Walking network: roads from export_features b0896891eb575025, all classes
  except motorway and trunk (no pedestrians there). An edge is kept only if
  every sample point (at most 25 m apart) is a safe point, so all walks
  stay on safe ground.
- Demand: residents after the move per 100 m cell (plan/districts.geojson,
  each district spread evenly over its area); a cell's residents start at
  the cell centre and walk in a straight line to the nearest network node.
- Candidates: per 100 m cell the largest safe building (footprint from the
  Overture polygon). A walk = straight line from the cell centre to the
  network + network path + straight line from the network node to the
  building centroid.
- Selection: greedy set cover, run in three passes so large buildings win:
  footprint >= 1,000 m2 first, then >= 250 m2, then any safe building. Each
  step takes the candidate that brings the most residents not yet within
  500 m inside 500 m (ties: the larger footprint).
- Capacity: ground-floor footprint / 4.5 m2 per person. Sphere Handbook 2018
  (4th ed.), Shelter and settlement standard 3 (Living space), key
  indicators, p. 253: minimum 3.5 m2 per person excluding cooking, bathing
  and sanitation; 4.5-5.5 m2 in cold climates or urban settings where
  internal cooking space and bathing and/or sanitation facilities are
  included. A building footprint includes its sanitation, so the urban
  figure 4.5 m2 is used; the 3.5 m2 variant is reported too. Upper floors
  count only in the separate all-floors figure (Overture num_floors where
  given, else 1). Walls and stairs are not deducted.
- Evaluation: every lived-in cell walks to its nearest shelter on the safe
  network. Cells beyond 500 m are written out as gap cells with their cause.
- Routes out: from every 100 m cell of each counted zone type that holds a
  road node, the shortest way along any road (motorway and trunk included:
  an evacuation may drive) to the nearest node of the safe walking network;
  the cell is represented by its node nearest the cell centre. The roads
  export ends at the city boundary, so zone areas whose roads only connect
  through neighbouring municipalities show as "without way out". Exit points
  are drawn where at least 20 zone nodes arrive (a display threshold).

Usage: python3 -I scripts/systems/shelters.py
Outputs: systems/shelters.geojson, data/numbers/shelters.json and the
"shelters" block of systems/shade_shelters.md
"""
from __future__ import annotations

import heapq
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(HERE))
from grid_stats import COMPARED, num, read_grid  # noqa: E402
from shade import (M_PER_DEG_LAT, M_PER_DEG_LON, plan_cells, plan_version,  # noqa: E402
                   seg_len_m, write_md_block)

RAW = ROOT / "data/raw"
GRID_A = RAW / "6b9539797ece4388_export-grid-population-built-surface-flo.tif"
GRID_50 = RAW / "b208de52e1b9ee72_export-grid-flood-coast-flood-river-elev.tif"
ROADS = RAW / "b0896891eb575025_export-features-roads.geojson"
BUILDINGS = RAW / "1c93ea29099c3ea4_export-features-buildings.geojson"
OUT_GEOJSON = ROOT / "systems/shelters.geojson"
OUT_NUMBERS = ROOT / "data/numbers/shelters.json"
SCRIPT = "scripts/systems/shelters.py"
CALL = {"grid_a": "6b9539797ece4388", "grid_50": "b208de52e1b9ee72",
        "roads": "b0896891eb575025", "buildings": "1c93ea29099c3ea4"}

REACH_M = 500.0
MARGIN_M = 30.0
STEP_M = 25.0
SNAP_M = 150.0
EXIT_MIN_NODES = 20  # display threshold for exit points: a choice
NO_WALK = {"motorway", "trunk"}
TIERS = (1000.0, 250.0, 0.0)
M2_PER_PERSON = 4.5
M2_PER_PERSON_MIN = 3.5
SOURCE_SPACE = ("Sphere Handbook 2018 (4th ed.), Shelter and settlement standard 3: "
                "Living space, key indicators, p. 253")


def poly_area_centroid(geom):
    """Area in m2 (outer rings minus holes) and area-weighted centroid."""
    polys = [geom["coordinates"]] if geom["type"] == "Polygon" else geom["coordinates"]
    lon0, lat0 = polys[0][0][0][:2]  # local origin keeps the cross products precise
    kx, ky = M_PER_DEG_LON * math.cos(math.radians(lat0)), M_PER_DEG_LAT
    A = cx = cy = 0.0
    for poly in polys:
        for k, ring in enumerate(poly):
            s = sx = sy = 0.0
            pts = [(p[0] - lon0, p[1] - lat0) for p in ring]
            for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
                c = x1 * y2 - x2 * y1
                s += c
                sx += (x1 + x2) * c
                sy += (y1 + y2) * c
            a = abs(s) / 2 if k == 0 else -abs(s) / 2  # outer adds, holes subtract
            if s:
                cx += a * sx / (3 * s)
                cy += a * sy / (3 * s)
            A += a
    if A == 0:
        return 0.0, lon0, lat0
    return A * kx * ky, lon0 + cx / A, lat0 + cy / A


def bbox(geom):
    polys = [geom["coordinates"]] if geom["type"] == "Polygon" else geom["coordinates"]
    xs = [p[0] for poly in polys for p in poly[0]]
    ys = [p[1] for poly in polys for p in poly[0]]
    return min(xs), min(ys), max(xs), max(ys)


def main() -> int:
    na, ba, meta = read_grid(str(GRID_A))
    n5, b5, m5 = read_grid(str(GRID_50))
    width, height = meta["width"], meta["height"]
    px, west, north = meta["pixel_deg"], meta["west"], meta["north"]
    A = {n: i for i, n in enumerate(na)}
    F = {n: i for i, n in enumerate(n5)}
    n_cells = width * height
    pop = ba[A["population"]]
    inside = [not math.isnan(v) for v in pop]
    counted = [h for h in COMPARED if h in A]
    flood_bands = {"flood_river:in_zone", "flood_coast"}
    other = [h for h in counted if h not in flood_bands]
    safe = [inside[i] and max((num(ba[A[h]][i]) for h in other), default=0.0) == 0
            for i in range(n_cells)]  # 100 m: boundary + zones other than flood
    fr50, fc50 = b5[F["flood_river:in_zone"]], b5[F["flood_coast"]]
    safe50 = [not (math.isnan(fr50[i]) or math.isnan(fc50[i])) and fr50[i] == 0 and fc50[i] == 0
              for i in range(m5["width"] * m5["height"])]  # 50 m: river and coastal flood
    lat_mid = math.radians(north - height * px / 2)
    kx, ky = M_PER_DEG_LON * math.cos(lat_mid), M_PER_DEG_LAT

    def cell_of(lon, lat):
        x, y = int((lon - west) / px), int((north - lat) / px)
        return y * width + x if 0 <= x < width and 0 <= y < height else None

    def safe_point(lon, lat):
        c = cell_of(lon, lat)
        if c is None or not safe[c]:
            return False
        p5 = m5["pixel_deg"]
        x, y = int((lon - m5["west"]) / p5), int((m5["north"] - lat) / p5)
        return 0 <= x < m5["width"] and 0 <= y < m5["height"] and safe50[y * m5["width"] + x]

    def centre(i):
        y, x = divmod(i, width)
        return west + (x + 0.5) * px, north - (y + 0.5) * px

    def box_safe(x0, y0, x1, y1):
        """True when every 100 m and 50 m cell touched by the lon/lat box is safe."""
        dx, dy = MARGIN_M / kx, MARGIN_M / ky
        x0, x1, y0, y1 = x0 - dx, x1 + dx, y0 - dy, y1 + dy
        for g, ok in ((meta, safe), (m5, safe50)):
            p, w, n, W, H = g["pixel_deg"], g["west"], g["north"], g["width"], g["height"]
            cx0, cx1 = int((x0 - w) / p), int((x1 - w) / p)
            cy0, cy1 = int((n - y1) / p), int((n - y0) / p)
            if cx0 < 0 or cy0 < 0 or cx1 >= W or cy1 >= H:
                return False
            for yy in range(cy0, cy1 + 1):
                for xx in range(cx0, cx1 + 1):
                    if not ok[yy * W + xx]:
                        return False
        return True

    # ------------------------------------------------ demand from the plan
    pv = plan_version()
    res = {i: r for i, r in plan_cells(meta).items() if r > 0}
    print(f"plan read: {pv['file']} name={pv['name']} plan={pv['plan']} "
          f"districts={pv['districts']} residents={pv['residents']} sha256={pv['sha256'][:12]}")
    pop_total = sum(res.values())

    # ------------------------------------------------ walking network on safe ground
    node_id, coords = {}, []
    adj = defaultdict(list)

    def nid(lon, lat):
        k = (round(lon, 7), round(lat, 7))
        if k not in node_id:
            node_id[k] = len(coords)
            coords.append(k)
        return node_id[k]

    adj_all = defaultdict(list)  # every road edge, any class, safe or not: for the routes out
    edges_kept = edges_cut = 0
    for f in json.loads(ROADS.read_text())["features"]:
        walkable = (f.get("properties") or {}).get("class") not in NO_WALK
        cs = f["geometry"]["coordinates"]
        for (lon1, lat1, *_), (lon2, lat2, *_) in zip(cs, cs[1:]):
            d = seg_len_m(lon1, lat1, lon2, lat2)
            a, b = nid(lon1, lat1), nid(lon2, lat2)
            if a == b:
                continue
            adj_all[a].append((b, d))
            adj_all[b].append((a, d))
            if not walkable:
                continue
            n = max(1, math.ceil(d / STEP_M))
            if not all(safe_point(lon1 + (lon2 - lon1) * k / n, lat1 + (lat2 - lat1) * k / n)
                       for k in range(n + 1)):
                edges_cut += 1
                continue
            adj[a].append((b, d))
            adj[b].append((a, d))
            edges_kept += 1
    bucket = defaultdict(list)
    for n in adj:
        c = cell_of(*coords[n])
        if c is not None:
            bucket[c].append(n)
    comp = {}
    for s0 in adj:  # connected parts of the safe network
        if s0 in comp:
            continue
        comp[s0], stack = s0, [s0]
        while stack:
            u = stack.pop()
            for v, _ in adj[u]:
                if v not in comp:
                    comp[v] = s0
                    stack.append(v)

    def line_safe(lon1, lat1, lon2, lat2):
        n = max(1, math.ceil(seg_len_m(lon1, lat1, lon2, lat2) / STEP_M))
        return all(safe_point(lon1 + (lon2 - lon1) * k / n, lat1 + (lat2 - lat1) * k / n)
                   for k in range(n + 1))

    def attach(lon, lat):
        """Links from a point to the network: the nearest node of every
        network part within SNAP_M whose straight link stays on safe points;
        if there is none, the nearest node within 3 cell rings at any
        distance (also on safe points)."""
        c = cell_of(lon, lat)
        if c is None:
            return []
        y, x = divmod(c, width)
        near, best = {}, None
        for yy in range(y - 3, y + 4):
            for xx in range(x - 3, x + 4):
                if not (0 <= yy < height and 0 <= xx < width):
                    continue
                for n in bucket.get(yy * width + xx, ()):
                    d = seg_len_m(lon, lat, *coords[n])
                    if d <= SNAP_M and d < near.get(comp[n], (None, math.inf))[1]:
                        near[comp[n]] = (n, d)
                    if best is None or d < best[1]:
                        best = (n, d)
        links = [(n, d) for n, d in near.values() if line_safe(lon, lat, *coords[n])]
        if not links and best is not None and line_safe(lon, lat, *coords[best[0]]):
            links = [best]
        return links

    demand_links, at_node = {}, defaultdict(list)
    for i in res:
        demand_links[i] = attach(*centre(i))
        for n, d in demand_links[i]:
            at_node[n].append((i, d))

    # ------------------------------------------------ candidate buildings
    best_in_cell = {}
    n_buildings = n_safe_buildings = 0
    for f in json.loads(BUILDINGS.read_text())["features"]:
        n_buildings += 1
        g = f["geometry"]
        if g["type"] not in ("Polygon", "MultiPolygon"):
            continue
        if not box_safe(*bbox(g)):
            continue
        n_safe_buildings += 1
        area, lon, lat = poly_area_centroid(g)
        c = cell_of(lon, lat)
        if c is None:
            continue
        p = f.get("properties") or {}
        if c not in best_in_cell or area > best_in_cell[c]["footprint"]:
            best_in_cell[c] = {"id": str(p.get("id") or f.get("id")), "footprint": area,
                               "lon": lon, "lat": lat, "floors": p.get("num_floors"),
                               "height_m": p.get("height_m"), "geometry": g}
    cands = list(best_in_cell.values())
    for c in cands:
        c["links"] = attach(c["lon"], c["lat"])

    # coverage of each candidate: bounded Dijkstra on the safe network
    def reach(cand, limit=REACH_M):
        out, dist, heap = {}, {}, []
        for n, d in cand["links"]:
            if d <= limit and d < dist.get(n, math.inf):
                dist[n] = d
                heap.append((d, n))
        heapq.heapify(heap)
        while heap:
            d, u = heapq.heappop(heap)
            if d > dist.get(u, math.inf):
                continue
            for i, sd in at_node.get(u, ()):
                w = d + sd
                if w <= limit and w < out.get(i, math.inf):
                    out[i] = w
            for v, l in adj[u]:
                nd = d + l
                if nd <= limit and nd < dist.get(v, math.inf):
                    dist[v] = nd
                    heapq.heappush(heap, (nd, v))
        return out

    for c in cands:
        c["covers"] = reach(c)

    # ------------------------------------------------ greedy set cover in tiers
    covered, chosen = set(), []
    for tier, floor_m2 in enumerate(TIERS, 1):
        pool = [c for c in cands if c["footprint"] >= floor_m2 and "tier" not in c]
        heap = []
        for k, c in enumerate(pool):
            gain = sum(res[i] for i in c["covers"] if i not in covered)
            if gain > 0:
                heap.append((-gain, -c["footprint"], k))
        heapq.heapify(heap)
        while heap:
            g, fp, k = heapq.heappop(heap)
            c = pool[k]
            gain = sum(res[i] for i in c["covers"] if i not in covered)
            if gain <= 0:
                continue
            if gain < -g - 1e-9:
                heapq.heappush(heap, (-gain, fp, k))
                continue
            c["tier"] = tier
            chosen.append(c)
            covered.update(c["covers"])

    # ------------------------------------------------ evaluation: nearest shelter on foot
    dist, label = {}, {}
    heap = []
    for k, c in enumerate(chosen):
        for n, d in c["links"]:
            if d < dist.get(n, math.inf):
                dist[n], label[n] = d, k
                heap.append((d, n))
    heapq.heapify(heap)
    while heap:
        d, u = heapq.heappop(heap)
        if d > dist[u]:
            continue
        for v, l in adj[u]:
            if d + l < dist.get(v, math.inf):
                dist[v], label[v] = d + l, label[u]
                heapq.heappush(heap, (d + l, v))

    walk, nearest, straight = {}, {}, {}
    for i in res:
        lon, lat = centre(i)
        straight[i] = min(seg_len_m(lon, lat, c["lon"], c["lat"]) for c in chosen)
        opts = [(dist[n] + d, label[n]) for n, d in demand_links[i] if n in dist]
        if opts:
            walk[i], nearest[i] = min(opts)
    assigned = defaultdict(float)
    far = defaultdict(float)
    for i, k in nearest.items():
        assigned[k] += res[i]
        far[k] = max(far[k], walk[i])

    within = sum(res[i] for i in res if walk.get(i, math.inf) <= REACH_M)
    no_network = [i for i in res if i not in walk]
    within_straight = sum(res[i] for i in res if straight[i] <= REACH_M)
    longest_cell = max(walk, key=walk.get)
    longest = walk[longest_cell]
    longest_straight_cell = max(straight, key=straight.get)
    longest_straight = straight[longest_straight_cell]
    mean_walk = sum(walk[i] * res[i] for i in walk) / sum(res[i] for i in walk)
    gap_cells = [i for i in res if walk.get(i, math.inf) > REACH_M]
    gap_res = sum(res[i] for i in gap_cells)
    no_route_res = sum(res[i] for i in no_network)

    def gap_cause(i):
        lon, lat = centre(i)
        if not demand_links[i]:
            return "no street on safe ground within reach of the cell"
        if not any(seg_len_m(lon, lat, c["lon"], c["lat"]) <= REACH_M for c in cands):
            return "no building on safe ground within 500 m"
        if i in walk:
            return "nearest shelter more than 500 m away on safe streets"
        return "safe streets here do not lead to any building on safe ground"

    # ------------------------------------------------ routes out of each zone type
    # Every node of the road network (all classes, motorway and trunk too: an
    # evacuation may drive) inside a zone cell takes the shortest way along
    # any road to the nearest node of the safe walking network; from there the
    # safe network leads to a shelter. A zone cell is represented by its node
    # nearest to the cell centre among the nodes that have a way out; a cell
    # where no node has one counts as "without way out".
    esc, parent = {}, {}
    heap = [(0.0, n) for n in adj]
    for n in adj:
        esc[n], parent[n] = 0.0, None
    heapq.heapify(heap)
    while heap:
        d, u = heapq.heappop(heap)
        if d > esc[u]:
            continue
        for v, l in adj_all[u]:
            if d + l < esc.get(v, math.inf):
                esc[v], parent[v] = d + l, u
                heapq.heappush(heap, (d + l, v))

    def root(n):
        while parent.get(n) is not None:
            n = parent[n]
        return n

    zone_bands = {"flood_river": "flood_river:in_zone", "flood_coast": "flood_coast",
                  "liquefaction": "liquefaction:in_zone", "landslide": "landslide:in_zone",
                  "wildfire": "wildfire:in_zone"}
    routes, exits = {}, defaultdict(lambda: defaultdict(int))
    nodes_in_cell = defaultdict(list)
    for n in adj_all:
        c = cell_of(*coords[n])
        if c is not None and inside[c]:
            nodes_in_cell[c].append(n)
    for zname, band in zone_bands.items():
        zb = ba[A[band]] if band in A else None
        zcells = [c for c in nodes_in_cell if zb is not None and num(zb[c]) > 0]
        way_out, tree_edges = {}, set()
        for c in zcells:
            lon_c, lat_c = centre(c)
            ok = [n for n in nodes_in_cell[c] if n in esc]
            way_out[c] = esc[min(ok, key=lambda n: seg_len_m(lon_c, lat_c, *coords[n]))] if ok else math.inf
            for n in nodes_in_cell[c]:
                if n not in esc:
                    continue
                exits[root(n)][zname] += 1
                u = n
                while parent.get(u) is not None and (u, parent[u]) not in tree_edges:
                    tree_edges.add((u, parent[u]))
                    u = parent[u]
        finite = [w for w in way_out.values() if w < math.inf]
        stuck = len(way_out) - len(finite)
        # chain the tree edges into polylines: start at nodes nobody walks through
        has_child = {p for _, p in tree_edges}
        nxt = dict(tree_edges)
        lines, done = [], set()
        for start in [u for u, _ in tree_edges if u not in has_child] + [u for u, _ in tree_edges]:
            if start in done or start not in nxt:
                continue
            line, u = [coords[start]], start
            while u in nxt and u not in done:
                done.add(u)
                u = nxt[u]
                line.append(coords[u])
            if len(line) >= 2:
                lines.append(line)
        routes[zname] = {
            "cells": len(zcells), "cells_out_within_500m": sum(1 for w in finite if w <= REACH_M),
            "cells_without_way_out": stuck,
            "max_m": max(finite) if finite else None,
            "mean_m": sum(finite) / len(finite) if finite else None,
            "length_m": sum(seg_len_m(*coords[a], *coords[b]) for a, b in tree_edges),
            "lines": lines}

    # network parts with no way out: do they reach the city boundary?
    def at_edge(c):
        y, x = divmod(c, width)
        return any(not (0 <= y + dy < height and 0 <= x + dx < width) or not inside[(y + dy) * width + x + dx]
                   for dy in (-1, 0, 1) for dx in (-1, 0, 1))

    seen, stuck_parts = set(), []
    for n0 in adj_all:
        if n0 in esc or n0 in seen:
            continue
        part, stack = [n0], [n0]
        seen.add(n0)
        while stack:
            u = stack.pop()
            for v, _ in adj_all[u]:
                if v not in seen:
                    seen.add(v)
                    stack.append(v)
                    part.append(v)
        length = sum(l for u in part for _, l in adj_all[u]) / 2
        touches = any((c := cell_of(*coords[u])) is None or not inside[c] or at_edge(c) for u in part)
        stuck_parts.append((length, touches))
    long_parts = [t for length, t in stuck_parts if length >= 1000]

    # partial flood cells on the 100 m grid (why flood is read at 50 m)
    partial = {b: (sum(1 for i in range(n_cells) if inside[i] and num(ba[A[b]][i]) > 0),
                   sum(1 for i in range(n_cells) if inside[i] and 0 < num(ba[A[b]][i]) < 1))
               for b in ("flood_river:in_zone", "flood_coast")}

    # ------------------------------------------------ outputs
    feats = []
    for k, c in enumerate(chosen):
        sid = f"SR-{k + 1:03d}"
        floors = c["floors"] if isinstance(c["floors"], (int, float)) and c["floors"] > 0 else None
        fp = round(c["footprint"], 1)
        cap = math.floor(fp / M2_PER_PERSON)
        feats.append({"type": "Feature", "id": sid, "geometry": {
            "type": c["geometry"]["type"],
            "coordinates": json.loads(json.dumps(c["geometry"]["coordinates"]))},
            "properties": {
                "id": sid, "kind": "shelter", "building_id": c["id"], "selection_tier": c["tier"],
                "centroid_lon": round(c["lon"], 7), "centroid_lat": round(c["lat"], 7),
                "footprint_m2": fp,
                "floors": floors, "height_m": c["height_m"],
                "capacity_people": cap,
                "capacity_people_all_floors": math.floor(fp * (floors or 1) / M2_PER_PERSON),
                "residents_within_500m_walk": round(sum(res[i] for i in c["covers"])),
                "residents_nearest": round(assigned.get(k, 0.0)),
                "farthest_nearest_walk_m": round(far.get(k, 0.0)),
                "network_links": len(c["links"]),
                "zone_check": "within 30 m of the building: flood 0 on the 50 m grid, other counted zones 0 on the 100 m grid",
                "call_ids": [CALL["buildings"], CALL["grid_a"], CALL["grid_50"], CALL["roads"]],
                "verified": False}})
    for zname, r in routes.items():
        if not r["lines"]:
            continue
        rid = f"SR-OUT-{zname}"
        feats.append({"type": "Feature", "id": rid,
                      "geometry": {"type": "MultiLineString",
                                   "coordinates": [[[round(a, 7), round(b, 7)] for a, b in ln]
                                                   for ln in r["lines"]]},
                      "properties": {
                          "id": rid, "kind": "route_out", "zone": zname,
                          "zone_cells_with_roads": r["cells"],
                          "zone_cells_out_within_500m": r["cells_out_within_500m"],
                          "zone_cells_without_way_out": r["cells_without_way_out"],
                          "longest_way_out_m": round(r["max_m"]) if r["max_m"] is not None else None,
                          "mean_way_out_m": round(r["mean_m"]) if r["mean_m"] is not None else None,
                          "route_length_m": round(r["length_m"]),
                          "call_ids": [CALL["roads"], CALL["grid_a"], CALL["grid_50"]],
                          "verified": False}})
    main_exits = sorted(((n, zs) for n, zs in exits.items() if sum(zs.values()) >= EXIT_MIN_NODES),
                        key=lambda kv: -sum(kv[1].values()))
    for k, (n, zs) in enumerate(main_exits, 1):
        eid = f"SR-EXIT-{k:04d}"
        lon, lat = coords[n]
        feats.append({"type": "Feature", "id": eid,
                      "geometry": {"type": "Point", "coordinates": [lon, lat]},
                      "properties": {
                          "id": eid, "kind": "exit_point",
                          "zone_nodes_by_zone": dict(zs),
                          "walk_to_nearest_shelter_m": round(dist[n]) if n in dist else None,
                          "nearest_shelter": f"SR-{label[n] + 1:03d}" if n in label else None,
                          "call_ids": [CALL["roads"], CALL["grid_a"], CALL["grid_50"]],
                          "verified": False}})

    causes = defaultdict(float)
    for i in sorted(gap_cells, key=lambda i: -res[i]):
        y, x = divmod(i, width)
        l, t = west + x * px, north - y * px
        ring = [[round(a, 7), round(b, 7)] for a, b in
                ((l, t - px), (l + px, t - px), (l + px, t), (l, t), (l, t - px))]
        cause = gap_cause(i)
        causes[cause] += round(res[i], 1)
        gid = f"SR-GAP-{y:03d}-{x:03d}"
        feats.append({"type": "Feature", "id": gid,
                      "geometry": {"type": "Polygon", "coordinates": [ring]},
                      "properties": {
                          "id": gid, "kind": "gap_cell", "residents": round(res[i], 1),
                          "walk_to_nearest_m": round(walk[i]) if i in walk else None,
                          "straight_to_nearest_m": round(straight[i]),
                          "nearest_shelter": f"SR-{nearest[i] + 1:03d}" if i in nearest else None,
                          "cause": cause,
                          "call_ids": [CALL["grid_a"], CALL["grid_50"], CALL["roads"], CALL["buildings"]],
                          "verified": False}})
    OUT_GEOJSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_GEOJSON.write_text(json.dumps({
        "type": "FeatureCollection", "name": "valencia_shelters", "plan_read": pv,
        "script": SCRIPT,
        "rules": {"reach_m": REACH_M, "margin_m": MARGIN_M, "tiers_footprint_m2": list(TIERS),
                  "m2_per_person": M2_PER_PERSON, "source_space": SOURCE_SPACE,
                  "walk_network": "roads without motorway and trunk, edges only through safe points (flood at 50 m, other zones at 100 m)"},
        "features": feats}, ensure_ascii=False))

    sites = [f["properties"] for f in feats if f["properties"]["kind"] == "shelter"]
    cap = sum(p["capacity_people"] for p in sites)
    cap_min = sum(math.floor(p["footprint_m2"] / M2_PER_PERSON_MIN) for p in sites)
    gap_res = sum(f["properties"]["residents"] for f in feats if f["properties"]["kind"] == "gap_cell")
    cap_all = sum(p["capacity_people_all_floors"] for p in sites)
    tier_n = [sum(1 for c in chosen if c["tier"] == t) for t in (1, 2, 3)]
    plan_note = f"plan read: {pv['file']} ({pv['name']}, sha256 {pv['sha256'][:12]})"
    base = [CALL["buildings"], CALL["grid_a"], CALL["grid_50"], CALL["roads"]]
    N = []

    def add(id_, value, unit, what, call_ids, formula, note=""):
        N.append({"id": id_, "value": value, "unit": unit, "what": what, "call_ids": call_ids,
                  "script": SCRIPT, "formula": formula,
                  "note": (note + "; " if note else "") + plan_note})

    add("shelters.sites", len(chosen), "sites", "shelter sites (one existing building each)", base,
        "greedy set cover of lived-in 100 m cells within 500 m walk, passes by footprint >= 1000, >= 250, any m2")
    add("shelters.sites_tier1_1000m2", tier_n[0], "sites", "sites with footprint >= 1,000 m2", base, "count")
    add("shelters.sites_tier2_250m2", tier_n[1], "sites", "sites with footprint 250-1,000 m2 added in pass 2", base, "count")
    add("shelters.sites_tier3_any", tier_n[2], "sites", "sites below 250 m2 added in pass 3", base, "count")
    add("shelters.residents", round(pop_total), "people", "residents after the move (plan)", [],
        "sum of plan residents spread over 100 m cells", "check_city 9924905561477caa reports 860,025")
    add("shelters.capacity_people", cap, "people", "shelter places, ground floor only", [CALL["buildings"]],
        f"sum over sites of floor(footprint m2 / {M2_PER_PERSON} m2)", SOURCE_SPACE + ", urban setting with sanitation inside")
    add("shelters.capacity_share", round(cap / pop_total, 4), "share", "ground-floor places per resident",
        [CALL["buildings"]], f"{cap} / {round(pop_total)}")
    add("shelters.capacity_people_3_5m2", cap_min, "people", "shelter places, ground floor, at Sphere's 3.5 m2 minimum",
        [CALL["buildings"]], f"sum over sites of floor(footprint m2 / {M2_PER_PERSON_MIN} m2)", SOURCE_SPACE)
    add("shelters.capacity_people_all_floors", cap_all, "people", "shelter places counting every floor",
        [CALL["buildings"]], f"sum over sites of floor(footprint x num_floors / {M2_PER_PERSON} m2), num_floors 1 where missing",
        "Overture num_floors; walls and stairs not deducted")
    add("shelters.footprint_m2", round(sum(p["footprint_m2"] for p in sites)), "m2", "ground-floor footprint of all sites",
        [CALL["buildings"]], "sum of polygon areas, lon/lat to metres with cos(latitude)")
    add("shelters.residents_within_500m_walk", round(within), "people",
        "residents with a shelter within 500 m on foot over safe streets", base,
        "cell centre to network + network path + network to building centroid <= 500 m")
    add("shelters.share_within_500m_walk", round(within / pop_total, 4), "share",
        "share of residents with a shelter within 500 m on foot", base, f"{round(within)} / {round(pop_total)}")
    add("shelters.share_within_500m_straight", round(within_straight / pop_total, 4), "share",
        "share of residents with a shelter within 500 m in a straight line", base,
        "cell centre to building centroid <= 500 m")
    add("shelters.longest_walk_m", round(longest), "m", "longest walk from a lived-in cell to its nearest shelter", base,
        "max over lived-in cells of the network walk",
        f"cell {longest_cell // width:03d}-{longest_cell % width:03d} with {res[longest_cell]:.0f} residents")
    add("shelters.longest_straight_m", round(longest_straight), "m",
        "longest straight-line distance from a lived-in cell to its nearest shelter", base, "max over lived-in cells",
        f"cell {longest_straight_cell // width:03d}-{longest_straight_cell % width:03d} with "
        f"{res[longest_straight_cell]:.2f} residents (plan district spread over its cells)")
    add("shelters.mean_walk_m", round(mean_walk), "m", "mean walk to the nearest shelter, weighted by residents", base,
        "sum(walk x residents) / sum(residents)")
    add("shelters.residents_beyond_500m_walk", round(gap_res), "people",
        "residents whose nearest shelter is more than 500 m away on foot (or not reachable on safe streets)", base,
        f"sum of residents over the {len(gap_cells)} gap cells in systems/shelters.geojson",
        f"{len(no_network)} of them have no route on safe streets to any shelter")
    add("shelters.residents_no_safe_route", round(no_route_res), "people",
        "residents with no route on safe streets to any shelter", base,
        f"sum over {len(no_network)} lived-in cells not reached by the walk from any site",
        "they are counted in residents_beyond_500m_walk and left out of longest_walk_m")
    for cause, v in sorted(causes.items()):
        key = {"no street on safe ground within reach of the cell": "no_safe_street",
               "no building on safe ground within 500 m": "no_safe_building",
               "nearest shelter more than 500 m away on safe streets": "detour",
               "safe streets here do not lead to any building on safe ground": "street_island"}[cause]
        add(f"shelters.gap_residents_{key}", round(v), "people",
            f"residents beyond 500 m on foot because: {cause}", base,
            "sum of residents over gap cells with this cause in systems/shelters.geojson",
            "each cause is rounded on its own, so the causes can differ from the total by 1 or 2")
    for zname, r in routes.items():
        z = f"shelters.out_{zname}"
        add(f"{z}_cells", r["cells"], "cells", f"100 m cells in the {zname} zone with a road node",
            [CALL["roads"], CALL["grid_a"]], f"cells with {zone_bands[zname]} > 0 holding a network node")
        if not r["cells"]:
            continue
        add(f"{z}_share_within_500m", round(r["cells_out_within_500m"] / r["cells"], 4), "share",
            f"share of those {zname} cells from which safe ground is within 500 m along roads",
            [CALL["roads"], CALL["grid_a"], CALL["grid_50"]],
            f"{r['cells_out_within_500m']} / {r['cells']}; per cell the node nearest its centre, multi-source Dijkstra from the safe network")
        add(f"{z}_longest_m", round(r["max_m"]) if r["max_m"] is not None else None, "m",
            f"longest way along roads from a {zname} zone cell to safe ground",
            [CALL["roads"], CALL["grid_a"], CALL["grid_50"]],
            "max over zone cells of the walk from the node nearest the cell centre",
            f"{r['cells_without_way_out']} cells have no street link to safe ground at all")
        add(f"{z}_without_way_out", r["cells_without_way_out"], "cells",
            f"{zname} zone cells whose streets do not connect to safe ground",
            [CALL["roads"], CALL["grid_a"], CALL["grid_50"]], "zone cells without any node reaching the safe network")
        add(f"{z}_mean_m", round(r["mean_m"]) if r["mean_m"] is not None else None, "m",
            f"mean way along roads from a {zname} zone cell to safe ground",
            [CALL["roads"], CALL["grid_a"], CALL["grid_50"]], "mean over zone cells with a way out")
    zone_nodes = sum(sum(zs.values()) for zs in exits.values())
    main_nodes = sum(sum(zs.values()) for _, zs in main_exits)
    add("shelters.exit_points", len(exits), "points", "nodes where routes out of a zone reach safe ground",
        [CALL["roads"], CALL["grid_a"], CALL["grid_50"]], "roots of the shortest-path forest")
    add("shelters.main_exit_points", len(main_exits), "points",
        f"exit points reached from at least {EXIT_MIN_NODES} street nodes in a zone (shown in the GeoJSON)",
        [CALL["roads"], CALL["grid_a"], CALL["grid_50"]], f"roots with >= {EXIT_MIN_NODES} zone nodes",
        f"they take {main_nodes} of {zone_nodes} zone nodes ({main_nodes / zone_nodes:.1%}); a node in two zones counts twice")
    add("shelters.no_way_out_parts_1km", len(long_parts), "network parts",
        "road network parts of at least 1 km with no link to safe ground", [CALL["roads"], CALL["grid_a"], CALL["grid_50"]],
        "connected parts of the full road graph not reached from the safe network, total road length >= 1,000 m",
        f"{sum(long_parts)} of them reach the edge of the city boundary, so their way out probably runs "
        "through neighbouring municipalities, which the roads export does not cover")
    for b, (n_any, n_part) in partial.items():
        key = b.split(":")[0]
        add(f"shelters.partial_{key}_cells", n_part, "cells",
            f"100 m cells inside the boundary only partly in the {key} zone (share between 0 and 1)",
            [CALL["grid_a"]], f"count of cells with 0 < {b} < 1", f"of {n_any} cells with {b} > 0")
    add("shelters.safe_buildings", n_safe_buildings, "buildings", "buildings on safe ground (30 m margin)",
        [CALL["buildings"], CALL["grid_a"], CALL["grid_50"]], f"of {n_buildings} buildings")
    add("shelters.walk_edges_kept", edges_kept, "edges", "street edges on safe ground used for walking",
        [CALL["roads"], CALL["grid_a"]], f"{edges_cut} edges cut (zone, outside boundary, motorway/trunk excluded before)")
    OUT_NUMBERS.parent.mkdir(parents=True, exist_ok=True)
    OUT_NUMBERS.write_text(json.dumps(N, indent=1, ensure_ascii=False) + "\n")
    write_md_block("shelters", N, pv)

    summary = {n["id"]: n["value"] for n in N}
    summary["plan_read"] = {k: pv[k] for k in ("file", "name", "plan", "districts", "residents")}
    summary["plan_read"]["sha256"] = pv["sha256"][:12]
    summary["candidates"] = len(cands)
    summary["network_nodes"] = len(adj)
    print(json.dumps(summary, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
