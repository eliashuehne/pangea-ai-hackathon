"""Apply a player's actions to a copy of the plan's cells.

A ``Scenario`` never changes the ``CityState``; it keeps overrides per cell and field.
Actions (docs/impact-model.md, section 2):

* ``place``: the object takes the target cells.
* ``move``: the object leaves its origin cells and takes the target cells. By default
  the move is a swap: what stood on the target goes to the origin. Origin cells in a
  counted zone or at the city edge take no residents; they become bare (or the use in
  ``fill_origin``), and residents who do not fit are relocated. Origin cells in a counted
  zone get the target's green but none of its buildings.
* ``convert``: the target cells get the use in ``use`` (or ``fill_origin``).
* ``remove``: the object goes; its cells become bare or the use in ``fill_origin``.

No action gives a cell that touches one of the five counted zones (river flood, coastal
flood, liquefaction, landslide, wildfire) new buildings or residents: ``room`` is 0
there and ``add_residents`` sends anyone it would put there to the plan's rule. The
lock ``exposure_not_above_plan`` checks the result against the housing plan in plan/.

Residents who lose their home move by the plan's own rule, by calling
``twin_api.plan.build.serve_order`` and ``fill_nearest``: nearest safe, built, not green
cells with room below the density cap, sources served farthest first.
"""
from __future__ import annotations

import json
import math
from collections import defaultdict

from ..plan.build import BLOCK, fill_nearest, serve_order
from .state import CLEARED_USES, FIELDS, GREEN_USES, CityState, receive_index

OBJECT_USE = {"park": "park", "wetland": "wetland"}  # objects that clear their cells
ANALOG = {"park": "city_park", "floodable_park": "floodable_city_park",
          "wetland": "albufera_dune_wetland", "huerta": "horta_fields"}
ALLOWED_IN_ZONE = {"park": True, "wetland": True, "housing": False, "shelter": False,
                   "solar_field": False}


class ActionError(ValueError):
    """An action that cannot be applied (unknown object, empty footprint)."""


class Scenario:
    def __init__(self, state: CityState):
        self.s = state
        self.over = {f: {} for f in FIELDS}
        self.changed: set[int] = set()
        self.blocked: set[int] = set()        # footprints: cells that take no relocated residents
        self.displaced = defaultdict(float)   # cell -> residents who must move by the plan's rule
        self.received = defaultdict(float)    # cell -> residents moved in by the scenario
        self.moves = []                       # (from cell, to cell, residents, metres)
        self.sites_added: list[dict] = []
        self.sites_removed: set[str] = set()
        self.pv_added: list[dict] = []        # solar fields placed: {"kwp", "cells"}
        self.pv_removed: set[str] = set()     # solar field objects moved away or removed
        self.unplaced = 0.0                   # residents the rule found no room for
        self.rule_moved = 0.0                 # residents moved by the plan's rule
        self.added = 0.0                      # residents a new housing block adds to the city
        self.notes: list[str] = []
        self.warnings: list[str] = []

    # ---- cell access
    def get(self, field: str, i: int):
        o = self.over[field]
        return o[i] if i in o else self.s.plan[field][i]

    def set(self, field: str, i: int, value) -> None:
        self.over[field][i] = value
        self.changed.add(i)

    def sites(self):
        for sid, site in self.s.shelter_sites.items():
            if sid not in self.sites_removed:
                yield site
        yield from self.sites_added


# ---------------------------------------------------------------- cell operations

def clear_cell(scn: Scenario, i: int, use: str) -> None:
    """The cell gets an open use: nobody lives there and its buildings go."""
    s = scn.s
    if use == "park" and s.zone["flood_river"][i]:
        use = "floodable_park"
    res = scn.get("res", i)
    if res > 0:
        scn.displaced[i] += res
    for f in ("res", "built", "floor_kept", "floor_new"):
        scn.set(f, i, 0.0)
    green = 1.0 if use in GREEN_USES else 0.0
    scn.set("green", i, green)
    scn.set("public", i, 1.0 if use in ("park", "floodable_park", "wetland") else 0.0)
    scn.set("crop", i, 1.0 if use == "huerta" else 0.0)
    if use in ANALOG:
        dens = s.analog_density[ANALOG[use]]
        scn.set("biomass", i, max(scn.get("biomass", i), green * s.green_weight[i] * dens))
    elif use in ("solar", "bare"):
        scn.set("biomass", i, 0.0)
    scn.set("use", i, use)


def room(scn: Scenario, i: int) -> float:
    """Room under the density cap. A cell that touches a counted zone has none: nobody moves in."""
    s = scn.s
    if s.any_zone[i]:
        return 0.0
    return max(0.0, s.cap * s.area_ha[i] - scn.get("res", i))


def add_residents(scn: Scenario, i: int, residents: float) -> None:
    """Residents move into a cell; their homes are new floor area on top of the cell's
    footprint (plan rule: new homes go up). A cell without buildings gets a footprint of
    the new floor area over the median storeys of the plan's receiving cells. A cell that
    touches a counted zone takes nobody and no building; residents sent there move by the
    plan's rule instead (``room`` gives such cells no room, so the callers never send any)."""
    s = scn.s
    if residents <= 0:
        return
    if s.any_zone[i]:
        scn.displaced[i] += residents
        return
    new_floor = residents * s.floor_per_res
    if scn.get("built", i) <= 0:
        scn.set("built", i, new_floor / s.receiving_storeys)
        scn.set("green", i, 0.0)
        scn.set("public", i, 0.0)
        scn.set("crop", i, 0.0)
        scn.set("biomass", i, 0.0)
    scn.set("res", i, scn.get("res", i) + residents)
    scn.set("floor_new", i, scn.get("floor_new", i) + new_floor)
    scn.set("use", i, "residential")
    scn.received[i] += residents


def fill_cells(scn: Scenario, cells: list[int], residents: float) -> float:
    """Spread residents over cells in proportion to their room under the density cap.
    Returns the residents that do not fit."""
    rooms = {i: room(scn, i) for i in cells}
    total = sum(rooms.values())
    if total <= 0 or residents <= 0:
        return max(0.0, residents)
    k = min(1.0, residents / total)
    for i in cells:
        add_residents(scn, i, rooms[i] * k)
    return max(0.0, residents - total)


def centroid(s: CityState, cells: list[int]) -> tuple[float, float]:
    xs = [divmod(i, s.w)[1] for i in cells]
    ys = [divmod(i, s.w)[0] for i in cells]
    return sum(xs) / len(xs), sum(ys) / len(ys)


def centroid_dist_m(s: CityState, a: list[int], b: list[int]) -> float:
    (ax, ay), (bx, by) = centroid(s, a), centroid(s, b)
    return math.hypot((ax - bx) * s.kx, (ay - by) * s.ky)


def centre_cell(s: CityState, cells: list[int]) -> int:
    """The cell nearest the centroid; of cells equally near, the one with the lower index,
    so the answer does not depend on the order of ``cells``."""
    cx, cy = centroid(s, cells)
    return min(cells, key=lambda i: (((divmod(i, s.w)[1] - cx) * s.kx) ** 2
                                     + ((divmod(i, s.w)[0] - cy) * s.ky) ** 2, i))


def snapshot(scn: Scenario, cells: list[int]) -> dict:
    """What stands on cells now, summed, before an object takes them."""
    s = scn.s
    snap = {"res": 0.0, "built": 0.0, "green_ha": 0.0, "public_ha": 0.0, "crop_ha": 0.0,
            "biomass": 0.0, "area": 0.0, "uses": defaultdict(float)}
    for i in cells:
        a = s.green_weight[i]
        snap["res"] += scn.get("res", i)
        snap["built"] += scn.get("built", i)
        snap["green_ha"] += scn.get("green", i) * a
        snap["public_ha"] += scn.get("public", i) * a
        snap["crop_ha"] += scn.get("crop", i) * a
        snap["biomass"] += scn.get("biomass", i)
        snap["area"] += a
        snap["uses"][scn.get("use", i)] += s.area_ha[i]
    return snap


def can_house(s: CityState, i: int) -> bool:
    return bool(s.inside[i] and not s.any_zone[i] and not s.edge[i])


# ---------------------------------------------------------------- objects on cells

def occupy(scn: Scenario, otype: str, cells: list[int], size: float | None, movers: float | None = None,
           own=()):
    """The object takes the cells. For housing, ``movers`` residents arrive (a move) or
    ``size`` residents are added to the city (a new block)."""
    s = scn.s
    scn.blocked.update(cells)
    in_zone = [i for i in cells if s.any_zone[i]]
    if in_zone and not ALLOWED_IN_ZONE.get(otype, True):
        warning = (f"The {otype.replace('_', ' ')} stands on {len(in_zone)} cells in a counted zone, "
                   "where the brief allows no such object.")
        if otype == "housing":
            warning += (" Nobody moves into those cells: residents without room on the block's other cells "
                        + ("move by the plan's rule to the nearest safe cells." if movers is not None
                           else "are not placed."))
        scn.warnings.append(warning)
    if otype in OBJECT_USE:
        for i in cells:
            clear_cell(scn, i, OBJECT_USE[otype])
    elif otype == "housing":
        if movers is None:
            arriving = float(size or 0)
            scn.added += arriving
        else:
            arriving = movers
        left = fill_cells(scn, cells, arriving)
        if left > 1e-6:
            if movers is None:
                scn.added -= left
                where = ("on the cells outside the counted zone under the density cap" if in_zone
                         else "under the density cap")
                scn.warnings.append(f"{left:,.0f} of the new block's residents do not fit {where} "
                                    "and are not placed.")
            else:
                # movers who do not fit on the target move by the plan's rule from its centre
                scn.displaced[centre_cell(s, cells)] += left
    elif otype == "solar_field":
        # an overlay on bare land and paved yards: buildings, green and residents stay
        ok = [i for i in cells if solar_cell_ok(scn, i, own)]
        if not ok:
            raise ActionError("the solar field covers no free cell where the ground solar rule of systems/energy.py "
                              "allows it (bare land or paved yards, outside every counted zone, no other field)")
        if len(ok) < len(cells):
            scn.warnings.append(f"The solar field stands on {len(ok)} of its {len(cells)} cells; the others are "
                                "not land systems/energy.py allows for ground solar.")
        for i in ok:
            scn.set("use", i, "solar")
        scn.pv_added.append({"kwp": float(size or 0) * 1000.0, "cells": ok})
    elif otype == "shelter":
        c = centre_cell(s, cells)
        lon, lat = s.lonlat(c)
        scn.sites_added.append({"lon": lon, "lat": lat, "capacity": float(size or 0), "cell": c,
                                "receipt": None})
        if scn.get("res", c) <= 0.5:
            scn.set("use", c, "facility")
        else:
            scn.changed.add(c)
    else:
        raise ActionError(f"unknown object type {otype}")


def solar_cell_ok(scn: Scenario, i: int, own=()) -> bool:
    """A solar field may stand where the ground solar rule of systems/energy.py, without its
    resident step, allows it and no other field stands (``own``: the cells of the field being
    moved). Residents of the cell stay under the panels."""
    return bool(scn.s.solar_ok[i]) and (scn.get("use", i) != "solar" or i in own)


def vacate(scn: Scenario, otype: str, cells: list[int], fill: str | None, swap: dict | None,
           object_id: str | None) -> None:
    """The object leaves the cells. ``swap``: what stood on the target, it moves here.
    Otherwise the cells get the use in ``fill`` (default bare)."""
    s = scn.s
    if otype == "solar_field":
        if object_id and s.objects.get(object_id, {}).get("type") == "solar_field":
            scn.pv_removed.add(object_id)
        for i in cells:
            if scn.get("use", i) == "solar":
                scn.set("use", i, fill if fill in ("bare", "park", "huerta") else "bare")
        return
    if otype == "shelter":
        sid = s.objects.get(object_id or "", {}).get("site")
        if sid:
            scn.sites_removed.add(sid)
        else:
            for site_id, site in s.shelter_sites.items():
                if site["cell"] in cells:
                    scn.sites_removed.add(site_id)
        for i in cells:
            if scn.get("use", i) == "facility":
                scn.set("use", i, "bare" if scn.get("res", i) <= 0.5 else "residential")
            scn.changed.add(i)
        return
    if swap is None:
        use = fill if fill in CLEARED_USES or fill in ("park", "wetland", "huerta", "solar") else "bare"
        for i in cells:
            clear_cell(scn, i, use)
        return
    safe = [i for i in cells if can_house(s, i)]
    unsafe = [i for i in cells if not can_house(s, i)]
    # the swap: open uses as they were, buildings and green spread over the origin by area
    for i in cells:
        clear_cell(scn, i, "bare")  # residents still on the origin move by the plan's rule
    if unsafe and swap["res"] > 0.5:
        scn.notes.append(
            f"{len(unsafe)} origin cells lie in a counted zone or at the city edge, where residents may not "
            "move; those cells become bare land.")
    area = sum(s.green_weight[i] for i in cells) or 1.0
    use_after = max(swap["uses"], key=swap["uses"].get) if swap["uses"] else "bare"
    not_rebuilt = 0.0
    for i in cells:
        share = s.green_weight[i] / area
        if i in unsafe and use_after in ("residential", "other", "facility"):
            continue  # stays bare
        green = swap["green_ha"] / swap["area"] if swap["area"] else 0.0
        scn.set("green", i, green)
        scn.set("public", i, swap["public_ha"] / swap["area"] if swap["area"] else 0.0)
        scn.set("crop", i, swap["crop_ha"] / swap["area"] if swap["area"] else 0.0)
        scn.set("biomass", i, swap["biomass"] * share)
        if s.any_zone[i]:
            not_rebuilt += swap["built"] * share  # no new building in a counted zone; the cell stays unbuilt
        else:
            scn.set("built", i, swap["built"] * share)
        scn.set("use", i, use_after if use_after != "residential" else ("other" if swap["built"] else "bare"))
    if not_rebuilt >= 0.5:
        scn.notes.append(f"{round(not_rebuilt):,} m2 of the target's built area would go to origin cells in a "
                         "counted zone, where no new building may stand; it is not rebuilt there.")
    if swap["res"] > 0:
        left = fill_cells(scn, safe, swap["res"]) if safe else swap["res"]
        moved = swap["res"] - left
        if moved > 0:
            scn.moves.append((centre_cell(s, swap["cells"]), centre_cell(s, safe), moved,
                              centroid_dist_m(s, swap["cells"], safe)))
        if left > 1e-6:
            scn.displaced[centre_cell(s, swap["cells"])] += left


# ---------------------------------------------------------------- actions

def rasterize(s: CityState, geom: dict, what: str = "a polygon") -> list[int]:
    """``CityState.rasterize`` for a geometry a request sent: a geometry that is no Polygon or
    MultiPolygon of longitude and latitude rings is an ``ActionError``."""
    try:
        return s.rasterize(geom)
    except (KeyError, TypeError, ValueError, IndexError) as exc:
        raise ActionError(f"{what} is not a Polygon or MultiPolygon with rings of [longitude, latitude] "
                          "points") from exc


def footprint(s: CityState, geom: dict | None, object_id: str | None) -> list[int]:
    if geom:
        return rasterize(s, geom)
    if object_id:
        return list(s.object_cells(object_id))
    return []


def apply_action(scn: Scenario, a: dict) -> None:
    """Apply one action. Internal callers (the optimizer) may pass ``to_cells`` and
    ``from_cells`` (grid indices) instead of polygons. They are sorted first: a polygon gives
    its cells in grid order, and the centre cell and the use after a swap take the first of
    equal cells, so the same cells in another order would give another scenario."""
    s = scn.s
    kind, otype = a.get("kind"), a.get("object_type")
    oid = a.get("object_id")
    if oid and oid not in s.objects:
        raise ActionError(f"unknown object {oid}")
    if oid and not otype:
        otype = s.objects[oid]["type"]
    size = a.get("size")
    fill = a.get("fill_origin")
    if kind == "place":
        cells = sorted(a.get("to_cells") or ()) or footprint(s, a.get("to"), None)
        if not cells:
            raise ActionError(f"action {a.get('id')}: the target polygon covers no cell centre of the city")
        occupy(scn, otype, cells, size)
    elif kind == "move":
        origin = sorted(a.get("from_cells") or ()) or footprint(s, a.get("from"), oid)
        target = sorted(a.get("to_cells") or ()) or footprint(s, a.get("to"), None)
        if not origin or not target:
            raise ActionError(f"action {a.get('id')}: origin or target covers no cell centre of the city")
        tset = set(target)
        origin_only = [i for i in origin if i not in tset]
        swap = None
        if otype == "solar_field" and size is None:
            size = s.objects[oid]["size"] if oid else 0.0
        if fill in (None, "swap") and otype != "solar_field":
            target_only = [i for i in target if i not in set(origin)]
            swap = snapshot(scn, target_only or target)
            swap["cells"] = target_only or target
        movers = None
        if otype == "housing":
            movers = sum(scn.get("res", i) for i in origin) if size is None else float(size)
            for i in origin:  # the district's residents leave with the block
                r = scn.get("res", i)
                if r > 0:
                    scn.set("res", i, 0.0)
                    scn.set("floor_new", i, 0.0)
        if otype == "housing" and swap is not None:
            # the target's residents make room for the block and go to the origin
            for i in target:
                r = scn.get("res", i)
                if r > 0:
                    scn.set("res", i, 0.0)
                    scn.set("floor_kept", i, 0.0)
                    scn.set("floor_new", i, 0.0)
        if otype in OBJECT_USE and swap is not None:
            for i in target:  # residents of the target go with the swap, not by the rule
                r = scn.get("res", i)
                if r > 0:
                    scn.set("res", i, 0.0)
        if otype == "housing" and movers and all(s.any_zone[i] for i in target):
            # the whole target touches a counted zone, where nobody may live: nobody leaves for it,
            # the district's residents move by the plan's rule from their homes
            occupy(scn, otype, target, size, movers=0.0)
            scn.displaced[centre_cell(s, origin)] += movers
        else:
            occupy(scn, otype, target, size, movers=movers, own=set(origin) if otype == "solar_field" else ())
            if otype == "housing" and movers:
                scn.moves.append((centre_cell(s, origin), centre_cell(s, target), movers,
                                  centroid_dist_m(s, origin, target)))
        scn.blocked.update(origin_only)
        vacate(scn, otype, origin_only, fill, swap, oid)
    elif kind == "convert":
        cells = footprint(s, a.get("to"), oid)
        use = a.get("use") or fill
        if not cells or not use:
            raise ActionError(f"action {a.get('id')}: convert needs a target and a use")
        scn.blocked.update(cells)
        if use in CLEARED_USES or use in ("park", "wetland", "huerta", "solar"):
            for i in cells:
                clear_cell(scn, i, use)
        elif use == "facility":
            for i in cells:
                scn.set("use", i, "facility")
        elif use == "residential":
            pass
        else:
            raise ActionError(f"action {a.get('id')}: unknown use {use}")
    elif kind == "remove":
        cells = footprint(s, a.get("from") or a.get("to"), oid)
        if not cells:
            raise ActionError(f"action {a.get('id')}: remove needs an object or a polygon")
        scn.blocked.update(cells)
        vacate(scn, otype or "park", cells, fill, None, oid)
    else:
        raise ActionError(f"unknown action kind {kind}")


def relocate(scn: Scenario) -> None:
    """Displaced residents move by the plan's rule (plan.build.serve_order and fill_nearest)."""
    s = scn.s
    need = {i: v for i, v in scn.displaced.items() if v > 1e-9}
    if not need:
        return
    offsets = receive_index(s)
    w, h = s.w, s.h
    plan_green = s.plan["green"]

    def ok(r):
        return (s.eligible[r] and r not in scn.blocked
                and (scn.over["green"].get(r, plan_green[r]) < 0.5))

    room_now = {}

    def walk(src, need_room):
        sy, sx = divmod(src, w)
        for dd, _, dx, dy in offsets:
            xx, yy = sx + dx, sy + dy
            if 0 <= xx < w and 0 <= yy < h:
                r = yy * w + xx
                if ok(r):
                    if need_room:
                        if r not in room_now:
                            room_now[r] = room(scn, r)
                        if room_now[r] <= 0:
                            continue
                    yield dd, r

    def nearest(src):
        for dd, r in walk(src, False):
            return dd, r
        return math.inf, None

    sources = sorted(need)
    order, _ = serve_order(sources, need, (), w, s.kx, s.ky, nearest_fn=nearest)
    legs, left = fill_nearest(order, need, (), _RoomView(room_now, scn), w, s.kx, s.ky,
                              candidates=lambda src: walk(src, True))
    for src, r, take, d in legs:
        add_residents(scn, r, take)
        scn.moves.append((src, r, take, d))
        scn.rule_moved += take
    scn.unplaced += sum(left.values())


class _RoomView(dict):
    """Room per receiving cell, filled lazily from the scenario (plan.build's ``room`` dict)."""

    def __init__(self, cache: dict, scn: Scenario):
        super().__init__()
        self.cache, self.scn = cache, scn

    def __getitem__(self, r):
        if r not in self.cache:
            self.cache[r] = room(self.scn, r)
        return self.cache[r]

    def __setitem__(self, r, v):
        self.cache[r] = v


def build_scenario(state: CityState, actions: list[dict]) -> Scenario:
    scn = Scenario(state)
    for a in actions:
        apply_action(scn, a)
    relocate(scn)
    return scn


def flows(scn: Scenario, limit: int = 25) -> list[dict]:
    """Moves summed by the plan's 10 x 10 cell blocks, residents-weighted end points."""
    s = scn.s
    agg = defaultdict(lambda: [0.0, 0.0, 0.0, 0.0, 0.0])
    for a, b, r, _ in scn.moves:
        if r <= 0:
            continue
        (ay, ax), (by, bx) = divmod(a, s.w), divmod(b, s.w)
        q = agg[((ax // BLOCK, ay // BLOCK), (bx // BLOCK, by // BLOCK))]
        alon, alat = s.lonlat(a)
        blon, blat = s.lonlat(b)
        q[0] += r
        q[1] += alon * r
        q[2] += alat * r
        q[3] += blon * r
        q[4] += blat * r
    out = [{"from": [round(q[1] / q[0], 5), round(q[2] / q[0], 5)],
            "to": [round(q[3] / q[0], 5), round(q[4] / q[0], 5)],
            "residents": round(q[0])} for q in agg.values()]
    out.sort(key=lambda f: -f["residents"])
    return [f for f in out[:limit] if f["residents"] > 0]


def dumps_geometry(geom: dict) -> str:
    return json.dumps(geom, sort_keys=True)
