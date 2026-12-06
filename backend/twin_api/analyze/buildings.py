"""Buildings whose footprint centroid lies in a hazard zone, and their footprint area.

Footprints are the PangeAI export_features buildings (layer osm.buildings). The point
of a footprint is the mean of its outer ring's vertices (systems.common.geom_centroid);
the zones come from twin_api.analyze.common.HazardSampler. Footprint area is the
polygon area on a local equirectangular projection (systems.common.polygon_area_m2).
"""

from __future__ import annotations

from ..systems.common import geom_centroid, polygon_area_m2
from .common import Context, HazardSampler, Missing, Numbers, Out, fmt, write_layer, zone_title

LAYER = "analysis.buildings_at_risk"


def run(ctx: Context) -> Out:
    out = Out()
    sampler = HazardSampler(ctx)
    feats = ctx.features("osm.buildings")
    if not feats:
        raise Missing("osm.buildings has no footprints")
    count = {h: 0 for h in sampler.hazards}
    area = {h: 0.0 for h in sampler.hazards}
    any_count, any_area, total = 0, 0.0, 0
    at_risk = []
    for f in feats:
        g = f.get("geometry") or {}
        if g.get("type") not in ("Polygon", "MultiPolygon") or not g.get("coordinates"):
            continue
        total += 1
        hits, depth = sampler.sample(*geom_centroid(g))
        if not hits:
            continue
        a = polygon_area_m2(g)
        for h in hits:
            count[h] += 1
            area[h] += a
        any_count += 1
        any_area += a
        props = f.get("properties") or {}
        at_risk.append({"type": "Feature", "geometry": g, "properties": {
            "id": props.get("id") or f.get("id"),
            "hazards": hits,
            "flood_depth_m": round(depth, 3) if depth is not None else None,
            "footprint_m2": round(a, 1),
        }})

    b_in = ctx.feature_input("osm.buildings")
    grids = sampler.inputs()
    inputs = {**grids, "osm.buildings": b_in}
    name = ctx.inp.name
    grid_ids = ", ".join(r for i in grids.values() for r in i.receipt_ids)
    src = (f"PangeAI export_features {', '.join(b_in.receipt_ids)} footprints sampled on "
           f"export_grid {grid_ids}")
    method = "footprint centroid (outer ring vertex mean) sampled on the hazard grids; " + sampler.method()
    nums = Numbers(ctx, "buildings", out)
    nums.add("total.count", total, "buildings",
             f"The buildings layer of {name} holds {fmt(total)} footprints, from PangeAI export_features "
             f"{', '.join(b_in.receipt_ids)}.", "count of polygon footprints", {"osm.buildings": b_in})
    for h in sampler.hazards:
        title = zone_title(h)
        nums.add(f"{h}.count", count[h], "buildings",
                 f"{fmt(count[h])} of {fmt(total)} buildings in {name} have their centroid in the {title} "
                 f"zone, from {src}.", method, inputs)
        nums.add(f"{h}.footprint_m2", round(area[h]), "m2",
                 f"The buildings of {name} with their centroid in the {title} zone cover "
                 f"{fmt(area[h])} m2 of footprint, from {src}.", method + "; footprint area summed", inputs)
    nums.add("any_zone.count", any_count, "buildings",
             f"{fmt(any_count)} of {fmt(total)} buildings in {name} have their centroid in at least one of "
             f"the zones {', '.join(sampler.hazards)}, from {src}.", method, inputs)
    nums.add("any_zone.footprint_m2", round(any_area), "m2",
             f"The buildings of {name} in at least one hazard zone cover {fmt(any_area)} m2 of footprint, "
             f"from {src}.", method + "; footprint area summed", inputs)

    receipts = out.numbers[-1]["source"]["receipt_ids"]
    write_layer(ctx, out, LAYER, "Buildings in a hazard zone", at_risk, receipts)
    return out
