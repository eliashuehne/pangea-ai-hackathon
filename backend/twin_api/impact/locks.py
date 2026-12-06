"""The brief's locks as hard constraints (docs/impact-model.md, section 4)."""
from __future__ import annotations

from .state import HAZARD_LABEL, HAZARDS, CityState

LOCKS = [
    ("everyone_stays", "Everyone stays", "Residents in the city add up to {pop:,}."),
    ("no_resident_in_zone", "No resident in a counted zone", "No resident in any of the five counted zones."),
    ("built_not_more_exposed", "Built area not more exposed",
     "Built area in cells that touch each counted zone at most the built area check_city counts in the zone today."),
    ("density_cap", "Density cap", "No receiving cell above {cap} residents per ha."),
    ("greener_than_today", "Greener than today",
     "Green land at least {green:,.1f} ha and biomass carbon at least {bio:,} t."),
]


def lock_info(state: CityState) -> list[dict]:
    m = state.modules
    fmt = {"pop": state.population, "cap": state.cap, "green": m["green_area"]["today"],
           "bio": m["biomass"]["today"]}
    return [{"key": k, "label": label, "rule": rule.format(**fmt)} for k, label, rule in LOCKS]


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


def kpi_lock_ok(row: dict, lock_results: dict) -> bool:
    lock = row["spec"].get("lock")
    if not lock or not row["available"]:
        return True
    key = lock["key"]
    if key == "no_resident_in_zone":
        return round(row["scenario"]) <= 0
    if key == "built_not_more_exposed":
        return round(row["scenario"]) <= round(row["today"])
    if key == "everyone_stays":
        return round(row["scenario"]) == lock["equals"]
    if key == "density_cap":
        return round(row["scenario"]) <= 0
    if key == "greener_than_today":
        d = row["spec"]["decimals"]
        return round(row["scenario"], d) >= round(row["today"], d)
    return lock_results.get(key, True)
