"""CityState: one record per 100 m cell of plan/cells.csv, today and in plan v0e.

Every field comes from a file the repo already builds, read with the owning module's
own loader where one exists:

* residents today and in the plan, built surface, zone flags, land cover shares,
  role and freed flag: ``plan/cells.csv`` (``twin_api.plan.build``), grid
  6b9539797ece4388 and land cover 28b471bd4bc88dc6;
* class shares (tree cover, cropland, built-up, bare, water) and biomass: the same
  grids through ``twin_api.systems.common.Grid``;
* floor area: ``twin_api.systems.energy.floor_area`` (building height e54371a0c1e50938,
  buildings 1c93ea29099c3ea4);
* green in the plan: the rule of ``twin_api.plan.green_balance`` with the uses of
  ``plan/freed_land_uses.json`` and the analog densities in ``plan/green_balance.json``;
* public green for the 300 m rule: the classes and plan rule of ``twin_api.plan.green_access``;
* metro and tram reach: ``twin_api.systems.transit.LineIndex`` on railways b7d392255c5ea965;
* shelter sites: ``systems/shelters.geojson`` with the walk limit of ``systems/shelters_config.json``;
* heat cells: the thresholds of ``systems/shade_config.json``.

The state is read once per project and kept in memory (``get_state``); a scenario
never changes it, it only overrides cells (``twin_api.impact.actions``).

Serving: the state is read from the checked-in files of the fixture data source, under
the root ``twin_api.sources.create_data_source`` gives it: ``TWIN_FIXTURE_ROOT`` when set
(/app/repo in the container, where REPO_ROOT is /app and holds no data), else the repo.
Every file, the call log included, is read under that root (``CityState.root``). A
PostGIS version needs the plan cells as a table; that is a follow-up.
"""
from __future__ import annotations

import csv
import json
import math
import threading
from pathlib import Path

from ..plan.build import CAP_PERCENTILE, GREEN, POPULATION_2025  # noqa: F401 (CAP_PERCENTILE documents the cap)
from ..plan.green_access import GREEN_MIN_SHARE, MAX_DIST_M, MIN_HA, PUBLIC_GREEN
from ..plan.green_balance import RECEIVE_BUILTUP_MIN, RECEIVE_GREEN_MAX
from ..systems.common import Grid, call_response, inside_fractions, load_config
from ..systems.energy import demand_constants, floor_area, ground_solar_cells, plan_cells
from .phase2 import data_root  # the fixture source's root: TWIN_FIXTURE_ROOT, else the repo

HAZARDS = ["flood_river", "flood_coast", "liquefaction", "landslide", "wildfire"]
HAZARD_LABEL = {
    "flood_river": "1-in-500-year river flood zone",
    "flood_coast": "coastal flood zone",
    "liquefaction": "liquefaction zone",
    "landslide": "landslide zone",
    "wildfire": "wildfire zone",
}
USES = ["residential", "park", "floodable_park", "wetland", "huerta", "solar", "facility",
        "bare", "water", "other"]
GREEN_USES = {"park", "floodable_park", "wetland", "huerta"}
CLEARED_USES = {"park", "floodable_park", "wetland", "huerta", "solar", "bare", "water"}
FIELDS = ("res", "built", "floor_kept", "floor_new", "green", "public", "crop", "tree",
          "biomass", "use")
SUPPORTED = {"valencia"}

# Receipts (call ids in data/calllog.jsonl) of the inputs.
C_GRID = "6b9539797ece4388"
C_LAND = "28b471bd4bc88dc6"
C_CHECK = "9924905561477caa"
C_CITY_READ = "e53002a64899f76c"
C_PLACE = "6d3ee25abd3381f0"
C_HEIGHT = "e54371a0c1e50938"
C_BUILDINGS = "1c93ea29099c3ea4"
C_RAIL = "b7d392255c5ea965"
C_ROADS = "b0896891eb575025"
C_GRID50 = "b208de52e1b9ee72"
C_TILES = ["f918acca8b8e9845", "3196f065595ece15"]
C_LIST_LAYERS = "e4ed8844b6adfe00"


def polygons(geom: dict) -> list:
    if geom["type"] == "Polygon":
        return [geom["coordinates"]]
    if geom["type"] == "MultiPolygon":
        return geom["coordinates"]
    raise ValueError(f"unsupported geometry {geom['type']}")


def _in_rings(x: float, y: float, rings: list) -> bool:
    """Even-odd rule over all rings of a polygon (outer ring and holes)."""
    inside = False
    for ring in rings:
        n = len(ring)
        j = n - 1
        for k in range(n):
            xi, yi = ring[k][0], ring[k][1]
            xj, yj = ring[j][0], ring[j][1]
            if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
                inside = not inside
            j = k
    return inside


class CityState:
    """The plan's cells in memory. Lists are indexed by grid index i = y * w + x."""

    def __init__(self, project_id: str, root: Path | str | None = None):
        self.project_id = project_id
        self.root = Path(root) if root is not None else data_root()
        self.calllog = self.root / "data" / "calllog.jsonl"
        cfg = load_config(self.root)  # input paths absolute under self.root
        self.cfg = cfg
        grid = Grid(cfg)
        self.grid = grid
        w, h, px = grid.w, grid.h, grid.px
        self.w, self.h, self.px, self.west, self.north = w, h, px, grid.west, grid.north
        n = w * h
        self.n = n
        lat0 = math.radians(self.north - h * px / 2)
        self.kx, self.ky = px * 111320 * math.cos(lat0), px * 110574  # metres per cell step (plan.build)
        self.lat0_deg = self.north - h * px / 2

        # ---- plan/cells.csv
        self.inside = bytearray(n)
        self.cells: list[int] = []
        self.area_ha = [0.0] * n
        self.zone = {hz: bytearray(n) for hz in HAZARDS}
        self.any_zone = bytearray(n)
        self.edge = bytearray(n)
        self.share = [None] * n
        self.role = [""] * n
        self.freed = bytearray(n)
        self.district = [""] * n
        pop_today = [0.0] * n
        res_plan = [0.0] * n
        moved_in = [0.0] * n
        with open(self.root / "plan/cells.csv", newline="", encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                i = int(r["y"]) * w + int(r["x"])
                self.inside[i] = 1
                self.cells.append(i)
                self.area_ha[i] = float(r["area_ha"])
                for hz in HAZARDS:
                    if r[hz] == "1":
                        self.zone[hz][i] = 1
                        self.any_zone[i] = 1
                self.share[i] = float(r["inside_share"]) if r["inside_share"] != "" else None
                self.role[i] = r["role"]
                if self.any_zone[i]:
                    self.edge[i] = int(self.share[i] is not None and self.share[i] < 0.995)
                else:
                    self.edge[i] = int(r["role"] in ("move_edge", "edge"))
                self.freed[i] = int(r["freed"] == "1")
                self.district[i] = r["district"]
                pop_today[i] = float(r["population_today"])
                res_plan[i] = float(r["residents_plan"])
                moved_in[i] = float(r["moved_in"])
        self.cells.sort()

        # ---- shares and bands from the grids (exact values, not the rounded csv)
        def band(name):
            return [grid.v(name, i) if self.inside[i] else 0.0 for i in range(n)]

        cls = {c: band("land_cover:" + c) for c in
               ("tree cover", "shrubland", "grassland", "cropland", "wetland", "mangroves",
                "moss and lichen", "built-up", "bare", "water")}
        self.builtup = cls["built-up"]
        self.water = cls["water"]
        self.bare = cls["bare"]
        built_today = band("built_surface")
        green_today = [sum(cls[c][i] for c in GREEN) for i in range(n)]
        public_today = [sum(cls[c][i] for c in PUBLIC_GREEN) for i in range(n)]
        crop_today = cls["cropland"]
        tree_today = cls["tree cover"]
        bio_band = grid.bands["biomass"]
        bio_nan = bytearray(1 if (self.inside[i] and math.isnan(bio_band[i])) else 0 for i in range(n))
        biomass_today = [grid.v("biomass", i) if self.inside[i] else 0.0 for i in range(n)]

        # ---- the plan's receiving rule (plan.build), on today's land
        self.eligible = bytearray(
            1 if (self.inside[i] and not self.edge[i] and not self.any_zone[i] and built_today[i] > 0
                  and self.builtup[i] >= RECEIVE_BUILTUP_MIN and green_today[i] < RECEIVE_GREEN_MAX)
            else 0 for i in range(n))
        plan_meta = self._json("plan/plan_meta.json")
        self.plan_meta = plan_meta
        self.cap = plan_meta["density_cap_per_ha"]
        # storeys of the plan's receiving cells today (plan.capacity): footprint of new homes on empty land
        self.receiving_storeys = max(1.0, self._json("plan/capacity.json")["storeys_today"]["median"])
        self.population = POPULATION_2025

        # ---- green in the plan (plan.green_balance rule and constants)
        uses_doc = self._json("plan/freed_land_uses.json")
        self.uses_doc = uses_doc
        gb = self._json("plan/green_balance.json")
        self.green_balance = gb
        self.edge_factor = gb["balance"]["edge_factor"]
        self.analog_density = {k: v["biomass_mgc_per_green_ha_median"]
                               for k, v in gb["biomass_analogs"].items()}

        def gb_edge(i):
            y, x = divmod(i, w)
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    yy, xx = y + dy, x + dx
                    if not (0 <= yy < h and 0 <= xx < w) or not self.inside[yy * w + xx]:
                        return True
            return False

        self.green_weight = [0.0] * n  # ha of green area per unit of green share
        for i in self.cells:
            self.green_weight[i] = self.area_ha[i] * (self.edge_factor if gb_edge(i) else 1.0)

        def use_for(key):
            uses = uses_doc["uses"]
            if key in uses:
                return uses[key]
            for hz in uses_doc["fallback_priority"]:
                if hz in key.split("+"):
                    return uses[hz]
            return None

        self.freed_use = {}
        green_plan, public_plan, crop_plan = list(green_today), list(public_today), list(crop_today)
        biomass_plan = list(biomass_today)
        for i in self.cells:
            if not self.freed[i]:
                continue
            key = "+".join(sorted(hz for hz in HAZARDS if self.zone[hz][i]))
            use = use_for(key)
            if use is None:
                continue
            self.freed_use[i] = use
            conv = sum(cls[c][i] for c in use["converts_to_green"] if c not in GREEN)
            green_plan[i] = green_today[i] + conv
            gw = self.green_weight[i]
            dens = self.analog_density[use["biomass_analog"]]
            if bio_nan[i]:
                biomass_plan[i] = conv * gw * dens
            else:
                biomass_plan[i] = max(biomass_today[i], green_plan[i] * gw * dens)
            share = ((cls["built-up"][i] if "built-up" in use["converts_to_green"] else 0.0)
                     + (cls["bare"][i] if "bare" in use["converts_to_green"] else 0.0))
            if "cropland" in use["target_cover"]:
                crop_plan[i] += share
            else:
                public_plan[i] += share

        # ---- floor area (systems.energy rule and constants)
        fa = floor_area(cfg, grid)
        floor_today = [fa["floor"][i] if self.inside[i] else 0.0 for i in range(n)]
        self.storey_m = fa["storey_m"]
        self.solar_kwp_per_m2_land = cfg["supply"]["ground"]["kwp_per_m2_land"]  # systems.energy ground solar
        # ---- solar (systems.energy): where a ground field may stand, and rooftop yield per m2 of roof
        frac = inside_fractions(grid, cfg, calllog=self.calllog)
        freed_e = set().union(set(), *plan_cells(grid, Path(cfg["inputs"]["plan_freed_land"])).values())
        housing_e = set().union(set(), *plan_cells(grid, Path(cfg["inputs"]["plan_districts"])).values())
        # planner fields: the ground solar rule without its resident step (residents stay under the panels)
        ok, _, self.pvout_min = ground_solar_cells(cfg, grid, frac, freed_e, housing_e, inhabited=True)
        self.solar_ok = bytearray(1 if i in ok else 0 for i in range(n))
        self.pv_days = cfg["supply"]["pvout"]["days_per_year"]
        self.pvout = [grid.v("solar_pvout", i) if grid.valid[i] else 0.0 for i in range(n)]
        rt = cfg["supply"]["rooftop"]
        roof_k = rt["usable_share_of_footprint"] * rt["kwp_per_m2"] * self.pv_days / 1000.0
        self.roof_mwh_per_m2 = [0.0 if self.any_zone[i] else roof_k * self.pvout[i] for i in range(n)]
        self.floor_per_res = sum(fa["floor"]) / cfg["inputs"]["check_city"]["population"]
        city = call_response(C_CITY_READ, self.calllog)
        k = demand_constants(cfg, city)
        self.energy_k = k  # h_kept, h_new, dt, eer
        floor_kept_plan = [floor_today[i] * (0.0 if self.freed[i] else 1.0) for i in range(n)]
        floor_new_plan = [moved_in[i] * self.floor_per_res for i in range(n)]
        built_plan = [built_today[i] * (0.0 if self.freed[i] else 1.0) for i in range(n)]

        # ---- use per cell in the plan
        use_plan = [None] * n
        for i in self.cells:
            use_plan[i] = self._derive_use(i, res_plan[i], built_plan[i], green_plan[i], crop_plan[i],
                                           self.freed_use.get(i))
        use_today = [None] * n
        for i in self.cells:
            use_today[i] = self._derive_use(i, pop_today[i], built_today[i], green_today[i], crop_today[i], None)

        self.today = {"res": pop_today, "built": built_today, "floor_kept": floor_today,
                      "floor_new": [0.0] * n, "green": green_today, "public": public_today,
                      "crop": crop_today, "tree": tree_today, "biomass": biomass_today, "use": use_today}
        self.plan = {"res": res_plan, "built": built_plan, "floor_kept": floor_kept_plan,
                     "floor_new": floor_new_plan, "green": green_plan, "public": public_plan,
                     "crop": crop_plan, "tree": list(tree_today), "biomass": biomass_plan, "use": use_plan}

        # ---- heat cells: thresholds of systems/shade_config.json, surely-inside rule of shade.py
        shade_cfg = self._json("systems/shade_config.json")
        hp = shade_cfg["heat_proxy"]
        self.heat_rule = {"min_residents_per_ha": hp["min_residents_per_ha"],
                          "min_built_share": hp["min_built_share"],
                          "max_tree_share": hp["max_tree_share"]}
        unsure = [not self.inside[i] or (self.share[i] is not None and self.share[i] < 0.9999)
                  for i in range(n)]
        queue = [i for i in range(n) if unsure[i]]
        while queue:
            y, x = divmod(queue.pop(), w)
            for yy in (y - 1, y, y + 1):
                for xx in (x - 1, x, x + 1):
                    if 0 <= yy < h and 0 <= xx < w:
                        j = yy * w + xx
                        if not unsure[j] and self.share[j] is None:
                            unsure[j] = True
                            queue.append(j)
        self.surely_inside = bytearray(n)
        for i in self.cells:
            y, x = divmod(i, w)
            near = any(unsure[yy * w + xx] for yy in (y - 1, y, y + 1) for xx in (x - 1, x, x + 1)
                       if 0 <= yy < h and 0 <= xx < w)
            self.surely_inside[i] = int(not unsure[i] and not near)

        # ---- metro and tram within 400 m (systems.transit rule: four 50 m samples per cell)
        from ..systems import transit as tr
        rails = self._json(f"data/raw/{C_RAIL}_export-features-railways.geojson")["features"]
        classes = tr.BASELINE_GROUPS["metro_and_tram"]
        lines = [pl for f in rails if f["properties"].get("class") in classes
                 for pl in tr.lines_of(f["geometry"])]
        idx = tr.LineIndex(lines, self.lat0_deg, tr.RADIUS_M)
        self.transit_radius_m = tr.RADIUS_M
        self.transit_w = [0.0] * n
        for i in self.cells:
            y, x = divmod(i, w)
            hits = 0
            for sy in (0.25, 0.75):
                for sx in (0.25, 0.75):
                    hits += idx.near(self.west + (x + sx) * px, self.north - (y + sy) * px)
            self.transit_w[i] = hits / 4

        # ---- shelters: sites and the walk limit
        sh_cfg = self._json("systems/shelters_config.json")
        self.walk_limit_m = float(sh_cfg["walk_limit_m"])
        self.m2_per_person = float(sh_cfg["m2_per_person"])
        sites = self._json("systems/shelters.geojson")["features"]
        self.shelter_sites = {}
        for f in sites:
            lon, lat = f["geometry"]["coordinates"][:2]
            p = f["properties"]
            self.shelter_sites[p["id"]] = {"lon": lon, "lat": lat,
                                           "capacity": p.get("capacity_people") or 0,
                                           "cell": self.cell_of(lon, lat),
                                           "receipt": p.get("receipt")}
        self.shelter_meta = self._json("systems/shelters_meta.json")
        self.shelter_cov_plan = self.shelter_coverage(self.shelter_sites.values())

        # ---- green access: offsets within 300 m (plan.green_access rule, on 100 m cells)
        self.green_min_share = GREEN_MIN_SHARE
        self.green_min_ha = MIN_HA
        self.green_max_m = MAX_DIST_M
        self.green_offsets = self.offsets_within(MAX_DIST_M)

        # ---- module values for anchors and calibration
        self.modules = self._module_values()
        self.objects = self._load_objects()
        for oid, o in self.objects.items():  # the plan's ground solar fields (systems/energy.geojson)
            if o["type"] == "solar_field":
                for i in self.object_cells(oid):
                    self.plan["use"][i] = "solar"
        self.lock = threading.Lock()

    # ------------------------------------------------------------------ helpers

    def _json(self, rel: str):
        return json.loads((self.root / rel).read_text(encoding="utf-8"))

    def _derive_use(self, i, res, built, green, crop, freed_use):
        if freed_use is not None:
            cover = freed_use["target_cover"]
            if "cropland" in cover:
                return "huerta"
            if "wetland" in cover:
                return "wetland"
            return "floodable_park" if self.zone["flood_river"][i] else "park"
        if res > 0.5:
            return "residential"
        if self.water[i] >= 0.5:
            return "water"
        if green >= 0.5:
            if crop >= 0.5:
                return "huerta"
            return "floodable_park" if self.zone["flood_river"][i] else "park"
        if built > 0:
            return "other"
        return "bare"

    def lonlat(self, i: int) -> tuple[float, float]:
        y, x = divmod(i, self.w)
        return self.west + (x + 0.5) * self.px, self.north - (y + 0.5) * self.px

    def cell_of(self, lon: float, lat: float):
        x, y = int((lon - self.west) / self.px), int((self.north - lat) / self.px)
        if 0 <= x < self.w and 0 <= y < self.h and self.inside[y * self.w + x]:
            return y * self.w + x
        return None

    def cell_polygon(self, i: int) -> dict:
        y, x = divmod(i, self.w)
        lon0, lon1 = self.west + x * self.px, self.west + (x + 1) * self.px
        lat1, lat0 = self.north - y * self.px, self.north - (y + 1) * self.px
        ring = [[round(lon0, 6), round(lat0, 6)], [round(lon1, 6), round(lat0, 6)],
                [round(lon1, 6), round(lat1, 6)], [round(lon0, 6), round(lat1, 6)],
                [round(lon0, 6), round(lat0, 6)]]
        return {"type": "Polygon", "coordinates": [ring]}

    def dist_m(self, a: int, b: int) -> float:
        (ay, ax), (by, bx) = divmod(a, self.w), divmod(b, self.w)
        return math.sqrt(((ax - bx) * self.kx) ** 2 + ((ay - by) * self.ky) ** 2)

    def offsets_within(self, radius_m: float) -> list:
        rx, ry = int(radius_m // self.kx) + 1, int(radius_m // self.ky) + 1
        return [(dx, dy) for dy in range(-ry, ry + 1) for dx in range(-rx, rx + 1)
                if (dx * self.kx) ** 2 + (dy * self.ky) ** 2 <= radius_m ** 2 + 1e-9]

    def neighbours(self, i: int, offsets: list):
        y, x = divmod(i, self.w)
        w, h = self.w, self.h
        for dx, dy in offsets:
            xx, yy = x + dx, y + dy
            if 0 <= xx < w and 0 <= yy < h:
                j = yy * w + xx
                if self.inside[j]:
                    yield j

    def rasterize(self, geom: dict) -> list[int]:
        """Cells of the city whose centre lies in the polygon (longitude, latitude)."""
        out = set()
        for poly in polygons(geom):
            xs = [p[0] for p in poly[0]]
            ys = [p[1] for p in poly[0]]
            x0 = max(0, int((min(xs) - self.west) / self.px) - 1)
            x1 = min(self.w - 1, int((max(xs) - self.west) / self.px) + 1)
            y0 = max(0, int((self.north - max(ys)) / self.px) - 1)
            y1 = min(self.h - 1, int((self.north - min(ys)) / self.px) + 1)
            for y in range(y0, y1 + 1):
                lat = self.north - (y + 0.5) * self.px
                for x in range(x0, x1 + 1):
                    i = y * self.w + x
                    if self.inside[i] and _in_rings(self.west + (x + 0.5) * self.px, lat, poly):
                        out.add(i)
        return sorted(out)

    def shelter_coverage(self, sites) -> list:
        """Per cell: shelter sites within the walk limit in a straight line from the centre.
        The walk on safe streets is never shorter, so this is an upper bound of the reach."""
        cov = [0] * self.n
        lim = self.walk_limit_m
        for s in sites:
            for i in self.cells_near_point(s["lon"], s["lat"], lim):
                cov[i] += 1
        return cov

    def cells_near_point(self, lon: float, lat: float, radius_m: float):
        mx = 111320 * math.cos(math.radians(lat))
        rx, ry = int(radius_m / (self.px * mx)) + 2, int(radius_m / (self.px * 110574)) + 2
        cx, cy = int((lon - self.west) / self.px), int((self.north - lat) / self.px)
        for y in range(max(0, cy - ry), min(self.h, cy + ry + 1)):
            clat = self.north - (y + 0.5) * self.px
            for x in range(max(0, cx - rx), min(self.w, cx + rx + 1)):
                i = y * self.w + x
                if not self.inside[i]:
                    continue
                clon = self.west + (x + 0.5) * self.px
                if math.hypot((clon - lon) * mx, (clat - lat) * 110574) <= radius_m:
                    yield i

    def _module_values(self) -> dict:
        gb = self.green_balance["balance"]
        ga = self._json("plan/green_access.json")
        shade = self._json("systems/shade_meta.json")["totals"]
        energy = self._json("systems/energy_meta.json")["demand"]
        transit = {n["id"]: n for n in self._json("data/numbers.d/transit.json")["numbers"]}
        tkey = "valencia.transit.metro_and_tram_400m."
        kpi = self.shelter_meta["kpi"]
        return {
            "green_area": {"today": gb["green_today_ha"], "plan": gb["green_plan_ha"],
                           "today_call_id": gb.get("today_call_id")},
            "biomass": {"today": gb["biomass_today_mgc"], "plan": gb["biomass_plan_mgc"]},
            "green_access": {
                "today": ga["today"]["residents_within_300m"] / ga["today"]["residents_total"],
                "plan": ga["plan"]["residents_within_300m"] / ga["plan"]["residents_total"]},
            "heat": {"plan": shade["residents_in_heat_cells"]},
            "solar": {"plan": self._json("systems/energy_meta.json")["register"]["rooftop_yield_gwh"]
                      + self._json("systems/energy_meta.json")["register"]["ground_yield_gwh"]},
            "energy": {"plan": energy["peak_cooling_mw"],
                       "floor_new_m2": energy["floor_area_new_km2"] * 1e6,
                       "floor_today_m2": energy["floor_area_today_km2"] * 1e6},
            "transit": {"today": transit[tkey + "today_share"]["value"],
                        "plan": transit[tkey + "plan_share"]["value"]},
            "shelter": {"plan": kpi["residents_within_limit"] / kpi["residents_declared"],
                        "receipts": kpi.get("receipt_calls") or []},
        }

    def _load_objects(self) -> dict:
        objs = {}
        for f in self._json("features/flood_park.geojson")["features"]:
            p = f["properties"]
            objs[f"flood_park:{p['id']}"] = {
                "type": "park", "label": p.get("title", p["id"]).split(":")[0],
                "size": round(p["area_m2"] / 1e4, 1), "size_unit": "ha",
                "source": "features/flood_park.geojson", "geometry": f["geometry"]}
        for f in self._json("plan/districts.geojson")["features"]:
            p = f["properties"]
            objs[f"district:{p['id']}"] = {
                "type": "housing", "label": f"Housing district {p['id']}",
                "size": p["residents"], "size_unit": "residents",
                "source": "plan/districts.geojson", "geometry": f["geometry"]}
        for sid, s in self.shelter_sites.items():
            if s["cell"] is None:
                continue
            objs[f"shelter:{sid}"] = {
                "type": "shelter", "label": f"Shelter {sid}", "size": s["capacity"],
                "size_unit": "places", "source": "systems/shelters.geojson",
                "geometry": self.cell_polygon(s["cell"]), "site": sid}
        for f in self._json("systems/energy.geojson")["features"]:
            p = f["properties"]
            if p.get("kind") == "ground_pv":
                objs[f"solar:{p['id']}"] = {
                    "type": "solar_field", "label": f"Ground solar {p['id']}",
                    "size": round(p["kwp"] / 1000, 2), "size_unit": "MWp",
                    "source": "systems/energy.geojson", "geometry": f["geometry"],
                    "mwh": p["mwh_per_year"]}
        for f in self._json("systems/shade.geojson")["features"]:
            p = f["properties"]
            if p.get("kind") == "wetland":
                objs[f"wetland:{p['id']}"] = {
                    "type": "wetland", "label": p.get("title", p["id"]),
                    "size": round(p["area_m2"] / 1e4, 1), "size_unit": "ha",
                    "source": "systems/shade.geojson", "geometry": f["geometry"]}
        self._object_cells = {}
        return objs

    def object_cells(self, object_id: str) -> list[int]:
        if object_id not in self._object_cells:
            obj = self.objects[object_id]
            if obj["type"] == "shelter":
                cells = [self.shelter_sites[obj["site"]]["cell"]]
            else:
                cells = self.rasterize(obj["geometry"])
            self._object_cells[object_id] = cells
        return self._object_cells[object_id]


_STATES: dict[str, CityState] = {}
_LOCK = threading.Lock()


def get_state(project_id: str) -> CityState | None:
    """The cached state of a project, read on first use; None if the project has no plan cells."""
    if project_id not in SUPPORTED:
        return None
    with _LOCK:
        if project_id not in _STATES:
            _STATES[project_id] = CityState(project_id)
        return _STATES[project_id]


def receive_index(state: CityState) -> list:
    """Cell offsets sorted by the plan's distance and tie rule ((squared distance, cell index)),
    so that walking them from a source yields receiving cells in the order plan.build sorts them."""
    if not hasattr(state, "_offsets_sorted"):
        w, h, kx, ky = state.w, state.h, state.kx, state.ky
        offs = [((dx * kx) ** 2 + (dy * ky) ** 2, dy * w + dx, dx, dy)
                for dy in range(-h + 1, h) for dx in range(-w + 1, w)]
        offs.sort()
        state._offsets_sorted = offs
    return state._offsets_sorted


def components(cells, w: int, h: int) -> list:
    """Groups of cells that touch at an edge or a corner."""
    todo = set(cells)
    out = []
    while todo:
        start = todo.pop()
        comp = [start]
        stack = [start]
        while stack:
            y, x = divmod(stack.pop(), w)
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    yy, xx = y + dy, x + dx
                    if 0 <= yy < h and 0 <= xx < w:
                        j = yy * w + xx
                        if j in todo:
                            todo.discard(j)
                            comp.append(j)
                            stack.append(j)
        out.append(comp)
    return out

