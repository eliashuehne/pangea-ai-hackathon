"""Access to parks, park area per resident and trees per resident.

Green access proxy after WHO Regional Office for Europe (2017), "Urban green spaces: a
brief for action": a public green space of at least 0.5 ha within 300 m of home (WHO
names 0.5 to 1 ha; twin_api.plan.green_access uses 1 ha on land cover, this module the
lower bound on mapped parks). Parks are the open-data osm.parks polygons; a park's area
is its polygon area (holes removed) on a local equirectangular projection. Residents of
each populated 100 m cell of grid.hazards count when the straight line from the cell
centre to the nearest qualifying park edge is at most 300 m, or the centre lies inside a
park. The walking route is longer than the straight line, so this overstates access.

Park area and tree count per resident use the parks (by vertex mean) and trees that lie
on a 100 m cell of grid.hazards with population data, divided by the residents of the
population band.
"""

from __future__ import annotations

from ..systems.common import geom_centroid, polygon_area_m2
from .common import (Context, Missing, Numbers, Out, PolygonIndex, feature_point, fmt, pct,
                     populated_cells, share_within)

MIN_HA = 0.5
WALK_M = 300.0


def _inside(grid, lon: float, lat: float) -> bool:
    v = grid.at("population", lon, lat)
    return v == v


def run(ctx: Context) -> Out:
    out = Out()
    hz = ctx.grid("grid.hazards", ("population",))
    parks = [f for f in ctx.features("osm.parks")
             if (f.get("geometry") or {}).get("type") in ("Polygon", "MultiPolygon")]
    if not parks:
        raise Missing("osm.parks has no polygons")
    pk_in = ctx.feature_input("osm.parks")
    name = ctx.inp.name
    nums = Numbers(ctx, "green", out)
    inputs = {"grid.hazards": hz.input, "osm.parks": pk_in}
    hsrc = (f"the population band of PangeAI export_grid {', '.join(hz.input.receipt_ids)} and open-data "
            f"parks ({', '.join(pk_in.receipt_ids)})")

    areas = [(f["geometry"], polygon_area_m2(f["geometry"])) for f in parks]
    big = [g for g, a in areas if a >= MIN_HA * 1e4]
    cells = populated_cells(hz, ctx.frame)
    total_pop = sum(p for _, p, _, _ in cells)
    if big:
        index = PolygonIndex(big, ctx.frame, 300.0)
        within, total = share_within(cells, lambda x, y: index.distance(x, y, WALK_M))
        share = within / total if total else 0.0
        how = (f"straight line from each populated {hz.cell_m} m cell centre to the nearest osm.parks polygon of at "
               f"least {MIN_HA} ha, at most {WALK_M:.0f} m (WHO 2017 green space proxy, straight-line)")
        nums.add("park_300m.residents", round(within), "residents",
                 f"{fmt(within)} residents of {name} live within 300 m in a straight line of a park of at "
                 f"least 0.5 ha, from {hsrc}.", how, inputs)
        nums.add("park_300m.share", round(share, 4), "share",
                 f"{pct(share)} of the residents of {name} live within 300 m in a straight line of a park of "
                 f"at least 0.5 ha, from {hsrc}.", how, inputs)
    else:
        out.skipped.append(f"green: no park of at least {MIN_HA} ha in osm.parks")

    city = [a for g, a in areas if _inside(hz, *geom_centroid(g))]
    nums.add("parks.count", len(city), "parks",
             f"{len(city)} open-data park polygons ({', '.join(pk_in.receipt_ids)}) lie in {name}, "
             f"{sum(1 for a in city if a >= MIN_HA * 1e4)} of them at least 0.5 ha.",
             "osm.parks polygons whose vertex mean lies on a grid.hazards cell with population data", inputs)
    if total_pop:
        per = sum(city) / total_pop
        nums.add("park_area_per_resident", round(per, 2), "m2 per resident",
                 f"Parks in {name} cover {fmt(sum(city))} m2, {per:.2f} m2 per resident, from {hsrc}.",
                 "sum of osm.parks polygon areas in the city divided by the population band total", inputs)

    try:
        trees = ctx.features("osm.trees")
    except Missing as exc:
        out.skipped.append(f"green: trees per resident: {exc}")
        return out
    tr_in = ctx.feature_input("osm.trees")
    n = 0
    for f in trees:
        pt = feature_point(f)
        if pt and _inside(hz, *pt):
            n += 1
    if total_pop:
        tinputs = {"grid.hazards": hz.input, "osm.trees": tr_in}
        nums.add("trees.count", n, "trees",
                 f"The open-data tree layer ({', '.join(tr_in.receipt_ids)}) maps {fmt(n)} trees in {name}.",
                 "osm.trees points on a grid.hazards cell with population data", tinputs)
        nums.add("trees_per_resident", round(n / total_pop, 4), "trees per resident",
                 f"{name} has {n / total_pop:.3f} mapped trees per resident: {fmt(n)} open-data trees "
                 f"({', '.join(tr_in.receipt_ids)}) over {fmt(total_pop)} residents of PangeAI export_grid "
                 f"{', '.join(hz.input.receipt_ids)}.",
                 "osm.trees points in the city divided by the population band total; mapped trees only",
                 tinputs)
    return out
