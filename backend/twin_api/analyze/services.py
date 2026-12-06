"""Essential services in hazard zones, and residents near a school or a hospital.

Services are the open-data osm.amenities points with properties.category hospital,
school, fire_station or shelter (a polygon counts by its vertex mean). Each is tagged
with the hazard zones that hold it (twin_api.analyze.common.HazardSampler).

Access: residents of each populated 100 m cell of grid.hazards count as within reach
when the straight-line distance from the cell centre to the nearest school (hospital)
is at most 1.2 km. 1.2 km is a 15-minute walk at 4.8 km/h; the real walking route is
longer than the straight line (blocks, the river bed, rail lines, motorways), so this
proxy overstates access. Schools and hospitals outside the boundary count when the
layer holds them.
"""

from __future__ import annotations

from .common import (Context, HazardSampler, Missing, Numbers, Out, PointIndex, feature_point, fmt,
                     pct, populated_cells, receipts_of, share_within, write_layer, zone_title)

CATEGORIES = {"hospital": "hospitals", "school": "schools", "fire_station": "fire stations",
              "shelter": "shelters"}
ACCESS = ("school", "hospital")
WALK_M = 1200.0
LAYER = "analysis.services_at_risk"


def run(ctx: Context) -> Out:
    out = Out()
    sampler = HazardSampler(ctx)
    hz = ctx.grid("grid.hazards", ("population",))
    feats = ctx.features("osm.amenities")
    am_in = ctx.feature_input("osm.amenities")
    by_cat: dict[str, list[tuple[float, float, dict]]] = {c: [] for c in CATEGORIES}
    for f in feats:
        props = f.get("properties") or {}
        cat = props.get("category")
        pt = feature_point(f)
        if cat in by_cat and pt:
            by_cat[cat].append((pt[0], pt[1], props))
    if not any(by_cat.values()):
        raise Missing("osm.amenities has no hospital, school, fire_station or shelter")

    name = ctx.inp.name
    nums = Numbers(ctx, "services", out)
    at_risk = []
    counts = {c: {h: 0 for h in sampler.hazards} for c in CATEGORIES}
    for cat, items in by_cat.items():
        for lon, lat, props in items:
            hits, depth = sampler.sample(lon, lat)
            for h in hits:
                counts[cat][h] += 1
            if hits:
                at_risk.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
                                "properties": {"category": cat, "name": props.get("name"),
                                               "osm_id": props.get("osm_id") or props.get("id"),
                                               "hazards": hits,
                                               "flood_depth_m": round(depth, 3) if depth is not None else None}})

    grids = sampler.inputs() or {"grid.hazards": hz.input}
    inputs = {**grids, "osm.amenities": am_in}
    grid_ids = ", ".join(r for i in grids.values() for r in i.receipt_ids)
    src = f"open-data amenities ({', '.join(am_in.receipt_ids)}) sampled on PangeAI export_grid {grid_ids}"
    method = "amenity point sampled on the hazard grids; " + sampler.method()
    for cat, label in CATEGORIES.items():
        n = len(by_cat[cat])
        if not n:
            out.skipped.append(f"services: no {cat} in osm.amenities")
            continue
        nums.add(f"{cat}.count", n, label,
                 f"The open-data amenities layer ({', '.join(am_in.receipt_ids)}) lists {n} {label} for {name}.",
                 f"count of osm.amenities with category {cat}", {"osm.amenities": am_in})
        for h in sampler.hazards:
            nums.add(f"{cat}.{h}.count", counts[cat][h], label,
                     f"{counts[cat][h]} of {n} {label} in {name} lie inside the {zone_title(h)} zone, "
                     f"from {src}.", method, inputs)

    cells = populated_cells(hz, ctx.frame)
    pop_inputs = {"grid.hazards": hz.input, "osm.amenities": am_in}
    for cat in ACCESS:
        if not by_cat[cat]:
            out.skipped.append(f"services: access to the nearest {cat}: no {cat} in osm.amenities")
            continue
        index = PointIndex([ctx.frame.xy(lon, lat) for lon, lat, _ in by_cat[cat]], 400.0)
        within, total = share_within(cells, lambda x, y, ix=index: ix.nearest(x, y, WALK_M))
        share = within / total if total else 0.0
        how = (f"straight line from each populated {hz.cell_m} m cell centre of grid.hazards to the nearest "
               f"osm.amenities {cat}, at most {WALK_M:.0f} m (15-minute walk at 4.8 km/h, straight-line proxy)")
        hsrc = (f"the population band of PangeAI export_grid {', '.join(hz.input.receipt_ids)} and open-data "
                f"amenities ({', '.join(am_in.receipt_ids)})")
        nums.add(f"{cat}.within_1200m.residents", round(within), "residents",
                 f"{fmt(within)} residents of {name} live within 1.2 km in a straight line of a "
                 f"{cat.replace('_', ' ')}, from {hsrc}.", how, pop_inputs)
        nums.add(f"{cat}.within_1200m.share", round(share, 4), "share",
                 f"{pct(share)} of the residents of {name} live within 1.2 km in a straight line of a "
                 f"{cat.replace('_', ' ')}, from {hsrc}.", how, pop_inputs)

    write_layer(ctx, out, LAYER, "Essential services in a hazard zone", at_risk, receipts_of(*inputs.values()))
    return out
