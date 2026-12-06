"""The parameters of the impact model (docs/impact-model.md, section 3).

Each parameter follows the rule of the module that owns it. Today and plan come from
that module's own output where it has one; the scenario is the plan value plus the
change the 100 m model computes:

    scenario = module plan value + (model scenario - model plan)

``calibration`` reports the module's value next to the model's value on the unchanged
plan, so the size of the 100 m approximation is visible. Sum parameters are kept as
per-cell terms: a scenario changes only its changed cells, so the change is summed over
those cells (delta evaluation). Green access and shelter reach keep per-cell coverage
counts and change only within the radius around a changed green space or site.
"""
from __future__ import annotations

import json
import math
from functools import lru_cache

from . import phase2 as P2
from .state import (C_BUILDINGS, C_CHECK, C_CITY_READ, C_GRID, C_GRID50, C_HEIGHT, C_LAND,
                    C_LIST_LAYERS, C_PLACE, C_RAIL, C_ROADS, C_TILES, HAZARD_LABEL, HAZARDS,
                    CityState, components)

GROUPS = [
    ("safety", "Safety", False),
    ("population", "Population", True),
    ("green", "Green", True),
    ("heat", "Heat", True),
    ("energy", "Energy", True),
    ("mobility", "Mobility", True),
    ("emergency", "Emergency", True),
    ("services", "Services", True),
    ("construction", "Construction", True),
]
WEIGHTED = [g for g, _, w in GROUPS if w]


def _spec(key, group, label, unit, better, phase, receipts, decimals, lock=None, assumptions=(),
          anchor=None, module=None, note=None, definition=None):
    return {"key": key, "group": group, "label": label, "unit": unit, "better": better,
            "phase": phase, "receipt_ids": list(receipts), "decimals": decimals, "lock": lock,
            "assumption_keys": list(assumptions), "anchor": anchor, "module": module, "note": note,
            "definition": definition}


# Parameters that are shown but not scored: the mean move distance (relocation.residents
# already scores the move) and the locks with a fixed value.
UNSCORED = {"relocation.mean_m", "residents.total", "density.cells_over_cap", "build.embodied_co2_t"}


@lru_cache(maxsize=1)
def register() -> dict:
    """The numbers register (data/numbers.json under the fixture source's root) by id."""
    reg = json.loads((P2.data_root() / "data/numbers.json").read_text(encoding="utf-8"))
    entries = reg.get("numbers", reg)
    if isinstance(entries, dict):
        entries = list(entries.values())
    return {e["id"]: e for e in entries if isinstance(e, dict) and "id" in e}


def register_value(rid: str) -> tuple[float, str]:
    """Value and call id of a register entry."""
    e = register().get(rid)
    if e is None:
        raise RuntimeError(f"register entry {rid} is missing")
    return float(e["value"]), e["call_id"]


@lru_cache(maxsize=8)
def register_today(project_id: str) -> dict:
    """Residents and built area per counted zone today, as check_city counts them (zone share of
    each cell), from the numbers register: ids ``<project>.today.<hazard>.residents_in_zone`` and
    ``.built_m2_in_zone``. Returns {(hazard, "residents" | "built_m2"): (value, register id)}."""
    by_id = register()
    out = {}
    for h in HAZARDS:
        for kind, suffix in (("residents", "residents_in_zone"), ("built_m2", "built_m2_in_zone")):
            rid = f"{project_id}.today.{h}.{suffix}"
            e = by_id.get(rid)
            if e is None or e.get("call_id") != C_CHECK:
                raise RuntimeError(f"register entry {rid} with call {C_CHECK} is missing")
            out[(h, kind)] = (float(e["value"]), rid)
    return out


def _zone_definition(state, h, kind):
    _, rid = register_today(state.project_id)[(h, kind)]
    what = "residents" if kind == "residents" else "built area (GHSL 2025 footprint)"
    return (f"Today: {what} in the {HAZARD_LABEL[h]} as check_city counts it, the zone share of each "
            f"cell (call {C_CHECK}, register id {rid}). Plan and scenario: all {what} of every 100 m "
            "cell that touches the zone, a stricter rule that counts more than check_city; the plan "
            "has 0 by both rules.")


def specs(state: CityState) -> list[dict]:
    m = state.modules
    reg = register_today(state.project_id)
    out = []
    for h in HAZARDS:
        out.append(_spec(f"zone_residents.{h}", "safety", f"Residents in cells that touch the {HAZARD_LABEL[h]}",
                         "residents", "lower", 1, [C_GRID, C_LIST_LAYERS, C_CHECK], 0,
                         lock={"key": "no_resident_in_zone", "max": 0},
                         definition=_zone_definition(state, h, "residents")))
    for h in HAZARDS:
        # the lock compares the cell rule (an upper bound) with check_city's count today
        out.append(_spec(f"zone_built_m2.{h}", "safety", f"Built area in cells that touch the {HAZARD_LABEL[h]}",
                         "m2", "lower", 1, [C_GRID, C_LIST_LAYERS, C_CHECK], 0,
                         lock={"key": "built_not_more_exposed", "max": round(reg[(h, "built_m2")][0])},
                         definition=_zone_definition(state, h, "built_m2")))
    out += [
        _spec("residents.total", "population", "Residents in the city", "residents", "equal", 1,
              [C_GRID, C_CHECK], 0, lock={"key": "everyone_stays", "equals": state.population}),
        _spec("relocation.residents", "population", "Residents the scenario makes move", "residents",
              "lower", 1, [C_GRID, C_LAND], 0),
        _spec("relocation.mean_m", "population", "Mean move distance of those residents", "m", "lower", 1,
              [C_GRID, C_LAND], 0),
        _spec("density.cells_over_cap", "population",
              f"Receiving cells above {state.cap} residents per ha", "cells", "lower", 1,
              [C_GRID, C_LAND], 0, lock={"key": "density_cap", "max": 0}),
        _spec("green.area_ha", "green", "Green land in the city", "ha", "higher", 1,
              [C_CITY_READ, C_LAND, C_PLACE], 1, lock={"key": "greener_than_today", "min": m["green_area"]["today"]},
              anchor="green_area", module="twin_api.plan.green_balance",
              note="today from read_sites on the city boundary, the change from the 100 m land cover grid with "
                   "edge cells weighted to the official city area, as plan.green_balance does"),
        _spec("green.biomass_t", "green", "Carbon in above-ground biomass (t C)", "t", "higher", 1,
              [C_CITY_READ, C_LAND], 0, lock={"key": "greener_than_today", "min": m["biomass"]["today"]},
              anchor="biomass", module="twin_api.plan.green_balance",
              note="new green cells take the median biomass per green hectare of today's cells with the same "
                   "use (analogs in plan/green_balance.json); cleared cells lose their biomass"),
        _spec("green_access.share", "green", "Share of residents within 300 m of a green space of at least 1 ha",
              "share", "higher", 1, [C_GRID, C_LAND] + C_TILES, 4,
              anchor="green_access", module="twin_api.plan.green_access",
              note="100 m cells with public green share of at least 0.5 against the module's 20 m cells; "
                   "green outside the city is not in the 100 m grid; straight line between cell centres"),
        _spec("heat.residents_in_heat_cells", "heat", "Residents in heat cells", "residents", "lower", 1,
              [C_GRID, C_LAND], 0, anchor="heat", module="twin_api.systems.shade",
              note="rule of systems/shade_config.json on the plan's residents per cell (plan/cells.csv); the "
                   "module spreads each district's residents over its cells; today is the model's value"),
        _spec("energy.cooling_peak_mw", "energy", "Peak cooling demand at 46.8 C", "MW", "lower", 1,
              [C_GRID, C_HEIGHT, C_BUILDINGS], 1, anchor="energy", module="twin_api.systems.energy",
              note="H x (46.8 C - 18 C) / EER with kept and new floor area (systems/config.json); today is "
                   "the same rule on today's floor area"),
        _spec("energy.solar_yield_gwh", "energy", "Yearly yield of rooftop and ground solar", "GWh", "higher", 1,
              [C_GRID, C_LAND, C_BUILDINGS], 1, anchor="solar", module="twin_api.systems.energy",
              note="the module counts OSM building footprints, the model the GHSL built surface of each cell",
              definition=("Yield per kWp: solar_pvout of each 100 m cell (Global Solar Atlas through the toolkit, "
                          "call 28b471bd4bc88dc6) times 365.25 days, so the yield per kWp varies by cell. "
                          "Rooftops by the rule of systems/energy.py (29.4 % of the roof usable, 0.2 kWp per m2) "
                          "on the built surface of each cell outside the counted zones; the scenario adds the "
                          "model's change to the module's plan value. Ground fields: the plan's fields with their "
                          "module yield; a placed field yields its size in kWp times the mean solar_pvout of its "
                          "cells. Fields stand where the ground solar rule of systems/energy.py allows them. "
                          "Planner fields may also stand on bare land and paved yards in inhabited cells; the "
                          "plan's energy system uses only cells with at most 1 resident.")),
        _spec("transit.share_400m", "mobility", "Share of residents within 400 m of a metro or tram line",
              "share", "higher", 1, [C_GRID, C_RAIL], 4, anchor="transit", module="twin_api.systems.transit",
              note="four 50 m samples per cell against the metro and tram lines, as the module does for today; "
                   "the module spreads each district's residents evenly over the district for the plan"),
        _spec("shelter.share_500m", "emergency", "Share of residents within a 500 m walk of a shelter",
              "share", "higher", 1, [C_GRID, C_GRID50, C_ROADS, C_BUILDINGS] + m["shelter"]["receipts"], 4,
              anchor="shelter", module="twin_api.systems.shelters",
              note="straight line from the cell centre to the nearest site on cells outside every counted zone, "
                   "an upper bound of the module's walk on safe streets"),
        _spec("build.new_floor_m2", "construction", "Floor area to build for residents who move", "m2",
              "lower", 1, [C_GRID, C_HEIGHT, C_BUILDINGS], 0, anchor="build", module="twin_api.systems.energy",
              note="every resident who moves gets today's floor area of all uses per resident (systems.energy)"),
    ]
    out += phase2_specs(state)
    for sp in out:
        sp["scored"] = (sp["group"] in WEIGHTED and sp["key"] not in UNSCORED
                        and sp["better"] in ("higher", "lower"))
    return out


PHASE2 = [
    ("heat.residents_near_park_cooling", "heat", "residents", "higher",
     ["park_cooling_distance_m", "park_cooling_min_area_ha"]),
    ("transit.north_south", "mobility", "residents", "none", []),
    ("shelter.capacity_gap", "emergency", "residents", "lower", []),
    ("park_exit.longest_m", "emergency", "m", "lower", []),
    ("services.school_share", "services", "share", "higher", ["school_walk_radius_m"]),
    ("services.health_share", "services", "share", "higher", ["health_walk_radius_m"]),
    ("services.fire_share", "services", "share", "higher", ["fire_response_radius_m"]),
    ("build.embodied_co2_t", "construction", "t", "lower", [P2.CO2_KEY]),
]


def _p2_label(key: str) -> tuple[str, str | None]:
    """Label and definition of a phase 2 parameter, with the values of data/impact/assumptions.json."""
    a = P2.assumption
    if key == "heat.residents_near_park_cooling":
        d, ha = a("park_cooling_distance_m"), a("park_cooling_min_area_ha")
        if d is None or ha is None:
            return "Residents within the cooling distance of a large park", None
        return (f"Residents within {d:g} m of a green space of {ha:g} ha or more",
                f"Parks of more than {ha:g} ha cool by 1 to 2 degrees C up to {d:g} m from their edge (Aram et al. "
                "2019). Green spaces as in green access (public green share of the cell at least 0.5, cells joined "
                "by 8-connectivity), straight-line distance from the cell centre. Smaller parks also cool, so the "
                "count understates their effect.")
    if key == "services.school_share":
        r = a("school_walk_radius_m")
        n = len(P2.points("school")) if P2.services() is not None else 0
        if r is None:
            return "Share of residents within the walk radius of a school", None
        return (f"Share of residents within {r:g} m of a school (all {n} schools, overstates primary school access)",
                f"All {n} OpenStreetMap points with amenity=school inside the city (data/impact/services.geojson, "
                "(c) OpenStreetMap contributors). They include secondary schools and vocational centres, so the "
                f"share overstates access to a primary school. Radius {r:g} m for primary schools (Spanish urban "
                "sustainability indicator CHS.07.41), straight line from the cell centre.")
    if key == "services.health_share":
        r = a("health_walk_radius_m")
        n = len(P2.points("primary_care")) if P2.services() is not None else 0
        if r is None:
            return "Share of residents within the walk radius of a health centre", None
        return (f"Share of residents within {r:g} m of a public primary care centre ({n} centres)",
                f"The {n} OpenStreetMap health points named Centre de Salut, Centro de Salud or Consultori "
                "(data/impact/services.geojson, (c) OpenStreetMap contributors); hospitals and private clinics "
                f"are left out. Radius {r:g} m for a centro de salud (indicator CHS.07.41), straight line from "
                "the cell centre.")
    if key == "services.fire_share":
        return "Share of residents within the response radius of a fire station", None
    if key == "build.embodied_co2_t":
        v = a(P2.CO2_KEY)
        return ("Embodied carbon of the floor area to build",
                None if v is None else
                f"Floor area to build times {v:g} kg CO2e per m2 of gross floor area for new residential buildings "
                "(Roeck et al. 2020). Not scored: it follows the floor area to build, which is scored.")
    return {
        "transit.north_south": "Residents north and south of the river cut",
        "shelter.capacity_gap": "Residents in catchments without covered space",
        "park_exit.longest_m": "Longest walk out of a park in the river zone",
    }[key], None


def phase2_specs(state: CityState) -> list[dict]:
    p2 = P2.load(state)
    out = []
    for key, group, unit, better, assumptions in PHASE2:
        label, definition = _p2_label(key)
        anchor = module = note = None
        if key == "build.embodied_co2_t":
            anchor, module = "build_co2", "twin_api.systems.energy"
            note = "the floor area to build of systems.energy times the embodied carbon per m2"
        s = _spec(key, group, label, unit, better, 2, [C_GRID], 4 if unit == "share" else 0,
                  assumptions=assumptions, anchor=anchor, module=module, note=note, definition=definition)
        if not p2["available"].get(key):
            s["unavailable_reason"] = p2["reason"].get(key, "phase 2 parameter, not computed by the impact engine yet")
        out.append(s)
    return out


# ---------------------------------------------------------------- per-cell terms

SUM_KEYS = ([f"zone_residents.{h}" for h in HAZARDS] + [f"zone_built_m2.{h}" for h in HAZARDS]
            + ["residents.total", "green.area_ha", "green.biomass_t", "heat.residents_in_heat_cells",
               "energy.cooling_peak_mw", "transit.num", "build.new_floor_m2", "energy.roof_mwh"])


def make_terms(state: CityState):
    zones = [state.zone[h] for h in HAZARDS]
    hr = state.heat_rule
    min_dens, min_built, max_tree = hr["min_residents_per_ha"], hr["min_built_share"], hr["max_tree_share"]
    k = state.energy_k
    peak_kept = k["h_kept"] * k["dt"] / k["eer"] / 1e6
    peak_new = k["h_new"] * k["dt"] / k["eer"] / 1e6
    gw, area, tw, roof = state.green_weight, state.area_ha, state.transit_w, state.roof_mwh_per_m2
    surely, any_zone = state.surely_inside, state.any_zone

    def terms(get, i):
        res = get("res", i)
        built = get("built", i)
        a = area[i]
        heat = (res if (surely[i] and not any_zone[i] and res > 0 and res / a >= min_dens
                        and built / (a * 1e4) >= min_built and get("tree", i) <= max_tree) else 0.0)
        return ([res * z[i] for z in zones] + [built * z[i] for z in zones]
                + [res, get("green", i) * gw[i], get("biomass", i), heat,
                   get("floor_kept", i) * peak_kept + get("floor_new", i) * peak_new,
                   res * tw[i], get("floor_new", i), built * roof[i]])
    return terms


def plan_get(state):
    plan = state.plan
    return lambda f, i: plan[f][i]


def today_get(state):
    today = state.today
    return lambda f, i: today[f][i]


def sum_terms(state, get, cells) -> list[float]:
    terms = state._terms
    tot = [0.0] * len(SUM_KEYS)
    for i in cells:
        t = terms(get, i)
        for j, v in enumerate(t):
            tot[j] += v
    return tot


# ---------------------------------------------------------------- coverage (green access, shelters)

class GreenAccess:
    """Green spaces of at least ``min_ha`` (1 ha) on 100 m cells and the cells within the
    radius of ``offsets`` (300 m) of them. Park cooling uses the same count with 350 m and 10 ha."""

    def __init__(self, state: CityState, get, offsets=None, min_ha=None):
        s = state
        self.s = s
        self.offsets = offsets if offsets is not None else s.green_offsets
        self.min_ha = min_ha if min_ha is not None else s.green_min_ha
        self.green = bytearray(1 if (s.inside[i] and get("public", i) >= s.green_min_share) else 0
                               for i in range(s.n))
        self.comp = [-1] * s.n
        self.comps = []
        for comp in components([i for i in s.cells if self.green[i]], s.w, s.h):
            cid = len(self.comps)
            for i in comp:
                self.comp[i] = cid
            self.comps.append(comp)
        self.comp_area = [sum(s.area_ha[i] for i in c) for c in self.comps]
        self.counted = [a >= self.min_ha for a in self.comp_area]
        self.cov = [0] * s.n
        for cid, comp in enumerate(self.comps):
            if self.counted[cid]:
                for i in comp:
                    for j in s.neighbours(i, self.offsets):
                        self.cov[j] += 1

    def delta_cov(self, flips_on: set, flips_off: set) -> dict:
        """Change of the coverage count per cell when cells turn green (on) or stop being green (off)."""
        s, w, h = self.s, self.s.w, self.s.h
        if not flips_on and not flips_off:
            return {}
        if not flips_off:
            return self._delta_merge(flips_on)
        touched = {self.comp[i] for i in flips_off if self.comp[i] >= 0}
        for i in flips_on:
            y, x = divmod(i, w)
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    yy, xx = y + dy, x + dx
                    if 0 <= yy < h and 0 <= xx < w:
                        c = self.comp[yy * w + xx]
                        if c >= 0:
                            touched.add(c)
        region = set()
        old_counted = set()
        for c in touched:
            region.update(self.comps[c])
            if self.counted[c]:
                old_counted.update(self.comps[c])
        new_green = (region - flips_off) | flips_on
        new_counted = set()
        for comp in components(new_green, w, h):
            if sum(s.area_ha[i] for i in comp) >= self.min_ha:
                new_counted.update(comp)
        d = {}
        for i in old_counted - new_counted:
            for j in s.neighbours(i, self.offsets):
                d[j] = d.get(j, 0) - 1
        for i in new_counted - old_counted:
            for j in s.neighbours(i, self.offsets):
                d[j] = d.get(j, 0) + 1
        return {j: v for j, v in d.items() if v}


    def _delta_merge(self, flips_on: set) -> dict:
        """Cells only turn green: green spaces can only merge and grow, never split, so a
        union of the touched spaces and the new cells gives the new counted cells without
        walking the cells of large green spaces."""
        s, w, h = self.s, self.s.w, self.s.h
        parent = {}

        def find(a):
            while parent.setdefault(a, a) != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a

        def union(a, b):
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[rb] = ra

        for i in flips_on:
            find(("n", i))
            y, x = divmod(i, w)
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    if not (dy or dx):
                        continue
                    yy, xx = y + dy, x + dx
                    if 0 <= yy < h and 0 <= xx < w:
                        j = yy * w + xx
                        if j in flips_on:
                            union(("n", i), ("n", j))
                        elif self.comp[j] >= 0:
                            union(("n", i), ("c", self.comp[j]))
        area, members = {}, {}
        for node in list(parent):
            r = find(node)
            kind, v = node
            area[r] = area.get(r, 0.0) + (self.comp_area[v] if kind == "c" else s.area_ha[v])
            members.setdefault(r, []).append(node)
        d = {}
        for r, nodes in members.items():
            if area[r] < self.min_ha:
                continue
            for kind, v in nodes:
                if kind == "c" and self.counted[v]:
                    continue
                for i in (self.comps[v] if kind == "c" else (v,)):
                    for j in s.neighbours(i, self.offsets):
                        d[j] = d.get(j, 0) + 1
        return d


def shelter_delta_cov(state: CityState, added: list, removed: set) -> dict:
    d = {}
    lim = state.walk_limit_m
    for site in added:
        for i in state.cells_near_point(site["lon"], site["lat"], lim):
            d[i] = d.get(i, 0) + 1
    for sid in removed:
        site = state.shelter_sites[sid]
        for i in state.cells_near_point(site["lon"], site["lat"], lim):
            d[i] = d.get(i, 0) - 1
    return {j: v for j, v in d.items() if v}


# ---------------------------------------------------------------- baseline per state

def prepare(state: CityState) -> None:
    """Model values of today and the plan, computed once per state."""
    if getattr(state, "_prepared", False):
        return
    state._terms = make_terms(state)
    state._specs = specs(state)
    pg, tg = plan_get(state), today_get(state)
    state._plan_sums = sum_terms(state, pg, state.cells)
    state._today_sums = sum_terms(state, tg, state.cells)
    state._green_plan = GreenAccess(state, pg)
    state._green_today = GreenAccess(state, tg)
    state._green_num_plan = sum(state.plan["res"][i] for i in state.cells if state._green_plan.cov[i] > 0)
    state._green_num_today = sum(state.today["res"][i] for i in state.cells if state._green_today.cov[i] > 0)
    cov = state.shelter_cov_plan
    state._shelter_num_plan = sum(state.plan["res"][i] for i in state.cells
                                  if cov[i] > 0 and not state.any_zone[i])
    p2 = P2.load(state)
    state._p2_num = {}
    if "cool_offsets" in p2:
        state._cool_plan = GreenAccess(state, pg, p2["cool_offsets"], p2["cool_min_ha"])
        cool_today = GreenAccess(state, tg, p2["cool_offsets"], p2["cool_min_ha"])
        state._p2_num["cool"] = (sum(state.today["res"][i] for i in state.cells if cool_today.cov[i] > 0),
                                 sum(state.plan["res"][i] for i in state.cells if state._cool_plan.cov[i] > 0))
    for name, cov_key in (("school", "school_cov"), ("health", "health_cov")):
        if cov_key in p2:
            c = p2[cov_key]
            state._p2_num[name] = (sum(state.today["res"][i] for i in state.cells if c[i]),
                                   sum(state.plan["res"][i] for i in state.cells if c[i]))
    state._prepared = True


def model_values(state: CityState, scn) -> dict:
    """Model values (today, plan, scenario) of every phase 1 parameter, by delta evaluation."""
    prepare(state)
    s = state
    pg = plan_get(s)
    changed = scn.changed
    d = [0.0] * len(SUM_KEYS)
    terms = s._terms
    for i in changed:
        a, b = terms(scn.get, i), terms(pg, i)
        for j in range(len(d)):
            d[j] += a[j] - b[j]
    scn_sums = [p + x for p, x in zip(s._plan_sums, d)]
    out = _assemble(s, scn, scn_sums, green_num=_green_num(s, scn), shelter_num=_shelter_num(s, scn))
    out.update(_phase2(s, scn, out, full=False))
    return out


def model_values_full(state: CityState, scn) -> dict:
    """The same values from a full pass over every cell (used to test the delta evaluation)."""
    prepare(state)
    s = state
    scn_sums = sum_terms(s, scn.get, s.cells)
    ga = GreenAccess(s, scn.get)
    green_num = sum(scn.get("res", i) for i in s.cells if ga.cov[i] > 0)
    cov = s.shelter_coverage(list(scn.sites()))
    shelter_num = sum(scn.get("res", i) for i in s.cells if cov[i] > 0 and not s.any_zone[i])
    out = _assemble(s, scn, scn_sums, green_num=green_num, shelter_num=shelter_num)
    out.update(_phase2(s, scn, out, full=True))
    return out


def _phase2(s, scn, out: dict, full: bool) -> dict:
    """Phase 2 values whose inputs exist (phase2.load)."""
    p2 = s._p2
    T, P, S = out["residents.total"]
    res = {}
    if "cool" in s._p2_num:
        t, p = s._p2_num["cool"]
        if full:
            ga = GreenAccess(s, scn.get, p2["cool_offsets"], p2["cool_min_ha"])
            num = sum(scn.get("res", i) for i in s.cells if ga.cov[i] > 0)
        else:
            num = _cover_num(s, scn, s._cool_plan, p)
        res["heat.residents_near_park_cooling"] = (t, p, num)
    for name, key, cov_key in (("school", "services.school_share", "school_cov"),
                               ("health", "services.health_share", "health_cov")):
        if name not in s._p2_num:
            continue
        t, p = s._p2_num[name]
        c = p2[cov_key]
        if full:
            num = sum(scn.get("res", i) for i in s.cells if c[i])
        else:
            num = p + sum(scn.get("res", i) - s.plan["res"][i] for i in scn.changed if c[i])
        res[key] = (t / T, p / P, num / S if S else 0.0)
    if "co2_t_per_m2" in p2:
        f = p2["co2_t_per_m2"]
        _, fp, fs = out["build.new_floor_m2"]
        res["build.embodied_co2_t"] = (0.0, fp * f, fs * f)
    return res


def _cover_num(s, scn, ga: GreenAccess, plan_num: float) -> float:
    """Residents covered by a green space count after the scenario, by delta from the plan."""
    on, off = _flips(s, scn)
    dcov = ga.delta_cov(on, off)
    cov = ga.cov
    num = plan_num
    plan_res = s.plan["res"]
    for i in set(dcov) | scn.changed:
        before = plan_res[i] if cov[i] > 0 else 0.0
        after = scn.get("res", i) if cov[i] + dcov.get(i, 0) > 0 else 0.0
        num += after - before
    return num


def _flips(s, scn):
    on, off = set(), set()
    base = s._green_plan.green
    thr = s.green_min_share
    for i in scn.over["public"]:
        g = 1 if scn.over["public"][i] >= thr else 0
        if g != base[i]:
            (on if g else off).add(i)
    return on, off


def _green_num(s, scn) -> float:
    on, off = _flips(s, scn)
    dcov = s._green_plan.delta_cov(on, off)
    cov = s._green_plan.cov
    num = s._green_num_plan
    plan_res = s.plan["res"]
    for i in set(dcov) | scn.changed:
        before = plan_res[i] if cov[i] > 0 else 0.0
        after = scn.get("res", i) if cov[i] + dcov.get(i, 0) > 0 else 0.0
        num += after - before
    return num


def _shelter_num(s, scn) -> float:
    dcov = shelter_delta_cov(s, scn.sites_added, scn.sites_removed)
    cov = s.shelter_cov_plan
    num = s._shelter_num_plan
    plan_res = s.plan["res"]
    for i in set(dcov) | scn.changed:
        if s.any_zone[i]:
            continue
        before = plan_res[i] if cov[i] > 0 else 0.0
        after = scn.get("res", i) if cov[i] + dcov.get(i, 0) > 0 else 0.0
        num += after - before
    return num


def _assemble(s, scn, scn_sums, green_num, shelter_num) -> dict:
    P = dict(zip(SUM_KEYS, s._plan_sums))
    T = dict(zip(SUM_KEYS, s._today_sums))
    S = dict(zip(SUM_KEYS, scn_sums))
    out = {}
    for h in HAZARDS:
        for pre in ("zone_residents", "zone_built_m2"):
            k = f"{pre}.{h}"
            out[k] = (T[k], P[k], S[k])
    out["residents.total"] = (T["residents.total"], P["residents.total"], S["residents.total"])
    moved = sum(r for _, _, r, _ in scn.moves)
    dist = sum(r * d for _, _, r, d in scn.moves)
    out["relocation.residents"] = (0.0, 0.0, moved)
    out["relocation.mean_m"] = (0.0, 0.0, dist / moved if moved > 0 else 0.0)
    out["density.cells_over_cap"] = (None, 0.0, float(cells_over_cap(s, scn)))
    out["green.area_ha"] = (T["green.area_ha"], P["green.area_ha"], S["green.area_ha"])
    out["green.biomass_t"] = (T["green.biomass_t"], P["green.biomass_t"], S["green.biomass_t"])
    out["green_access.share"] = (s._green_num_today / T["residents.total"], s._green_num_plan / P["residents.total"],
                                 green_num / S["residents.total"] if S["residents.total"] else 0.0)
    out["heat.residents_in_heat_cells"] = (T["heat.residents_in_heat_cells"], P["heat.residents_in_heat_cells"],
                                           S["heat.residents_in_heat_cells"])
    out["energy.cooling_peak_mw"] = (T["energy.cooling_peak_mw"], P["energy.cooling_peak_mw"],
                                     S["energy.cooling_peak_mw"])
    out["transit.share_400m"] = (T["transit.num"] / T["residents.total"], P["transit.num"] / P["residents.total"],
                                 S["transit.num"] / S["residents.total"] if S["residents.total"] else 0.0)
    out["shelter.share_500m"] = (None, s._shelter_num_plan / P["residents.total"],
                                 shelter_num / S["residents.total"] if S["residents.total"] else 0.0)
    out["build.new_floor_m2"] = (0.0, P["build.new_floor_m2"], S["build.new_floor_m2"])
    g_plan, g_scn = ground_mwh(s, scn)
    out["energy.solar_yield_gwh"] = (None, (P["energy.roof_mwh"] + g_plan) / 1000.0,
                                     (S["energy.roof_mwh"] + g_scn) / 1000.0)
    return out


def ground_mwh(s: CityState, scn) -> tuple[float, float]:
    """Yearly yield of the ground solar fields in the plan and in the scenario, MWh."""
    plan = sum(o["mwh"] for o in s.objects.values() if o["type"] == "solar_field")
    scen = plan - sum(s.objects[oid]["mwh"] for oid in scn.pv_removed)
    for f in scn.pv_added:
        if f["cells"]:
            pv = sum(s.pvout[i] for i in f["cells"]) / len(f["cells"])
            scen += f["kwp"] * pv * s.pv_days / 1000.0
    return plan, scen


def cells_over_cap(s: CityState, scn) -> int:
    n = 0
    for i, r in scn.received.items():
        if r <= 1e-9:
            continue
        if scn.get("res", i) > s.cap * s.area_ha[i] + 1e-6:
            n += 1
    return n


# ---------------------------------------------------------------- reported values

def report(state: CityState, scn, model: dict | None = None) -> list[dict]:
    """Today, plan and scenario per parameter, anchored to the owning module's values."""
    prepare(state)
    model = model or model_values(state, scn)
    m = state.modules
    anchors = {
        "green_area": (m["green_area"]["today"], m["green_area"]["plan"]),
        "biomass": (m["biomass"]["today"], m["biomass"]["plan"]),
        "green_access": (m["green_access"]["today"], m["green_access"]["plan"]),
        "heat": (None, m["heat"]["plan"]),
        "energy": (None, m["energy"]["plan"]),
        "transit": (m["transit"]["today"], m["transit"]["plan"]),
        "shelter": (None, m["shelter"]["plan"]),
        "build": (0.0, m["energy"]["floor_new_m2"]),
        "solar": (None, m["solar"]["plan"]),
        "build_co2": (0.0, m["energy"]["floor_new_m2"] * state._p2.get("co2_t_per_m2", 0.0)),
    }
    out = []
    for sp in state._specs:
        key = sp["key"]
        if sp.get("unavailable_reason") or key not in model:
            out.append({"key": key, "spec": sp, "available": False,
                        "reason": sp.get("unavailable_reason", "not computed"),
                        "today": None, "plan": None, "scenario": None, "calibration": None})
            continue
        t, p, sc = model[key]
        cal = None
        if sp["anchor"]:
            mt, mp = anchors[sp["anchor"]]
            cal = {"module": sp["module"], "module_value": _r(mp, sp["decimals"]),
                   "model_value": _r(p, sp["decimals"]), "note": sp["note"]}
            sc = mp + (sc - p)
            if mt is not None:
                t = mt
            p = mp
        if key.startswith("zone_"):
            h = key.split(".", 1)[1]
            t = register_today(state.project_id)[(h, "residents" if key.startswith("zone_residents") else "built_m2")][0]
        if key == "residents.total":
            p = float(state.population) if abs(p - state.population) < 1 else p
            t = float(state.population) if abs(t - state.population) < 1 else t
            sc = sc - (model[key][1] - p)
        out.append({"key": key, "spec": sp, "available": True, "reason": None,
                    "today": t, "plan": p, "scenario": sc, "calibration": cal})
    return out


def _r(v, decimals):
    if v is None:
        return None
    if decimals == 0:
        return round(v)
    return round(v, decimals)


def rounded(v, decimals):
    return _r(v, decimals)


def effect(better: str, delta: float | None, decimals: int) -> str:
    if delta is None:
        return "unavailable"
    tol = 0.5 * 10 ** (-decimals)
    if abs(delta) < tol:
        return "same"
    if better == "higher":
        return "better" if delta > 0 else "worse"
    if better == "lower":
        return "better" if delta < 0 else "worse"
    if better == "equal":
        return "worse"
    return "changed"


def isfinite(v) -> bool:
    return v is not None and not (isinstance(v, float) and (math.isnan(v) or math.isinf(v)))
