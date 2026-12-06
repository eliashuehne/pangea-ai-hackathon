"""Make Room for any city: the housing rule of the Valencia plan on one city's 100 m grids.

Inputs, both export_grid answers in data/raw named by their call id:
- the 100 m grid of the city boundary with population, built surface and the counted
  zone bands (the hazard grid of workflow/recipe.py);
- the 100 m grid of the same boundary with the land-cover class shares (the cover grid).
check_city of the same boundary gives the residents per zone that the numbers cite.

Rule, as in plan/build.py:
- A cell is in a zone when any counted zone band is above 0 (river, coast,
  liquefaction, landslide, wildfire). Heat and quake shaking are not counted.
  Everyone on such a cell moves.
- Residents move to safe cells that are already built: GHSL built surface above 0,
  WorldCover built-up share at least 0.5 and green share below 0.5. Never onto green land.
- No cell may exceed the density cap, the 90th percentile of residents per hectare over
  today's populated cells. Cells already above it keep their residents and take nobody new.
- Source blocks farthest from free room move first; each fills the nearest blocks that
  still have room.

Two simplifications against plan/build.py, stated in plan_meta.json:
- Allocation runs on blocks of 5 x 5 cells (500 m); inside a block the cells take
  move-ins in proportion to their room. Valencia's plan allocates single cells.
- No partial-cell handling at the boundary and no read_sites receipts; Valencia's plan
  has both. Residents after the plan are counted on the grid, not by read_sites.

With --focus-km K the command also picks the K x K km window with the most residents in
zones. The 3D twin builds that window; the plan layers are written for the window, the
numbers for the whole city.

Outputs: plan/<project>/districts.geojson (receiving cells in 1 km blocks),
plan/<project>/freed_land.geojson (zone cells the plan empties), plan/<project>/plan_meta.json
and the register fragments data/numbers.d/<project>/{today,plan,city}.json.

Usage (from backend/):
  uv run python -m twin_api.plan.city --project sao_paulo --hazards f597aa4e0da923ba \
      --cover add43363c53ab6a0 --check ac461b71c3457873 --focus-km 12
Standard library only.
"""
from __future__ import annotations

import argparse
import heapq
import json
import math
from collections import defaultdict
from pathlib import Path

from ..grid import COMPARED, num, read_grid
from ..paths import REPO_ROOT

GREEN = ("tree cover", "shrubland", "grassland", "cropland", "wetland", "mangroves",
         "moss and lichen")
CAP_PERCENTILE = 90
BLOCK = 5  # cells per side of an allocation block (500 m)
DISTRICT = 10  # cells per side of a district (1 km), as in plan/build.py
HAZARD_NAMES = {
    "flood_river:in_zone": "flood_river",
    "flood_coast": "flood_coast",
    "liquefaction:in_zone": "liquefaction",
    "landslide:in_zone": "landslide",
    "wildfire:in_zone": "wildfire",
}


def raw_path(call_id: str) -> Path:
    matches = sorted((REPO_ROOT / "data/raw").glob(f"{call_id}_*"))
    if not matches:
        raise FileNotFoundError(f"no export for call {call_id} in data/raw/")
    return matches[0]


def rectangles(cells: set[int], width: int) -> list[tuple[int, int, int, int]]:
    """Cover a set of cells with rectangles (x0, y0, x1, y1), merging runs per row and
    equal runs of consecutive rows."""
    rows: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for i in sorted(cells):
        y, x = divmod(i, width)
        run = rows[y]
        if run and run[-1][1] == x:
            run[-1] = (run[-1][0], x + 1)
        else:
            run.append((x, x + 1))
    open_rects: dict[tuple[int, int], list[int]] = {}
    out = []
    for y in sorted(rows):
        current = set(rows[y])
        for key in list(open_rects):
            if key in current and open_rects[key][1] == y:
                open_rects[key][1] = y + 1
                current.discard(key)
            else:
                y0, y1 = open_rects.pop(key)
                out.append((key[0], y0, key[1], y1))
        for key in current:
            open_rects[key] = [y, y + 1]
    for key, (y0, y1) in open_rects.items():
        out.append((key[0], y0, key[1], y1))
    return out


def best_window(values: list[float], width: int, height: int, wx: int, wy: int) -> tuple[int, int, float]:
    """Top-left cell (x, y) of the wx x wy window with the largest sum, and the sum."""
    stride = width + 1
    pre = [0.0] * (stride * (height + 1))
    for y in range(height):
        row = 0.0
        for x in range(width):
            row += values[y * width + x]
            pre[(y + 1) * stride + x + 1] = pre[y * stride + x + 1] + row
    best = (0, 0, -1.0)
    for y in range(0, max(1, height - wy + 1)):
        y1 = min(height, y + wy)
        for x in range(0, max(1, width - wx + 1)):
            x1 = min(width, x + wx)
            s = pre[y1 * stride + x1] - pre[y * stride + x1] - pre[y1 * stride + x] + pre[y * stride + x]
            if s > best[2]:
                best = (x, y, s)
    return best


def plan_city(hazards: Path, cover: Path) -> dict:
    keep_a = {"population", "built_surface", *COMPARED}
    keep_b = {"land_cover:built-up", *("land_cover:" + g for g in GREEN)}
    na, ba, ma = read_grid(str(hazards), keep=keep_a)
    nb, bb, mb = read_grid(str(cover), keep=keep_b)
    for k in ("width", "height", "pixel_deg", "west", "north"):
        if ma[k] != mb[k]:
            raise SystemExit(f"hazard and cover grids differ in {k}: {ma[k]} != {mb[k]}")
    width, height = ma["width"], ma["height"]
    px, west, north = ma["pixel_deg"], ma["west"], ma["north"]
    A = {n: i for i, n in enumerate(na)}
    B = {n: i for i, n in enumerate(nb)}
    n_cells = width * height
    pop, built = ba[A["population"]], ba[A["built_surface"]]
    counted = [h for h in COMPARED if h in A]
    inside = [not math.isnan(v) for v in pop]
    zone = [max((num(ba[A[h]][i]) for h in counted), default=0.0) for i in range(n_cells)]
    builtup = bb[B["land_cover:built-up"]]
    greens = [bb[B["land_cover:" + g]] for g in GREEN if "land_cover:" + g in B]
    green = [sum(num(g[i]) for g in greens) for i in range(n_cells)]
    lat0 = math.radians(north - height * px / 2)
    kx, ky = px * 111320 * math.cos(lat0), px * 110574  # metres per cell step

    row_ha = [(px * 111320 * math.cos(math.radians(north - (y + 0.5) * px))) * (px * 110574) / 1e4
              for y in range(height)]

    def area_ha(i: int) -> float:
        return row_ha[i // width]

    dens = sorted(num(pop[i]) / area_ha(i) for i in range(n_cells) if inside[i] and num(pop[i]) > 0)
    cap = dens[int(round(CAP_PERCENTILE / 100 * (len(dens) - 1)))]

    sources = [i for i in range(n_cells) if inside[i] and num(pop[i]) > 0 and zone[i] > 0]
    receive = [i for i in range(n_cells)
               if inside[i] and zone[i] == 0 and num(built[i]) > 0
               and num(builtup[i]) >= 0.5 and green[i] < 0.5]
    room = {i: max(0.0, cap * area_ha(i) - num(pop[i])) for i in receive}

    bw, bh = (width + BLOCK - 1) // BLOCK, (height + BLOCK - 1) // BLOCK

    def block(i: int) -> int:
        y, x = divmod(i, width)
        return (y // BLOCK) * bw + x // BLOCK

    need_b: dict[int, float] = defaultdict(float)
    room_b: dict[int, float] = defaultdict(float)
    for s in sources:
        need_b[block(s)] += num(pop[s])
    for r in receive:
        if room[r] > 0:
            room_b[block(r)] += room[r]
    step_x, step_y = BLOCK * kx, BLOCK * ky

    def bxy(b: int) -> tuple[int, int]:
        by, bx = divmod(b, bw)
        return bx, by

    # Distance from every block to the nearest block with room (Dijkstra on the block grid).
    dist = [math.inf] * (bw * bh)
    heap = [(0.0, b) for b in room_b if room_b[b] > 0]
    for _, b in heap:
        dist[b] = 0.0
    heapq.heapify(heap)
    diag = math.hypot(step_x, step_y)
    while heap:
        d, b = heapq.heappop(heap)
        if d > dist[b]:
            continue
        bx, by = bxy(b)
        for dx, dy, w in ((1, 0, step_x), (-1, 0, step_x), (0, 1, step_y), (0, -1, step_y),
                          (1, 1, diag), (1, -1, diag), (-1, 1, diag), (-1, -1, diag)):
            nx, ny = bx + dx, by + dy
            if 0 <= nx < bw and 0 <= ny < bh:
                nb_ = ny * bw + nx
                if d + w < dist[nb_]:
                    dist[nb_] = d + w
                    heapq.heappush(heap, (d + w, nb_))

    order = sorted(need_b, key=lambda b: (dist[b], need_b[b]), reverse=True)
    moved_in_b: dict[int, float] = defaultdict(float)
    flows: dict[tuple[int, int], float] = defaultdict(float)
    dist_sum = moved_total = max_dist = 0.0
    short = 0.0
    min_step = min(step_x, step_y)
    max_r = max(bw, bh)
    for sb in order:
        need = need_b[sb]
        sx, sy = bxy(sb)
        cand: list[tuple[float, int]] = []
        r = 0
        while need > 1e-9 and r <= max_r:
            ring = ([(sx, sy)] if r == 0 else
                    [(sx + dx, sy - r) for dx in range(-r, r + 1)]
                    + [(sx + dx, sy + r) for dx in range(-r, r + 1)]
                    + [(sx - r, sy + dy) for dy in range(-r + 1, r)]
                    + [(sx + r, sy + dy) for dy in range(-r + 1, r)])
            for x, y in ring:
                if 0 <= x < bw and 0 <= y < bh:
                    b = y * bw + x
                    if room_b.get(b, 0.0) > 0:
                        heapq.heappush(cand, (math.hypot((x - sx) * step_x, (y - sy) * step_y), b))
            bound = (r + 1) * min_step  # every block not yet seen is at least this far
            while cand and cand[0][0] <= bound and need > 1e-9:
                d, b = heapq.heappop(cand)
                if room_b[b] <= 0:
                    continue
                take = min(need, room_b[b])
                room_b[b] -= take
                need -= take
                moved_in_b[b] += take
                flows[(sb, b)] += take
                dist_sum += take * d
                moved_total += take
                max_dist = max(max_dist, d)
            r += 1
        short += max(0.0, need)

    # Spread each block's move-ins over its receiving cells in proportion to their room.
    room_in_block: dict[int, float] = defaultdict(float)
    for r_ in receive:
        room_in_block[block(r_)] += room[r_]
    moved_in: dict[int, float] = {}
    for r_ in receive:
        b = block(r_)
        if moved_in_b.get(b, 0) > 0 and room[r_] > 0:
            moved_in[r_] = moved_in_b[b] * room[r_] / room_in_block[b]

    moved_out = {s: num(pop[s]) for s in sources}
    if short > 1e-6:
        # Not everyone finds room: the most exposed cells move first (zone share, then people).
        left = moved_total
        moved_out = {}
        for s in sorted(sources, key=lambda i: (zone[i], num(pop[i])), reverse=True):
            take = min(num(pop[s]), left)
            if take <= 0:
                break
            moved_out[s] = take
            left -= take

    # Residents per zone after the plan, on the same grid: people left on a cell plus
    # people moved in, times the cell's zone share.
    after = [num(pop[i]) for i in range(n_cells)]
    for s_, v in moved_out.items():
        after[s_] -= v
    for r_, v in moved_in.items():
        after[r_] += v
    after_zone = {HAZARD_NAMES[h]: sum(after[i] * num(ba[A[h]][i]) for i in range(n_cells) if inside[i])
                  for h in counted}
    today_zone = {HAZARD_NAMES[h]: sum(num(pop[i]) * num(ba[A[h]][i]) for i in range(n_cells) if inside[i])
                  for h in counted}

    in_zone_lower = sum(max((num(pop[i]) * num(ba[A[h]][i]) for h in counted), default=0.0)
                        for i in range(n_cells) if inside[i])
    after_lower = sum(max((after[i] * num(ba[A[h]][i]) for h in counted), default=0.0)
                      for i in range(n_cells) if inside[i])
    in_zone_upper = sum(min(1.0, sum(num(ba[A[h]][i]) for h in counted)) * num(pop[i])
                        for i in range(n_cells) if inside[i])
    return {
        "grid": {"width": width, "height": height, "pixel_deg": px, "west": west, "north": north,
                 "m_per_cell": [round(kx, 2), round(ky, 2)]},
        "cap": cap, "pop": pop, "zone": zone, "sources": sources, "receive": receive,
        "moved_in": moved_in, "moved_out": moved_out, "inside": inside,
        "zone_bands": {HAZARD_NAMES[h]: ba[A[h]] for h in counted},
        "stats": {
            "population": sum(num(v) for v in pop),
            "residents_in_zones_lower": in_zone_lower,
            "residents_in_zones_upper": in_zone_upper,
            "residents_on_zone_cells": sum(num(pop[s]) for s in sources),
            "source_cells": len(sources),
            "receiving_cells": len(receive),
            "room_up_to_cap": sum(room.values()),
            "moved": moved_total,
            "not_housed": short,
            "mean_move_m": dist_sum / moved_total if moved_total else 0.0,
            "longest_move_m": max_dist,
            "density_cap_per_ha": cap,
            "flows": len(flows),
            "residents_in_zones_after_plan_lower": after_lower,
            # Whole-cell measure: everyone on a cell with any share in a zone, before and after.
            "residents_on_zone_cells_after": sum(after[s_] for s_ in sources),
            "residents_out_of_zones_lower": in_zone_lower - after_lower,
            "residents_in_zone_today_grid": today_zone,
            "residents_in_zone_after_plan_grid": after_zone,
        },
    }


def window_of(result: dict, km: float) -> dict:
    g = result["grid"]
    width, height = g["width"], g["height"]
    kx, ky = g["m_per_cell"]
    wx, wy = max(1, round(km * 1000 / kx)), max(1, round(km * 1000 / ky))
    values = [0.0] * (width * height)
    for s, v in result["moved_out"].items():
        values[s] = v
    x, y, total = best_window(values, width, height, wx, wy)
    px, west, north = g["pixel_deg"], g["west"], g["north"]
    bbox = [round(west + x * px, 6), round(north - (y + wy) * px, 6),
            round(west + (x + wx) * px, 6), round(north - y * px, 6)]
    return {"km": km, "cells": [x, y, wx, wy], "bbox": bbox, "residents_moving_out": round(total)}


def window_at(result: dict, bbox: list[float]) -> dict:
    """The cells of the plan grid inside bbox [west, south, east, north] (a fixed 3D window)."""
    g = result["grid"]
    px, west, north = g["pixel_deg"], g["west"], g["north"]
    x0 = max(0, int(math.floor((bbox[0] - west) / px)))
    y0 = max(0, int(math.floor((north - bbox[3]) / px)))
    x1 = min(g["width"], int(math.ceil((bbox[2] - west) / px)))
    y1 = min(g["height"], int(math.ceil((north - bbox[1]) / px)))
    total = sum(v for s, v in result["moved_out"].items()
                if x0 <= s % g["width"] < x1 and y0 <= s // g["width"] < y1)
    return {"km": None, "cells": [x0, y0, x1 - x0, y1 - y0], "bbox": [round(v, 6) for v in bbox],
            "residents_moving_out": round(total)}


def features(result: dict, cells: dict[int, float], kind: str, window: list[int] | None) -> dict:
    g = result["grid"]
    width, px, west, north = g["width"], g["pixel_deg"], g["west"], g["north"]
    pop = result["pop"]
    if window:
        x0, y0, wx, wy = window
        cells = {i: v for i, v in cells.items()
                 if x0 <= i % width < x0 + wx and y0 <= i // width < y0 + wy}
    # Freed land is split by the hazards of its cells, as in Valencia's plan (F-<block>-<hazard>): the twin colours
    # the buildings of a piece only while one of its own hazards plays (layers/city).
    bands = result.get("zone_bands", {})

    def hazards_of(i: int) -> tuple[str, ...]:
        if kind != "freed":
            return ()
        return tuple(sorted(name for name, band in bands.items() if num(band[i]) > 0))

    groups: dict[tuple[int, int, tuple[str, ...]], set[int]] = defaultdict(set)
    for i in cells:
        y, x = divmod(i, width)
        groups[(x // DISTRICT, y // DISTRICT, hazards_of(i))].add(i)
    out = []
    for (bx, by, hz), group in sorted(groups.items()):
        polys = []
        for x0_, y0_, x1_, y1_ in rectangles(group, width):
            w, e = west + x0_ * px, west + x1_ * px
            n, s = north - y0_ * px, north - y1_ * px
            polys.append([[[round(w, 6), round(n, 6)], [round(e, 6), round(n, 6)],
                           [round(e, 6), round(s, 6)], [round(w, 6), round(s, 6)],
                           [round(w, 6), round(n, 6)]]])
        residents = sum(cells[i] for i in group)
        props = {"id": f"{kind}_{bx}_{by}" + (f"_{'+'.join(hz)}" if hz else ""), "cells": len(group)}
        if kind == "freed":
            props["hazards"] = list(hz)
        if kind == "district":
            props["residents_moved_in"] = round(residents)
            props["residents_after"] = round(sum(num(pop[i]) for i in group) + residents)
        else:
            props["residents_moved_out"] = round(residents)
        out.append({"type": "Feature", "properties": props,
                    "geometry": {"type": "MultiPolygon", "coordinates": polys}})
    return {"type": "FeatureCollection", "features": out}


WORDS = {"flood_river": "river flood", "flood_coast": "coastal flood", "liquefaction": "liquefaction",
         "landslide": "landslide", "wildfire": "wildfire"}


def numbers_fragments(project: str, name: str, calls: dict, check: dict, files: list[str],
                      cell_m: int = 100) -> dict[str, dict]:
    """Register fragments for numbers.d/<project>/: {"today": ..., "plan": ..., "city": ...}."""
    out = f"plan/{project}/plan_meta.json"
    grid = f"{cell_m} m grid"
    block = f"{5 * cell_m} m blocks"
    command = (f"uv run python -m twin_api.plan.city --project {project} --hazards {calls['hazards']} "
               f"--cover {calls['cover']} --check {calls['check']} (from backend/)")

    def script(path: str, step: str, round_: int = 0) -> dict:
        return {"kind": "script", "script": "backend/twin_api/plan/city.py", "command": command,
                "inputs": files, "call_ids": [calls["hazards"], calls["cover"]], "step": step,
                "output": out, "path": path, "round": round_}

    def checked(path: str) -> dict:
        return {"kind": "toolkit", "tool": "check_city", "call_id": calls["check"], "path": path, "round": 0}

    today, plan = [], []
    for h in check["payload"]["hazards"]:
        layer = h["layer"]
        if layer not in ("flood_river", "flood_coast", "liquefaction", "landslide", "wildfire"):
            continue
        words = WORDS[layer]
        today.append({"id": f"{project}.today.{layer}.residents_in_zone", "unit": "residents",
                      "text": f"Residents of {name} in the {words} zone today, as check_city counts them.",
                      "source": checked(f"payload.hazards[layer={layer}].residents_in_zone"),
                      "used_in": ["twin", "film"]})
        plan.append({"id": f"{project}.plan.{layer}.residents_in_zone", "unit": "residents",
                     "text": (f"Residents of {name} in the {words} zone after the Make Room rule, counted on the "
                              f"{grid}: residents per cell after the moves times the cell's zone share."),
                     "source": script(f"stats.residents_in_zone_after_plan_grid.{layer}",
                                      f"Residents per cell after the moves, times the zone band of the {grid}, summed."),
                     "used_in": ["twin", "film"]})
    today.append({"id": f"{project}.today.any_zone.residents_lower", "unit": "residents",
                  "text": (f"Residents of {name} in at least one counted zone today, lower bound: per cell the "
                           f"largest zone share times the residents, summed over the {grid}."),
                  "source": script("stats.residents_in_zones_lower", "Largest zone share per cell times residents, summed."),
                  "used_in": ["twin", "film"]})
    alloc = f"Make Room allocation on {block} of the {grid}."
    today.append({"id": f"{project}.today.zone_cells.residents", "unit": "residents",
                  "text": (f"Residents of {name} on cells of the {grid} with any share in a counted zone today, counted "
                           "whole: the people the rule moves when it clears a cell."),
                  "source": script("stats.residents_on_zone_cells", "Residents of every cell with a zone share above 0, summed."),
                  "used_in": ["twin", "film"]})
    plan.append({"id": f"{project}.plan.zone_cells.residents", "unit": "residents",
                 "text": (f"Residents of {name} still on cells with any share in a counted zone after the Make Room rule, "
                          "counted whole: the residents the rule finds no room for, on the cells with the smallest zone shares."),
                 "source": script("stats.residents_on_zone_cells_after", alloc), "used_in": ["twin", "film"]})
    plan += [
        {"id": f"{project}.plan.any_zone.residents_lower", "unit": "residents",
         "text": (f"Residents of {name} in at least one counted zone after the Make Room rule, lower bound: per cell "
                  f"the largest zone share times the residents after the moves, summed over the {grid}."),
         "source": script("stats.residents_in_zones_after_plan_lower", alloc), "used_in": ["twin", "film"]},
        {"id": f"{project}.plan.out_of_zones.residents_lower", "unit": "residents",
         "text": (f"Residents of {name} the Make Room rule takes out of the counted zones: residents in at least one "
                  f"zone today minus after the moves, both as lower bounds on the {grid}."),
         "source": script("stats.residents_out_of_zones_lower", alloc), "used_in": ["twin", "film"]},
    ]
    plan += [
        {"id": f"{project}.plan.moves.residents", "unit": "residents",
         "text": f"Residents of {name} who move off cells in a counted zone under the Make Room rule, counted on the {grid}.",
         "source": script("stats.moved", alloc), "used_in": ["twin", "film"]},
        {"id": f"{project}.plan.unhoused.residents", "unit": "residents",
         "text": f"Residents of {name} on zone cells for whom the rule finds no room on safe built land below the density cap.",
         "source": script("stats.not_housed", alloc), "used_in": ["twin"]},
        {"id": f"{project}.plan.moves.mean_distance_m", "unit": "m",
         "text": f"Mean straight-line distance of a move, between the centres of {block}, weighted by residents.",
         "source": script("stats.mean_move_m", alloc), "used_in": ["twin"]},
        {"id": f"{project}.plan.moves.max_distance_m", "unit": "m",
         "text": f"Longest straight-line distance of a move, between the centres of {block}.",
         "source": script("stats.longest_move_m", alloc), "used_in": ["twin"]},
        {"id": f"{project}.plan.density_cap.residents_per_ha", "unit": "residents per ha",
         "text": f"Density cap of the rule: the 90th percentile of residents per hectare over today's populated cells of {name}.",
         "source": script("stats.density_cap_per_ha", "90th percentile of residents per hectare over populated cells.", 1),
         "used_in": ["twin"]},
    ]
    city = [{"id": f"{project}.city.population.residents", "unit": "residents",
             "text": f"Residents of {name} in 2025 inside the boundary, as check_city counts them.",
             "source": checked("payload.population_2025"), "used_in": ["twin", "film"]}]
    return {"today": {"area": "today", "numbers": today}, "plan": {"area": "plan", "numbers": plan},
            "city": {"area": "city", "numbers": city}}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--project", required=True)
    ap.add_argument("--name", default=None, help="display name in the number texts")
    ap.add_argument("--hazards", required=True, help="call id of the 100 m hazard grid")
    ap.add_argument("--cover", required=True, help="call id of the 100 m cover grid")
    ap.add_argument("--check", required=True, help="call id of check_city on the same boundary")
    ap.add_argument("--focus-km", type=float, default=None)
    ap.add_argument("--bbox", type=float, nargs=4, default=None, metavar=("W", "S", "E", "N"),
                    help="cut the layers to this window (the 3D window of twin_api.city.build) instead of --focus-km")
    args = ap.parse_args(argv)
    name = args.name or args.project.replace("_", " ").title()
    result = plan_city(raw_path(args.hazards), raw_path(args.cover))
    check = None
    for line in (REPO_ROOT / "data/calllog.jsonl").read_text(encoding="utf-8").splitlines():
        entry = json.loads(line)
        if entry.get("call_id") == args.check:
            check = entry.get("response") or entry.get("result") or entry
    if check is None or "payload" not in check:
        raise SystemExit(f"check_city {args.check} not found with a payload in data/calllog.jsonl")
    window = window_of(result, args.focus_km) if args.focus_km else None
    if args.bbox:
        window = window_at(result, args.bbox)
    out = REPO_ROOT / "plan" / args.project
    out.mkdir(parents=True, exist_ok=True)
    cells = window["cells"] if window else None
    districts = features(result, result["moved_in"], "district", cells)
    freed = features(result, result["moved_out"], "freed", cells)
    (out / "districts.geojson").write_text(json.dumps(districts, separators=(",", ":")) + "\n")
    (out / "freed_land.geojson").write_text(json.dumps(freed, separators=(",", ":")) + "\n")
    calls = {"hazards": args.hazards, "cover": args.cover, "check": args.check}
    stats = {k: (round(v, 1) if isinstance(v, float) else v) for k, v in result["stats"].items()}
    meta = {
        "project": args.project, "name": name, "rule": "Make Room (plan/build.py), see twin_api.plan.city",
        "inputs": calls, "grid": result["grid"], "stats": stats, "focus": window,
        "layers": {"districts": len(districts["features"]), "freed_land": len(freed["features"])},
        "limits": [
            f"Allocation on blocks of {BLOCK} x {BLOCK} cells; Valencia's plan allocates 100 m cells.",
            "No partial-cell handling at the boundary and no read_sites receipts; counts are on the export grid.",
        ],
    }
    (out / "plan_meta.json").write_text(json.dumps(meta, indent=1) + "\n")
    files = [str(raw_path(c).relative_to(REPO_ROOT)) for c in (args.hazards, args.cover)]
    frag_dir = REPO_ROOT / "data/numbers.d" / args.project
    frag_dir.mkdir(parents=True, exist_ok=True)
    cell_m = int(round(result["grid"]["m_per_cell"][1] / 10.0) * 10)
    for area, frag in numbers_fragments(args.project, name, calls, check, files, cell_m).items():
        (frag_dir / f"{area}.json").write_text(json.dumps(frag, indent=1, ensure_ascii=False) + "\n")
    print(json.dumps({"stats": stats, "focus": window, "layers": meta["layers"]}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
