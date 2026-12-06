"""Cool refuges: shelters on safe ground that also serve the heat spots in summer.

The model is Barcelona's network of climate refuges (refugis climatics): more
than 500 spaces in summer 2026, more than 75 % of them indoor public buildings
such as libraries, civic centres, sports halls and museums, and 99.2 % of
residents have one less than 10 minutes on foot from home (Ajuntament de
Barcelona, Info Barcelona, 16 June 2026, see URL_BARCELONA).

Valencia's shelters (twin_api.systems.shelters) are buildings outside every
counted zone, chosen so that every resident reaches one on foot. In summer
the same buildings can open as cool refuges for the heat spots that
twin_api.systems.shade marks. This module:

1. takes the 100 m cells inside the heat spots of systems/shade.geojson and
   spreads each heat spot's residents_after over its cells in proportion to
   the residents per cell of twin_api.systems.shelters (spread_residents);
2. walks on every street except motorways and trunk roads: heat does not
   close streets, so the counted zones do not cut this walk. A cell centre or
   a building joins the street network at its nearest street node within
   SNAP_M in a straight line;
3. keeps as cool refuges the existing shelter buildings of
   systems/shelters.geojson within REFUGE_M on foot of a heat cell centre;
4. measures for every heat cell the walk to its nearest cool refuge and
   counts the residents within REFUGE_M;
5. proposes further cool refuges for the heat cells beyond REFUGE_M: existing
   buildings with a footprint of at least MIN_FOOTPRINT_M2 on safe ground with
   MARGIN_M to spare (the tier 1 rule of twin_api.systems.shelters), chosen by
   greedy cover of the uncovered heat-cell residents until no building adds
   MIN_GAIN residents.

Usage (from backend/): uv run python -m twin_api.systems.cool_refuges
Outputs: systems/cool_refuges.geojson (system "shelters", kind "cool_refuge"),
systems/cool_refuges_meta.json (summary, per heat spot, settings) and
data/numbers.d/cool_refuges.json. Standard library only.
"""
from __future__ import annotations

import heapq
import json
import math
import sys
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

from ..grid import Grid
from ..paths import REPO_ROOT as ROOT
from .shelters import (INF, Ground, Metric, NodeIndex, bounded_dijkstra, build_graph,
                       floors_of, interior_point, largest_remainder, load_json, multi_source, polygons,
                       raster_cells, ring_area_centroid, sha256, spread_residents)

SCRIPT = "backend/twin_api/systems/cool_refuges.py"
COMMAND = "uv run python -m twin_api.systems.cool_refuges (from backend/)"
DATA_VERSION = "2026-12-02b"
URL_BARCELONA = ("https://www.barcelona.cat/infobarcelona/es/tema/infancia/"
                 "mas-de-quinientos-refugios-climaticos-para-combatir-el-calor-este-verano_1646071.html")

INPUTS = {
    "shelters": "systems/shelters.geojson",
    "heat_spots": "systems/shade.geojson",
    "districts": "plan/districts.geojson",
    "grid_100m": "data/raw/6b9539797ece4388_export-grid-population-built-surface-flo.tif",
    "grid_50m": "data/raw/b208de52e1b9ee72_export-grid-flood-coast-flood-river-elev.tif",
    "roads": "data/raw/b0896891eb575025_export-features-roads.geojson",
    "buildings": "data/raw/1c93ea29099c3ea4_export-features-buildings.geojson",
}
CALL = {
    "grid_100m": "6b9539797ece4388",
    "grid_land": "28b471bd4bc88dc6",
    "grid_50m": "b208de52e1b9ee72",
    "roads": "b0896891eb575025",
    "buildings": "1c93ea29099c3ea4",
}
OUT_GEOJSON = "systems/cool_refuges.geojson"
OUT_META = "systems/cool_refuges_meta.json"
OUT_NUMBERS = "data/numbers.d/cool_refuges.json"

SETTINGS = {
    "refuge_m": 300,
    "refuge_m_why": "Walk from a heat cell centre to a cool refuge, set in the task. It is stricter than "
                    "Barcelona's target of a refuge less than 10 minutes on foot from home.",
    "sensitivity_m": [500],
    "sensitivity_footprint_m2": [500, 2000],
    "sensitivity_min_gain": [50, 200],
    "snap_m": 150,
    "snap_m_why": "A cell centre or building joins the street network within this straight line, the "
                  "snap_max_m of twin_api.systems.shelters.",
    "walk_exclude_classes": ["motorway", "trunk"],
    "walk_exclude_why": "Motorways and trunk roads are not walked, as in twin_api.systems.shelters. "
                        "Zones do not close streets for heat.",
    "min_footprint_m2": 1000,
    "min_footprint_why": "A proposed cool refuge is a large existing building: at least 1,000 m2 of footprint, "
                         "the size of a sports hall or a school building.",
    "margin_m": 25,
    "margin_why": "The footprint with this margin lies outside every counted zone in the 100 m and 50 m grids, "
                  "the tier 1 rule of twin_api.systems.shelters, so the cool refuge is also a flood shelter.",
    "metres_per_floor": 3.0,
    "min_gain": 100,
    "min_gain_why": "A proposal must bring at least 100 heat-cell residents within the walk, so that every "
                    "proposed building serves a street block or more.",
}
LAT0 = 39.47
SITE_CALLS = sorted({CALL["grid_100m"], CALL["grid_land"], CALL["grid_50m"], CALL["roads"]})


def log(msg: str) -> None:
    print(msg, file=sys.stderr)


def greedy_cover(cover: list[dict], weight: dict, min_gain: float, order_key=None) -> list[int]:
    """Lazy greedy set cover. cover[k] maps cell -> walk for candidate k;
    weight maps cell -> residents. Takes the candidate that adds the most
    uncovered residents until no candidate adds min_gain. Ties go to the
    lower order_key(k), else to the lower index."""
    order_key = order_key or (lambda k: k)
    covered: set = set()
    heap = [(-sum(weight.get(c, 0) for c in cv), order_key(k), k) for k, cv in enumerate(cover)]
    heap = [h for h in heap if -h[0] >= min_gain]
    heapq.heapify(heap)
    chosen = []
    while heap:
        _, ok, k = heapq.heappop(heap)
        gain = sum(weight.get(c, 0) for c in cover[k] if c not in covered)
        if gain < min_gain:
            continue
        if heap and gain < -heap[0][0]:
            heapq.heappush(heap, (-gain, ok, k))
            continue
        chosen.append(k)
        covered.update(cover[k])
    return chosen


def nearest_walk(adj, seeds, targets):
    """Multi-source Dijkstra. seeds: (node, start metres, label).
    targets: name -> list of (node, metres from node to target).
    Returns name -> (walk metres, label) of the nearest seed, or (inf, -1)."""
    dist, label, _ = multi_source(adj, seeds)
    out = {}
    for name, joins in targets.items():
        best = (INF, -1)
        for node, d in joins:
            w = dist[node] + d
            if w < best[0]:
                best = (w, label[node])
        out[name] = best
    return out


def heat_cells(spots, g100):
    """Heat spot id per 100 m cell whose centre lies in a heat spot polygon."""
    cell_spot = {}
    for f in spots:
        for c in raster_cells(f["geometry"], g100):
            cell_spot[c] = f["properties"]["id"]
    return cell_spot


def spot_residents(cell_spot, res, spot_props):
    """Whole residents per heat cell. Each heat spot's residents_after (the
    shade system's figure) is spread over its cells in proportion to the
    shelters' spread_residents, so the heat cells add up to the shade system."""
    out = {}
    by_spot = defaultdict(list)
    for c, sid in cell_spot.items():
        by_spot[sid].append(c)
    for sid, cells in by_spot.items():
        cells.sort()
        total = int(round(spot_props[sid].get("residents_after") or 0))
        w = [res.get(c, 0) for c in cells]
        sw = sum(w)
        parts = {k: (total * v / sw if sw > 0 else total / len(cells)) for k, v in enumerate(w)}
        ints = largest_remainder(parts, total)
        for k, c in enumerate(cells):
            out[c] = ints[k]
    return out


def candidate_buildings(buildings, ground, g100, metric, exclude_ids, near_cells, reach_m, min_fp):
    """Large existing buildings on safe ground, within reach_m in a straight
    line of a cell in near_cells (cell -> centre)."""
    keys = defaultdict(list)
    cs = reach_m
    for c, (x, y) in near_cells.items():
        keys[(math.floor(x * metric.kx / cs), math.floor(y * metric.ky / cs))].append((x, y))
    out = []
    for f in buildings:
        props = f.get("properties") or {}
        if props.get("id") in exclude_ids:
            continue
        polys = polygons(f.get("geometry"))
        if not polys:
            continue
        (area, cx, cy), ring = max(((ring_area_centroid(p[0], metric), p[0]) for p in polys), key=lambda r: r[0][0])
        if area < min_fp:
            continue
        kx, ky = math.floor(cx * metric.kx / cs), math.floor(cy * metric.ky / cs)
        if not any(metric.d((cx, cy), p) <= reach_m + 200
                   for dx in (-1, 0, 1) for dy in (-1, 0, 1) for p in keys.get((kx + dx, ky + dy), ())):
            continue
        xs, ys = [p[0] for p in ring], [p[1] for p in ring]
        mx, my = SETTINGS["margin_m"] / metric.kx, SETTINGS["margin_m"] / metric.ky
        if not ground.box(min(xs) - mx, min(ys) - my, max(xs) + mx, max(ys) + my):
            continue
        px, py = interior_point(ring, cx, cy)
        i = g100.cell_of(px, py)
        if i is None or not ground.inside[i] or not ground.point(px, py):
            continue
        floors, src = floors_of(props, SETTINGS["metres_per_floor"])
        out.append({"building_id": props.get("id"), "lon": px, "lat": py, "footprint_m2": area,
                    "floors": floors, "floors_source": src, "floor_area_m2": area * floors,
                    "ring": ring})
    return out


def rnd(x, nd=7):
    return round(x, nd)


def half_up(x, nd=0):
    """Round half up, as twin_api.register does."""
    d = Decimal(repr(float(x))).quantize(Decimal(1).scaleb(-nd), rounding=ROUND_HALF_UP)
    return int(d) if nd <= 0 else float(d)


def main(argv=None) -> int:
    inp = {k: ROOT / v for k, v in INPUTS.items()}
    districts = load_json(inp["districts"])
    plan = {"file": INPUTS["districts"], "name": districts.get("name"),
            "sha256": sha256(inp["districts"]), "districts": len(districts["features"])}
    log(f"plan read: {plan['file']} ({plan['name']}, {plan['districts']} districts, sha256 {plan['sha256'][:12]})")

    g100, g50 = Grid(inp["grid_100m"]), Grid(inp["grid_50m"])
    ground = Ground(g100, g50)
    metric = Metric(LAT0)
    res, _, _, warn = spread_residents(districts["features"], g100)
    for w in warn:
        log(f"warning: {w}")

    shade = load_json(inp["heat_spots"])
    spots = [f for f in shade["features"] if f["properties"].get("kind") == "heat_spot"]
    spot_props = {f["properties"]["id"]: f["properties"] for f in spots}
    cell_spot = heat_cells(spots, g100)
    heat_res = spot_residents(cell_spot, res, spot_props)
    heat = sorted(c for c in cell_spot if heat_res[c] > 0)
    log(f"heat cells: {len(cell_spot)} in {len(spots)} heat spots, {len(heat)} with residents, "
        f"{sum(heat_res.values())} residents")

    roads = load_json(inp["roads"])["features"]
    g, gstats = build_graph(roads, set(SETTINGS["walk_exclude_classes"]), ground, metric, 1e9)
    del roads
    walk_nodes = [i for i in range(len(g.lon)) if g.adj_all[i]]
    idx = NodeIndex(g, metric, walk_nodes)

    def join(lon, lat):
        near = idx.near(lon, lat, 1, SETTINGS["snap_m"])
        return [(n, d) for d, n in near]

    cell_join = {c: join(*g100.centre(c)) for c in heat}

    # -- shelters within the walk of a heat cell
    shelters = load_json(inp["shelters"])["features"]
    existing = [f for f in shelters if f["properties"].get("kind") == "existing_building"]
    seeds = [(n, d, k) for k, c in enumerate(heat) for n, d in cell_join[c]]
    targets = {k: join(*f["geometry"]["coordinates"][:2]) for k, f in enumerate(existing)}
    to_heat = nearest_walk(g.adj_all, seeds, targets)
    refuge_m = SETTINGS["refuge_m"]
    refuges = [k for k in range(len(existing)) if to_heat[k][0] <= refuge_m]
    log(f"shelters: {len(existing)} existing buildings, {len(refuges)} within {refuge_m} m of a heat cell")

    # -- walk from every heat cell to its nearest cool refuge from the shelters
    def coverage(points):
        seeds_ = [(n, d, k) for k, (lon, lat) in enumerate(points) for n, d in join(lon, lat)]
        return nearest_walk(g.adj_all, seeds_, {c: cell_join[c] for c in heat})

    ref_pts = [tuple(existing[k]["geometry"]["coordinates"][:2]) for k in refuges]
    cov0 = coverage(ref_pts)
    within0 = {c for c in heat if cov0[c][0] <= refuge_m}

    # -- proposals for the heat cells beyond the walk
    gap0 = [c for c in heat if c not in within0]
    used = {f["properties"].get("building_id") for f in shelters}
    buildings = load_json(inp["buildings"])["features"]
    min_fp_all = min([SETTINGS["min_footprint_m2"]] + SETTINGS["sensitivity_footprint_m2"])
    cands_all = candidate_buildings(buildings, ground, g100, metric, used,
                                    {c: g100.centre(c) for c in gap0}, refuge_m, min_fp_all)
    del buildings
    node_cells = defaultdict(list)
    for c in gap0:
        for n, d in cell_join[c]:
            node_cells[n].append((c, d))
    cover_all = []
    for cd in cands_all:
        best = {}
        start = [(n, d) for n, d in join(cd["lon"], cd["lat"])]
        if start:
            for n, d in bounded_dijkstra(g.adj_all, start, refuge_m).items():
                for c, dc in node_cells.get(n, ()):
                    if d + dc <= refuge_m and d + dc < best.get(c, INF):
                        best[c] = d + dc
        cover_all.append(best)
    gap_w = {c: heat_res[c] for c in gap0}
    r0_ = sum(heat_res[c] for c in within0)

    def select(min_fp, min_gain):
        keep = [k for k, cd in enumerate(cands_all) if cd["footprint_m2"] >= min_fp]
        ch = greedy_cover([cover_all[k] for k in keep], gap_w, min_gain,
                          order_key=lambda j: -cands_all[keep[j]]["footprint_m2"])
        return [keep[j] for j in ch]

    sens_select = []
    for fp in sorted(set([SETTINGS["min_footprint_m2"]] + SETTINGS["sensitivity_footprint_m2"])):
        for mg in sorted(set([SETTINGS["min_gain"]] + SETTINGS["sensitivity_min_gain"])):
            ch = select(fp, mg)
            got = set().union(*[cover_all[k] for k in ch]) if ch else set()
            sens_select.append({"min_footprint_m2": fp, "min_gain": mg, "proposals": len(ch),
                                "residents_within": r0_ + sum(gap_w[c] for c in got)})
    cands = [cd for cd in cands_all if cd["footprint_m2"] >= SETTINGS["min_footprint_m2"]]
    chosen_all = select(SETTINGS["min_footprint_m2"], SETTINGS["min_gain"])
    chosen = [cands.index(cands_all[k]) for k in chosen_all]
    log(f"proposals: {len(cands)} large safe buildings near the gaps, {len(chosen)} chosen")
    prop = [cands[k] for k in chosen]

    all_pts = ref_pts + [(p["lon"], p["lat"]) for p in prop]
    cov1 = coverage(all_pts)
    within1 = {c for c in heat if cov1[c][0] <= refuge_m}
    sens = {}
    for L in SETTINGS["sensitivity_m"]:
        sens[str(L)] = {"shelters_only": sum(heat_res[c] for c in heat if cov0[c][0] <= L),
                        "with_proposals": sum(heat_res[c] for c in heat if cov1[c][0] <= L)}

    # -- features
    feats = []
    nref = len(ref_pts)
    catch = defaultdict(list)
    for c in heat:
        w, k = cov1[c]
        if w <= refuge_m:
            catch[k].append(c)
    for j, k in enumerate(refuges + [None] * len(prop)):
        if k is not None:
            sp = existing[k]["properties"]
            lon, lat = ref_pts[j]
            props = {"role": "shelter", "shelter_id": sp["id"], "building_id": sp.get("building_id"),
                     "building_footprint_m2": sp.get("building_footprint_m2"),
                     "building_floors": sp.get("building_floors"),
                     "building_floor_area_m2": sp.get("building_floor_area_m2"),
                     "walk_to_heat_cell_m": round(to_heat[k][0]),
                     "receipt": sp.get("receipt"), "verified": bool(sp.get("verified")),
                     "call_ids": sorted(set(sp.get("call_ids", [])) | set(SITE_CALLS))}
        else:
            p = prop[j - nref]
            lon, lat = p["lon"], p["lat"]
            props = {"role": "proposed", "shelter_id": None, "building_id": p["building_id"],
                     "building_footprint_m2": round(p["footprint_m2"]),
                     "building_floors": p["floors"], "building_floors_source": p["floors_source"],
                     "building_floor_area_m2": round(p["floor_area_m2"]),
                     "receipt": None, "verified": False,
                     "call_ids": sorted(set(SITE_CALLS) | {CALL["buildings"]})}
        cells = catch.get(j, [])
        props.update({
            "heat_residents_nearest": sum(heat_res[c] for c in cells),
            "heat_cells_nearest": len(cells),
            "heat_spots": sorted({cell_spot[c] for c in cells}),
            "walk_max_m": round(max((cov1[c][0] for c in cells), default=0)),
        })
        feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [rnd(lon), rnd(lat)]},
                      "properties": props})
    feats.sort(key=lambda f: (f["properties"]["role"] != "shelter", -f["geometry"]["coordinates"][1],
                              f["geometry"]["coordinates"][0]))
    for n, f in enumerate(feats, 1):
        role = f["properties"]["role"]
        f["properties"] = {"id": f"CR-{n:03d}", "system": "shelters", "kind": "cool_refuge",
                           **f["properties"],
                           "text": (f"Cool refuge CR-{n:03d} is "
                                    + (f"shelter {f['properties']['shelter_id']}, an existing building outside every "
                                       f"counted zone" if role == "shelter" else
                                       "a proposed existing building of at least 1,000 m2 outside every counted zone")
                                    + f". It is the nearest cool refuge within {refuge_m} m on foot for "
                                      f"{f['properties']['heat_residents_nearest']} residents of heat cells.")}

    # -- gaps per heat spot
    per_spot = {}
    for sid in sorted(spot_props):
        cs = [c for c in heat if cell_spot[c] == sid]
        tot = sum(heat_res[c] for c in cs)
        per_spot[sid] = {
            "title": spot_props[sid].get("title"),
            "residents": tot,
            "residents_within_shelters": sum(heat_res[c] for c in cs if c in within0),
            "residents_within_with_proposals": sum(heat_res[c] for c in cs if c in within1),
            "residents_beyond_with_proposals": sum(heat_res[c] for c in cs if c not in within1),
        }
    gaps0 = sorted(per_spot, key=lambda s: -(per_spot[s]["residents"] - per_spot[s]["residents_within_shelters"]))
    total = sum(heat_res.values())
    r0 = sum(heat_res[c] for c in within0)
    r1 = sum(heat_res[c] for c in within1)
    summary = {
        "heat_spots": {"count": len(spots)},
        "heat_island_cells": {"count": len(heat), "residents": total},
        "shelters": {"existing_count": len(existing)},
        "refuges_from_shelters": {"count": len(refuges), "residents_within": r0, "share_pct": 100 * r0 / total},
        "proposals": {"candidates": len(cands), "count": len(prop),
                      "footprint_m2": sum(p["footprint_m2"] for p in prop)},
        "with_proposals": {"refuges": len(feats), "residents_within": r1, "share_pct": 100 * r1 / total,
                           "residents_beyond": total - r1},
        "largest_gap": {"spot": gaps0[0], "residents_beyond_shelters":
                        per_spot[gaps0[0]]["residents"] - per_spot[gaps0[0]]["residents_within_shelters"]},
    }
    meta = {"system": "shelters", "kind": "cool_refuge", "command": COMMAND, "data_version": DATA_VERSION,
            "plan": plan, "inputs": INPUTS, "call_ids": CALL, "settings": SETTINGS,
            "model": {"title": "Más de quinientos refugios climáticos para combatir el calor este verano",
                      "publisher": "Ajuntament de Barcelona, Info Barcelona", "date": "2026-06-16",
                      "url": URL_BARCELONA,
                      "statement": "more than 500 spaces in 2026, more than 75 % indoor public buildings; "
                                   "99.2 % of residents have a refuge less than 10 minutes on foot from home"},
            "graph": gstats, "summary": summary, "sensitivity_residents_within_m": sens,
            "sensitivity_proposals": sens_select,
            "heat_spots": per_spot, "largest_gaps": [{"spot": s, **per_spot[s]} for s in gaps0[:10]]}

    fc = {"type": "FeatureCollection", "name": "valencia_cool_refuges", "system": "shelters",
          "plan": plan, "summary": summary, "features": feats}
    (ROOT / OUT_GEOJSON).write_text(json.dumps(fc, ensure_ascii=False, separators=(",", ":")) + "\n")
    (ROOT / OUT_META).write_text(json.dumps(meta, ensure_ascii=False, indent=1) + "\n")
    (ROOT / OUT_NUMBERS).write_text(json.dumps(register_fragment(summary, per_spot, plan), ensure_ascii=False,
                                               indent=1) + "\n")
    log(json.dumps(summary, indent=1))
    return 0


def register_fragment(summary, per_spot, plan):
    """data/numbers.d/cool_refuges.json in the format of twin_api.register."""
    inputs = sorted(INPUTS.values())
    cids = sorted(CALL.values())
    nums = []

    def add(subject, measure, unit, text, step, rnd_=0, scale=None):
        src = {"kind": "script", "script": SCRIPT, "command": COMMAND, "inputs": inputs, "call_ids": cids,
               "step": step, "output": OUT_META, "path": f"summary.{subject}.{measure}", "round": rnd_}
        val = summary[subject][measure]
        if scale:
            src["scale"] = scale
            val = val * scale
        nums.append({"id": f"valencia.cool_refuges.{subject}.{measure}",
                     "value": half_up(val, rnd_), "unit": unit, "text": text,
                     "source": src, "data_version": DATA_VERSION, "call_ids": cids, "formula": step,
                     "note": f"Plan {plan['name']}, sha256 {plan['sha256'][:16]}."})

    m = SETTINGS["refuge_m"]
    add("heat_island_cells", "count", "count", "Cells with residents inside the 50 heat island polygons (heat_spot) of the shade system; this is not the shade system's own count of hot cells, which its density rule puts at 1,229 cells (valencia.shade.total.heat_cells).",
        "100 m cells whose centre lies in a heat_spot polygon of systems/shade.geojson and that hold residents")
    add("heat_island_cells", "residents", "residents", "Residents after the plan in the cells inside the heat island polygons; the shade system's density rule counts 314,398 residents in its hot cells (valencia.shade.total.residents_in_heat_cells).",
        "residents_after of each heat spot in systems/shade.geojson, spread over its cells by twin_api.systems.shelters.spread_residents, summed over heat cells")
    add("refuges_from_shelters", "count", "count",
        f"Existing shelter buildings within {m} m on foot of a heat cell centre, usable as cool refuges.",
        f"shelters of kind existing_building whose walk on streets (no motorway or trunk) to the nearest heat cell "
        f"centre is at most {m} m")
    add("refuges_from_shelters", "residents_within", "residents",
        f"Residents of heat cells with a cool refuge from the shelters within {m} m on foot.",
        f"sum of residents over heat cells whose walk to the nearest cool refuge is at most {m} m")
    add("refuges_from_shelters", "share_pct", "%",
        f"Share of heat-cell residents with a cool refuge from the shelters within {m} m on foot.",
        "residents_within / heat-cell residents x 100", 1)
    add("proposals", "count", "count",
        "Large existing buildings outside every counted zone proposed as further cool refuges.",
        f"greedy cover of the heat-cell residents beyond {m} m with buildings of at least "
        f"{SETTINGS['min_footprint_m2']} m2 footprint on safe ground with {SETTINGS['margin_m']} m margin, "
        f"each adding at least {SETTINGS['min_gain']} residents")
    add("with_proposals", "residents_within", "residents",
        f"Residents of heat cells with a cool refuge within {m} m on foot once the proposed buildings open.",
        f"sum of residents over heat cells whose walk to the nearest shelter or proposed refuge is at most {m} m")
    add("with_proposals", "share_pct", "%",
        f"Share of heat-cell residents with a cool refuge within {m} m on foot once the proposed buildings open.",
        "residents_within / heat-cell residents x 100", 1)
    add("with_proposals", "residents_beyond", "residents",
        f"Residents of heat cells still beyond {m} m on foot from a cool refuge once the proposed buildings open.",
        "heat-cell residents - residents_within")
    return {"area": "cool_refuges", "numbers": nums}


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
