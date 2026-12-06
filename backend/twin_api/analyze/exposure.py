"""Residents and built surface in each hazard zone, from the grid.hazards export.

The measure is twin_api.grid.exposure (people band x zone share band, summed over the
100 m cells: check_city's own measure), so the CLI and the worker share one
implementation. Each residents number is compared with check_city's residents_in_zone
for the same hazard when the revision has it; the difference is written into the text.
"""

from __future__ import annotations

from ..grid import COMPARED, exposure
from .common import Context, Missing, Numbers, Out, fmt, zone_title

METHOD = ("twin_api.grid.exposure: sum over {cell} m cells of the population band (people per cell) "
          "times the zone share band, from PangeAI export_grid")


def cross_check(ctx: Context, number_id: str, ours: float, unit: str) -> tuple[str, dict]:
    """Text tail and source fields comparing a value with the check_city number of the revision."""
    check = ctx.check_value(number_id)
    if check is None or not isinstance(check.get("value"), (int, float)):
        return "", {}
    diff = ours - check["value"]
    rel = f" ({diff / check['value'] * 100:+.1f} %)" if check["value"] else ""
    note = (f"; check_city {check.get('call_id')} reports {fmt(check['value'])}{unit}, "
            f"a difference of {diff:+,.0f}{unit}{rel}")
    return note, {"cross_check": {"number_id": check["id"], "value": check["value"],
                                  "call_id": check.get("call_id"), "difference": round(diff)}}


def run(ctx: Context) -> Out:
    out = Out()
    grid = ctx.grid("grid.hazards", ("population", "built_surface"))
    present = [h for h in COMPARED if grid.has(h)]
    if not present:
        raise Missing("grid.hazards has none of the zone bands " + ", ".join(COMPARED))
    names = list(grid.bands)
    res = exposure(names, [grid.bands[n] for n in names], present)
    name, cid = ctx.inp.name, (grid.input.receipt_ids or ["?"])[0]
    cell = grid.cell_m
    src = f"PangeAI export_grid {cid} at {cell} m"
    nums = Numbers(ctx, "exposure", out)
    inputs = {"grid.hazards": grid.input}

    note, extra = cross_check(ctx, "today.population.residents", res["population_total"], "")
    nums.add("population.residents", res["population_total"], "residents",
             f"The population band of {src} sums to {fmt(res['population_total'])} residents in {name}{note}.",
             "sum of the population band", inputs, **extra)
    for band in present:
        hazard = band.split(":")[0]
        title = zone_title(hazard)
        per = res["per_hazard"][band]
        residents = per["residents_in_zone"]
        note, extra = cross_check(ctx, f"today.{hazard}.residents_in_zone", residents, "")
        nums.add(f"{hazard}.residents", residents, "residents",
                 f"{fmt(residents)} residents of {name} live in the {title} zone, from the population and "
                 f"{band} bands of {src}{note}.", f"{METHOD.format(cell=cell)}; zone band {band}",
                 inputs, **extra)
        note, extra = cross_check(ctx, f"today.{hazard}.built_m2_in_zone", per["built_m2_in_zone"], " m2")
        nums.add(f"{hazard}.built_m2", per["built_m2_in_zone"], "m2",
                 f"{fmt(per['built_m2_in_zone'])} m2 of built surface in {name} lie in the {title} zone, "
                 f"from the built_surface and {band} bands of {src}{note}.",
                 f"sum over {cell} m cells of built_surface (m2 per cell) times {band}", inputs, **extra)
    zones = ", ".join(b.split(":")[0] for b in present)
    nums.add("any_zone.residents_lower", res["residents_in_any_zone_lower"], "residents",
             f"At least {fmt(res['residents_in_any_zone_lower'])} residents of {name} live in at least one "
             f"of the zones {zones}, counting each {cell} m cell's largest zone share, from {src}.",
             "sum over cells of population times the largest zone share (zones fully overlapping)", inputs)
    nums.add("any_zone.residents_upper", res["residents_in_any_zone_upper"], "residents",
             f"At most {fmt(res['residents_in_any_zone_upper'])} residents of {name} live in at least one "
             f"of the zones {zones}, counting each {cell} m cell's zone shares added up to at most 1, from {src}.",
             "sum over cells of population times min(1, sum of zone shares) (zones not overlapping)", inputs)
    nums.add("outside_zones.residents", res["residents_outside_all_zones"], "residents",
             f"{fmt(res['residents_outside_all_zones'])} residents of {name} live on {cell} m cells with no "
             f"share in any of the zones {zones}, from {src}.",
             "sum of population over cells where every zone share is 0", inputs)
    nums.add("outside_zones.built_m2", res["built_m2_outside_all_zones"], "m2",
             f"{fmt(res['built_m2_outside_all_zones'])} m2 of built surface in {name} lie on {cell} m cells "
             f"with no share in any of the zones {zones}, from {src}.",
             "sum of built_surface over cells where every zone share is 0", inputs)
    return out
