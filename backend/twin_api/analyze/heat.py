"""Cooling priority: residents on hot cells with little green.

A populated 100 m cell of grid.hazards is a cooling priority when its hot_days value
(days per year) is at or above the median of the populated cells, its greenness
(grid.cover) is below the median of the populated cells and, when grid.cover has the
band, its WorldCover tree cover share is below 0.1. The hot_days layer has few distinct
values at city scale (a coarse climate grid), so many cells tie at the median; ties
count as hot. grid.cover is sampled at each grid.hazards cell centre.

Layer analysis.heat_priority: the top decile of the priority cells by residents, one
square polygon per 100 m cell.
"""

from __future__ import annotations

import math

from ..systems.common import percentile
from .common import Context, Missing, Numbers, Out, fmt, pct, populated_cells, receipts_of, value, write_layer

TREE_MAX = 0.1
LAYER = "analysis.heat_priority"


def run(ctx: Context) -> Out:
    out = Out()
    hz = ctx.grid("grid.hazards", ("population", "hot_days"))
    cover = ctx.grid("grid.cover", ("greenness",))
    has_tree = cover.has("land_cover:tree cover")
    rows = []
    for i, p, _, _ in populated_cells(hz, ctx.frame):
        lon, lat = hz.center(i)
        hot, green = hz.bands["hot_days"][i], cover.at("greenness", lon, lat)
        if hot != hot or green != green:
            continue
        tree = value(cover.at("land_cover:tree cover", lon, lat)) if has_tree else None
        rows.append((i, p, hot, green, tree))
    if not rows:
        raise Missing("no populated cell has both hot_days and greenness")
    hot_med = percentile([r[2] for r in rows], 50)
    green_med = percentile([r[3] for r in rows], 50)
    prio = [r for r in rows if r[2] >= hot_med and r[3] < green_med and (r[4] is None or r[4] < TREE_MAX)]
    total = sum(r[1] for r in rows)
    residents = sum(r[1] for r in prio)

    name = ctx.inp.name
    cell = hz.cell_m
    inputs = {"grid.hazards": hz.input, "grid.cover": cover.input}
    src = (f"the population and hot_days bands of PangeAI export_grid {', '.join(hz.input.receipt_ids)} and "
           f"the greenness{' and land cover' if has_tree else ''} bands of export_grid "
           f"{', '.join(cover.input.receipt_ids)}")
    rule = (f"populated {cell} m cells with hot_days >= the populated-cell median ({hot_med:.1f} days per year), "
            f"greenness < the populated-cell median ({green_med:.3f})"
            + (f" and tree cover share < {TREE_MAX}" if has_tree else ""))
    nums = Numbers(ctx, "heat", out)
    nums.add("hot_days.median", round(hot_med, 1), "days per year",
             f"The median hot_days value over the populated {cell} m cells of {name} is {hot_med:.1f} days per "
             f"year, from PangeAI export_grid {', '.join(hz.input.receipt_ids)}.",
             "median of hot_days over cells with population above 0", {"grid.hazards": hz.input})
    nums.add("greenness.median", round(green_med, 3), "index",
             f"The median greenness over the populated {cell} m cells of {name} is {green_med:.3f}, from PangeAI "
             f"export_grid {', '.join(cover.input.receipt_ids)}.",
             "median of greenness over cells with population above 0, sampled at grid.hazards cell centres",
             inputs)
    nums.add("priority.residents", round(residents), "residents",
             f"{fmt(residents)} residents of {name} live on {cell} m cells with at least the median "
             f"{hot_med:.1f} hot days per year and greenness below the median {green_med:.3f}"
             + (" and under 10 % tree cover" if has_tree else "") + f", from {src}.", rule, inputs)
    nums.add("priority.share", round(residents / total, 4) if total else 0.0, "share",
             f"{pct(residents / total if total else 0.0)} of the residents of {name} live on cooling priority "
             f"cells, from {src}.", rule, inputs)
    nums.add("priority.cells", len(prio), "cells",
             f"{len(prio)} populated {cell} m cells of {name} are cooling priority cells, from {src}.", rule, inputs)

    prio.sort(key=lambda r: -r[1])
    top = prio[:math.ceil(len(prio) / 10)]
    feats = []
    for i, p, hot, green, tree in top:
        w, s, e, n = hz.bounds(i)
        ring = [[round(w, 7), round(s, 7)], [round(e, 7), round(s, 7)], [round(e, 7), round(n, 7)],
                [round(w, 7), round(n, 7)], [round(w, 7), round(s, 7)]]
        feats.append({"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [ring]},
                      "properties": {"cell": i, "residents": round(p), "hot_days": round(hot, 1),
                                     "greenness": round(green, 3),
                                     "tree_cover_share": round(tree, 3) if tree is not None else None}})
    write_layer(ctx, out, LAYER, "Cooling priority cells (top decile by residents)", feats,
                receipts_of(*inputs.values()))
    return out
