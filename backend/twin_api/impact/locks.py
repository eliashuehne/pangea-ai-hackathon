"""The brief's locks as hard constraints (docs/impact-model.md, section 4)."""
from __future__ import annotations

from .state import HAZARD_LABEL, HAZARDS, CityState

LOCKS = [
    ("everyone_stays", "Everyone stays", "Residents in the city add up to {pop:,}."),
    ("no_resident_in_zone", "No resident in a counted zone", "No resident in any of the five counted zones."),
    ("built_not_more_exposed", "Built area not more exposed",
     "Built area in cells that touch each counted zone at most the built area check_city counts in the zone today."),
    ("exposure_not_above_plan", "Not more exposed than {plan}",
     "Residents and built area in cells that touch each counted zone at most as in {plan}, the housing plan "
     "in plan/."),
    ("density_cap", "Density cap", "No receiving cell above {cap} residents per ha."),
    ("greener_than_today", "Greener than today",
     "Green land at least {green:,.1f} ha and biomass carbon at least {bio:,} t."),
]


def plan_name(state: CityState) -> str:
    """The housing plan the state was read from, by its version in plan/plan_meta.json ("plan v0e")."""
    version = state.plan_meta.get("version")
    return f"plan {version}" if version else "the housing plan"


def lock_info(state: CityState) -> list[dict]:
    m = state.modules
    fmt = {"pop": state.population, "cap": state.cap, "green": m["green_area"]["today"],
           "bio": m["biomass"]["today"], "plan": plan_name(state)}
    return [{"key": k, "label": label.format(**fmt), "rule": rule.format(**fmt)} for k, label, rule in LOCKS]


def check(state: CityState, values: dict) -> list[dict]:
    """values: key -> reported row (today, plan, scenario) from kpis.report."""
    v = {k: r for k, r in values.items()}
    out = []
    total = round(v["residents.total"]["scenario"])
    out.append({"key": "everyone_stays", "ok": total == state.population, "value": total,
                "limit": state.population,
                "detail": (f"Residents add up to {total:,}." if total == state.population else
                           f"Residents add up to {total:,}, not {state.population:,}.")})
    in_zone = {h: v[f"zone_residents.{h}"]["scenario"] for h in HAZARDS}
    worst = max(in_zone, key=in_zone.get)
    zone_total = round(sum(max(0.0, x) for x in in_zone.values()))
    out.append({"key": "no_resident_in_zone", "ok": zone_total == 0, "value": zone_total, "limit": 0,
                "detail": ("No resident in a counted zone." if zone_total == 0 else
                           f"{zone_total:,} residents in counted zones, most in the {HAZARD_LABEL[worst]}.")})
    over = []
    for h in HAZARDS:
        row = v[f"zone_built_m2.{h}"]
        if round(row["scenario"]) > round(row["today"]):
            over.append((h, row["scenario"], row["today"]))
    river = v["zone_built_m2.flood_river"]
    if over:
        h, sc, td = over[0]
        detail = (f"Built area in cells that touch the {HAZARD_LABEL[h]} {round(sc):,} m2, more than the "
                  f"{round(td):,} m2 check_city counts in the zone today.")
        out.append({"key": "built_not_more_exposed", "ok": False, "value": round(sc), "limit": round(td),
                    "detail": detail})
    else:
        out.append({"key": "built_not_more_exposed", "ok": True, "value": round(river["scenario"]),
                    "limit": round(river["today"]),
                    "detail": (f"Built area in cells that touch the river zone {round(river['scenario']):,} m2, "
                               f"check_city counts {round(river['today']):,} m2 in the zone today; no counted "
                               "zone has more than today.")})
    out.append(_against_plan(v, plan_name(state)))
    n_over = round(v["density.cells_over_cap"]["scenario"])
    out.append({"key": "density_cap", "ok": n_over == 0, "value": n_over, "limit": 0,
                "detail": (f"No receiving cell above {state.cap} per ha." if n_over == 0 else
                           f"{n_over} receiving cells above {state.cap} per ha.")})
    g, b = v["green.area_ha"], v["green.biomass_t"]
    g_ok = round(g["scenario"], 1) >= round(g["today"], 1)
    b_ok = round(b["scenario"]) >= round(b["today"])
    detail = f"Green land {g['scenario']:,.1f} ha, today {g['today']:,.1f} ha; biomass {round(b['scenario']):,} t, today {round(b['today']):,} t."
    out.append({"key": "greener_than_today", "ok": g_ok and b_ok, "value": round(g["scenario"], 1),
                "limit": round(g["today"], 1), "detail": detail})
    return out


def _against_plan(v: dict, plan: str) -> dict:
    """Lock exposure_not_above_plan: residents and built area per counted zone at most as in the
    housing plan the state was read from (plan/cells.csv; ``plan`` names it), both by the cell rule
    of kpis (every cell that touches the zone). built_not_more_exposed compares with today, which
    has far more in the zones, so it cannot catch a scenario that builds in a zone the plan has
    emptied."""
    above = []
    for h in HAZARDS:
        for pre, what, unit in (("zone_residents", "Residents", "residents"), ("zone_built_m2", "Built area", "m2")):
            row = v[f"{pre}.{h}"]
            if above_plan(row):
                above.append((h, what, unit, row["scenario"], row["plan"]))
    if above:
        h, what, unit, sc, pl = above[0]
        more = f" {len(above) - 1} other zone values are above the plan too." if len(above) > 1 else ""
        return {"key": "exposure_not_above_plan", "ok": False, "value": round(sc), "limit": round(pl),
                "detail": (f"{what} in cells that touch the {HAZARD_LABEL[h]} {round(sc):,} {unit}, more than the "
                           f"{round(pl):,} {unit} of {plan}.{more}")}
    river = v["zone_built_m2.flood_river"]
    return {"key": "exposure_not_above_plan", "ok": True, "value": round(river["scenario"]),
            "limit": round(river["plan"]),
            "detail": (f"Built area in cells that touch the river zone {round(river['scenario']):,} m2, {plan} "
                       f"{round(river['plan']):,} m2; no counted zone has more residents or built area than in "
                       f"{plan}.")}


def above_plan(row: dict) -> bool:
    """A zone parameter above its value in the housing plan (rounded as reported)."""
    return row["plan"] is not None and round(row["scenario"]) > round(row["plan"])


def kpi_lock_ok(row: dict, lock_results: dict) -> bool:
    lock = row["spec"].get("lock")
    if not lock or not row["available"]:
        return True
    key = lock["key"]
    # the zone parameters also hold the lock exposure_not_above_plan
    if key == "no_resident_in_zone":
        return round(row["scenario"]) <= 0 and not above_plan(row)
    if key == "built_not_more_exposed":
        return round(row["scenario"]) <= round(row["today"]) and not above_plan(row)
    if key == "everyone_stays":
        return round(row["scenario"]) == lock["equals"]
    if key == "density_cap":
        return round(row["scenario"]) <= 0
    if key == "greener_than_today":
        d = row["spec"]["decimals"]
        return round(row["scenario"], d) >= round(row["today"], d)
    return lock_results.get(key, True)
