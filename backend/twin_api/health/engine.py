"""Multi-city physical simulation and City Health evaluator per revision."""

from __future__ import annotations

import heapq
import math
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any

from ..analyze.common import PointIndex, feature_point
from ..city.build import Frame
from ..grid import COMPARED, num
from ..network import connect, is_cut, node_near, sample_road
from ..systems.common import geom_centroid, polygon_area_m2
from .models import (
    CityHealthEvaluation,
    HeadlineImpact,
    HealthLock,
    HealthMetric,
    HealthPillar,
)
from .state_loader import CitySnapshot, GridAsset

RECIPE = "twin_api.health.engine@1"

PILLAR_WEIGHTS = {
    "life_safety": 0.30,
    "lifelines": 0.25,
    "energy_grid": 0.15,
    "climate_heat": 0.15,
    "livability_carbon": 0.15,
}
PILLAR_LABELS = {
    "life_safety": "Life Safety & Hazard Immunity",
    "lifelines": "Lifelines & Safe-Street Connectivity",
    "energy_grid": "Energy & Grid Resilience",
    "climate_heat": "Microclimate & Heat Stress",
    "livability_carbon": "Livability, Access & Carbon",
}

GREEN_COVER = (
    "tree cover",
    "shrubland",
    "grassland",
    "cropland",
    "wetland",
    "mangroves",
    "moss and lichen",
)
PUBLIC_GREEN_COVER = ("tree cover", "shrubland", "grassland", "wetland", "mangroves")
HAZARD_NAMES = {
    "flood_river:in_zone": "flood_river",
    "flood_coast": "flood_coast",
    "liquefaction:in_zone": "liquefaction",
    "landslide:in_zone": "landslide",
    "wildfire:in_zone": "wildfire",
}
WALK_EXCLUDE_CLASSES = {"motorway", "motorway_link", "trunk", "trunk_link"}

# TABULA / Valencia systems/config.json thermodynamic & solar constants, plus Röck et al. 2020.
H_KEPT_W_M2K = 2.4
H_NEW_W_M2K = 1.4
COOLING_EER = 2.8
ROOF_USABLE_SHARE = 0.294
ROOF_KWP_PER_M2 = 0.2
EMBODIED_T_CO2_PER_M2 = 0.335


def _pct_delta(curr: float | None, base: float | None) -> float | None:
    if curr is None or base is None or abs(base) < 1e-9:
        return None
    return round(100.0 * (curr - base) / base, 2)


def _cell_geometry(hazards: GridAsset) -> tuple[list[float], Frame, float, float]:
    m = hazards.meta
    w, h, px, west, north = m["width"], m["height"], m["pixel_deg"], m["west"], m["north"]
    lat0 = north - h * px / 2.0
    frame = Frame(west + w * px / 2.0, lat0)
    kx = px * 111320.0 * math.cos(math.radians(lat0))
    ky = px * 110574.0
    row_ha = [
        (px * 111320.0 * math.cos(math.radians(north - (y + 0.5) * px))) * (px * 110574.0) / 1e4
        for y in range(h)
    ]
    return row_ha, frame, kx, ky


def _cell_of(meta: dict[str, Any], lon: float, lat: float) -> int | None:
    w, h, px = meta["width"], meta["height"], meta["pixel_deg"]
    c = math.floor((lon - meta["west"]) / px)
    r = math.floor((meta["north"] - lat) / px)
    if 0 <= r < h and 0 <= c < w:
        return r * w + c
    return None


def _sample_matching(target: GridAsset | None, ref_meta: dict[str, Any], band: str, idx: int) -> float:
    if target is None or band not in target.bands:
        return math.nan
    tm = target.meta
    if (
        tm["width"] == ref_meta["width"]
        and tm["height"] == ref_meta["height"]
        and abs(tm["pixel_deg"] - ref_meta["pixel_deg"]) < 1e-12
    ):
        return target.bands[band][idx]
    y, x = divmod(idx, ref_meta["width"])
    lon = ref_meta["west"] + (x + 0.5) * ref_meta["pixel_deg"]
    lat = ref_meta["north"] - (y + 0.5) * ref_meta["pixel_deg"]
    ti = _cell_of(tm, lon, lat)
    return math.nan if ti is None else target.bands[band][ti]


def _hazard_arrays(snap: CitySnapshot) -> dict[str, Any]:
    hz = snap.grids["grid.hazards"]
    m = hz.meta
    n = m["width"] * m["height"]
    pop_band = hz.bands["population"]
    built_band = hz.bands.get("built_surface") or [0.0] * n
    inside = [not math.isnan(pop_band[i]) for i in range(n)]
    counted = [h for h in COMPARED if h in hz.bands]
    pga_band = hz.bands.get("quake_pga")
    depth_band = hz.bands.get("flood_river")
    flood50 = snap.grids.get("grid.flood")

    zone_share: dict[str, list[float]] = {HAZARD_NAMES[h]: [0.0] * n for h in counted}
    max_zone = [0.0] * n
    sev = [0.0] * n

    for i in range(n):
        if not inside[i]:
            continue
        mz = 0.0
        ms = 0.0
        for h in counted:
            hname = HAZARD_NAMES[h]
            z = num(hz.bands[h][i])
            if hname == "liquefaction" and pga_band is not None:
                if num(pga_band[i]) < 0.1:
                    z = 0.0
            zone_share[hname][i] = z
            if z > mz:
                mz = z
            if z > 0:
                if hname == "flood_river":
                    d = math.nan
                    if flood50 is not None and "flood_river" in flood50.bands:
                        d = _sample_matching(flood50, m, "flood_river", i)
                    if math.isnan(d) and depth_band is not None:
                        d = depth_band[i]
                    factor = 0.7 if math.isnan(d) else min(1.0, 0.25 + 0.5 * max(0.0, d))
                elif hname == "flood_coast":
                    factor = 1.0
                elif hname == "wildfire":
                    factor = 1.0
                elif hname == "landslide":
                    factor = 0.85
                else:
                    factor = 0.8
                ms = max(ms, z * factor)
        max_zone[i] = mz
        sev[i] = min(1.0, ms)

    return {
        "inside": inside,
        "counted": [HAZARD_NAMES[h] for h in counted],
        "zone_share": zone_share,
        "max_zone": max_zone,
        "severity": sev,
        "pop_today": [num(pop_band[i]) if inside[i] else 0.0 for i in range(n)],
        "built_today": [num(built_band[i]) if inside[i] else 0.0 for i in range(n)],
    }


def _cover_arrays(snap: CitySnapshot, inside: list[bool]) -> dict[str, list[float]]:
    hz = snap.grids["grid.hazards"]
    m = hz.meta
    n = m["width"] * m["height"]
    cover = snap.grids.get("grid.cover")
    green = [0.0] * n
    public_green = [0.0] * n
    tree = [0.0] * n
    biomass = [0.0] * n
    solar = [0.0] * n
    wind = [0.0] * n
    cdd = [0.0] * n
    ndvi = [math.nan] * n

    if cover is None:
        return {
            "has_cover": False,
            "green": green,
            "public_green": public_green,
            "tree": tree,
            "biomass": biomass,
            "solar": solar,
            "wind": wind,
            "cdd": cdd,
            "ndvi": ndvi,
        }

    same = (
        cover.meta["width"] == m["width"]
        and cover.meta["height"] == m["height"]
        and abs(cover.meta["pixel_deg"] - m["pixel_deg"]) < 1e-12
    )
    g_bands = [cover.bands["land_cover:" + g] for g in GREEN_COVER if "land_cover:" + g in cover.bands]
    pg_bands = [cover.bands["land_cover:" + g] for g in PUBLIC_GREEN_COVER if "land_cover:" + g in cover.bands]
    tree_b = cover.bands.get("land_cover:tree cover")
    bio_b = cover.bands.get("biomass")
    sol_b = cover.bands.get("solar_pvout")
    wnd_b = cover.bands.get("wind_power_100m")
    cdd_b = cover.bands.get("cooling_degree_days")
    ndvi_b = cover.bands.get("greenness")

    for i in range(n):
        if not inside[i]:
            continue
        if same:
            ti = i
        else:
            y, x = divmod(i, m["width"])
            ti = _cell_of(cover.meta, m["west"] + (x + 0.5) * m["pixel_deg"], m["north"] - (y + 0.5) * m["pixel_deg"])
        if ti is None:
            continue
        green[i] = min(1.0, sum(num(b[ti]) for b in g_bands))
        public_green[i] = min(1.0, sum(num(b[ti]) for b in pg_bands))
        if tree_b is not None:
            tree[i] = num(tree_b[ti])
        if bio_b is not None:
            biomass[i] = num(bio_b[ti])
        if sol_b is not None:
            solar[i] = num(sol_b[ti])
        if wnd_b is not None:
            wind[i] = num(wnd_b[ti])
        if cdd_b is not None:
            cdd[i] = num(cdd_b[ti])
        if ndvi_b is not None:
            ndvi[i] = ndvi_b[ti]

    return {
        "has_cover": True,
        "has_biomass": bio_b is not None,
        "has_solar": sol_b is not None,
        "has_wind": wnd_b is not None,
        "has_cdd": cdd_b is not None,
        "has_ndvi": ndvi_b is not None,
        "has_tree": tree_b is not None,
        "green": green,
        "public_green": public_green,
        "tree": tree,
        "biomass": biomass,
        "solar": solar,
        "wind": wind,
        "cdd": cdd,
        "ndvi": ndvi,
    }


def _floor_areas(snap: CitySnapshot, inside: list[bool], built: list[float]) -> tuple[list[float], float, bool]:
    hz = snap.grids["grid.hazards"]
    m = hz.meta
    n = m["width"] * m["height"]
    hb = snap.grids.get("grid.building_height")
    if hb is None or "building_height_100m" not in hb.bands:
        return [built[i] * 1.5 if inside[i] else 0.0 for i in range(n)], 3.2, False

    storey_m = 3.2
    bld_layer = snap.layers.get("osm.buildings")
    if bld_layer and bld_layer.features:
        fp_all: dict[int, float] = {}
        fp_known: dict[int, float] = {}
        fp_floors: dict[int, float] = {}
        for f in bld_layer.features:
            g = f.get("geometry") or {}
            if g.get("type") not in ("Polygon", "MultiPolygon"):
                continue
            ci = _cell_of(m, *geom_centroid(g))
            if ci is None or not inside[ci]:
                continue
            a = polygon_area_m2(g)
            fp_all[ci] = fp_all.get(ci, 0.0) + a
            fl = (f.get("properties") or {}).get("num_floors")
            if isinstance(fl, (int, float)) and fl > 0:
                fp_known[ci] = fp_known.get(ci, 0.0) + a
                fp_floors[ci] = fp_floors.get(ci, 0.0) + a * float(fl)
        num_s = den_s = 0.0
        for ci, tot_a in fp_all.items():
            if tot_a > 0 and fp_known.get(ci, 0.0) >= 0.5 * tot_a and built[ci] > 0:
                hv = _sample_matching(hb, m, "building_height_100m", ci)
                if not math.isnan(hv) and hv > 0:
                    num_s += built[ci] * hv
                    den_s += built[ci] * (fp_floors[ci] / fp_known[ci])
        if den_s > 0:
            storey_m = min(5.0, max(2.4, num_s / den_s))

    floor = [0.0] * n
    for i in range(n):
        if not inside[i] or built[i] <= 0:
            continue
        hv = _sample_matching(hb, m, "building_height_100m", i)
        if math.isnan(hv) or hv <= 0:
            floor[i] = built[i]
        else:
            floor[i] = built[i] * max(1.0, hv / storey_m)
    return floor, storey_m, True


# Residents of tolerance for rounding stored states (3 decimals in plan/cells.csv) and
# the move-in test: a cell counts as receiving only when it gained at least this many
# residents, and as over the cap only when its residents exceed cap x area by this much.
RES_EPS = 0.5


def _density_cap(res_today: list[float], inside: list[bool], row_ha: list[float], w: int) -> tuple[float, bool]:
    """The 90th percentile of residents per hectare over today's populated interior cells,
    the rule twin_api.plan.build applies (its dens list covers all populated interior
    cells, not only safe ones). Returns (cap_per_ha, fallback_used); the 250/ha fallback
    applies when fewer than 20 populated cells exist."""
    dens = sorted(
        res_today[i] / row_ha[i // w]
        for i in range(len(res_today))
        if inside[i] and res_today[i] > 0
    )
    if len(dens) < 20 or not dens:
        return 250.0, True
    return dens[int(round(0.90 * (len(dens) - 1)))], False


def _road_lifelines(
    snap: CitySnapshot,
    hz_data: dict[str, Any],
    res: list[float],
    shelters: list[tuple[float, float]],
    frame: Frame,
) -> dict[str, Any]:
    roads = snap.layers.get("osm.roads")
    if roads is None or not roads.features:
        return {"available": False, "reason": "osm.roads layer is missing from this revision"}
    hz = snap.grids["grid.hazards"]
    m = hz.meta
    w, h = m["width"], m["height"]
    inside = hz_data["inside"]
    max_zone = hz_data["max_zone"]

    def cell_of_trunc(lon: float, lat: float) -> int | None:
        return _cell_of(m, lon, lat)

    kept = []
    walk_adj: dict[tuple[float, float], list[tuple[tuple[float, float], float]]] = defaultdict(list)
    safe_cell_nodes: dict[int, tuple[float, float]] = {}

    for feat in roads.features:
        g = feat.get("geometry") or {}
        if g.get("type") != "LineString":
            continue
        coords = g.get("coordinates") or []
        if len(coords) < 2:
            continue
        seg = sample_road(coords, cell_of_trunc, max_zone)
        if is_cut(seg, 0.0, "bridge"):
            continue
        kept.append(seg)
        cls = str((feat.get("properties") or {}).get("class") or (feat.get("properties") or {}).get("highway") or "").lower()
        if cls in WALK_EXCLUDE_CLASSES:
            continue
        keys = seg["keys"]
        for c in seg["cells"]:
            safe_cell_nodes.setdefault(c, keys[0])
        for k0, k1, (lon0, lat0, *_), (lon1, lat1, *_) in zip(keys, keys[1:], coords, coords[1:]):
            x0, y0 = frame.xy(lon0, lat0)
            x1, y1 = frame.xy(lon1, lat1)
            d = math.hypot(x1 - x0, y1 - y0)
            walk_adj[k0].append((k1, d))
            walk_adj[k1].append((k0, d))

    if not kept:
        return {
            "available": True,
            "network_survival_share": 0.0,
            "shelter_500m_share": 0.0 if shelters else None,
            "receipt_ids": roads.receipt_ids,
        }

    uf, cell_node = connect(kept)
    comp_pop: Counter = Counter()
    safe_pop = 0.0
    for i in range(w * h):
        if not inside[i] or max_zone[i] > 0 or res[i] <= 0:
            continue
        safe_pop += res[i]
        nd = node_near(cell_node, i, w, h)
        if nd is not None:
            comp_pop[uf.find(nd)] += res[i]
    lcc_pop = max(comp_pop.values(), default=0.0)
    survival_share = lcc_pop / safe_pop if safe_pop > 0 else 1.0

    # Safe-street Dijkstra (500 m) from all safe shelter nodes simultaneously.
    shelter_share = None
    if shelters and walk_adj:
        dist: dict[tuple[float, float], float] = {}
        heap: list[tuple[float, tuple[float, float]]] = []
        node_list = list(walk_adj.keys())
        # Map cell -> nodes in cell for fast snapping of shelters
        cell_walk_nodes: dict[int, list[tuple[float, float]]] = defaultdict(list)
        for nk in node_list:
            ci = _cell_of(m, nk[0], nk[1])
            if ci is not None:
                cell_walk_nodes[ci].append(nk)
        for slon, slat in shelters:
            ci = _cell_of(m, slon, slat)
            if ci is None or max_zone[ci] > 0:
                continue
            sx, sy = frame.xy(slon, slat)
            cy, cx = divmod(ci, w)
            best_nk = None
            best_d = 350.0
            for dy in range(-2, 3):
                for dx in range(-2, 3):
                    ny, nx = cy + dy, cx + dx
                    if 0 <= ny < h and 0 <= nx < w:
                        for nk in cell_walk_nodes.get(ny * w + nx, ()):
                            nxm, nym = frame.xy(nk[0], nk[1])
                            dd = math.hypot(nxm - sx, nym - sy)
                            if dd < best_d:
                                best_d, best_nk = dd, nk
            if best_nk is not None and best_d < dist.get(best_nk, math.inf):
                dist[best_nk] = best_d
                heapq.heappush(heap, (best_d, best_nk))
        while heap:
            d, u = heapq.heappop(heap)
            if d > dist.get(u, math.inf) or d > 500.0:
                continue
            for v, w_m in walk_adj[u]:
                nd = d + w_m
                if nd <= 500.0 and nd < dist.get(v, math.inf):
                    dist[v] = nd
                    heapq.heappush(heap, (nd, v))

        covered_res = 0.0
        tot_res = 0.0
        for i in range(w * h):
            if not inside[i] or res[i] <= 0:
                continue
            tot_res += res[i]
            if max_zone[i] > 0:
                continue
            nk = safe_cell_nodes.get(i)
            if nk is None:
                cy, cx = divmod(i, w)
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        ny, nx = cy + dy, cx + dx
                        if 0 <= ny < h and 0 <= nx < w and (ny * w + nx) in safe_cell_nodes:
                            nk = safe_cell_nodes[ny * w + nx]
                            break
                    if nk is not None:
                        break
            if nk is not None and dist.get(nk, math.inf) <= 500.0:
                covered_res += res[i]
        shelter_share = covered_res / tot_res if tot_res > 0 else 0.0

    return {
        "available": True,
        "network_survival_share": survival_share,
        "shelter_500m_share": shelter_share,
        "receipt_ids": roads.receipt_ids,
    }


def _evaluate_single(snap: CitySnapshot, hz_data: dict[str, Any], cov: dict[str, Any],
                     row_ha: list[float], frame: Frame, kx: float, ky: float,
                     floor_base: list[float], cap_per_ha: float) -> dict[str, Any]:
    hz = snap.grids["grid.hazards"]
    m = hz.meta
    w, h = m["width"], m["height"]
    n = w * h
    inside = hz_data["inside"]
    max_zone = hz_data["max_zone"]
    sev = hz_data["severity"]

    ps = snap.proposal_state
    if ps is not None and len(ps.res) == n:
        res = ps.res
        built = ps.built
        green = ps.green
        biomass = ps.biomass
        mean_move_m = ps.mean_move_m
        unplaced = ps.unplaced_residents
        new_floor_m2 = ps.new_floor_m2
        solar_fields_gwh = ps.solar_fields_gwh
        shelters = list(ps.shelters)
    else:
        res = hz_data["pop_today"]
        built = hz_data["built_today"]
        green = cov["green"]
        biomass = cov["biomass"]
        mean_move_m = 0.0
        unplaced = 0.0
        new_floor_m2 = 0.0
        solar_fields_gwh = 0.0
        shelters = []

    # Floor area scales proportionally with built surface; new housing adds today's m2/person.
    total_res_today = sum(hz_data["pop_today"])
    total_floor_today = sum(floor_base)
    m2_per_person = total_floor_today / total_res_today if total_res_today > 0 else 40.0
    floor = [0.0] * n
    for i in range(n):
        if not inside[i]:
            continue
        if ps is not None and len(ps.res) == n:
            if built[i] <= 0:
                floor[i] = 0.0
            else:
                kept_ratio = min(1.0, built[i] / hz_data["built_today"][i]) if hz_data["built_today"][i] > 0 else 1.0
                added_res = max(0.0, res[i] - hz_data["pop_today"][i])
                floor[i] = floor_base[i] * kept_ratio + added_res * m2_per_person
        else:
            floor[i] = floor_base[i]

    total_res = sum(res)
    total_floor = sum(floor)
    exposed_res = sum(res[i] * max_zone[i] for i in range(n) if inside[i])
    exposed_res_cells = sum(res[i] for i in range(n) if inside[i] and max_zone[i] > 0)
    sev_exposed_res = sum(res[i] * sev[i] for i in range(n) if inside[i])
    sev_exposed_floor = sum(floor[i] * sev[i] for i in range(n) if inside[i])
    zone_built = {
        hz_name: sum(built[i] * hz_data["zone_share"][hz_name][i] for i in range(n) if inside[i])
        for hz_name in hz_data["counted"]
    }

    # Buildings exposed (outside cleared cells when a proposal state exists)
    bld_layer = snap.layers.get("osm.buildings")
    bld_total = 0
    bld_exposed = 0
    if bld_layer and bld_layer.features:
        for f in bld_layer.features:
            g = f.get("geometry") or {}
            if g.get("type") not in ("Polygon", "MultiPolygon"):
                continue
            ci = _cell_of(m, *geom_centroid(g))
            if ci is None or not inside[ci]:
                continue
            if ps is not None and built[ci] <= 0 and hz_data["built_today"][ci] > 0:
                continue
            bld_total += 1
            if max_zone[ci] > 0:
                bld_exposed += 1

    # Density cap check (plan rule: the cap limits move-ins only; a cell counts as
    # receiving when it gained residents, not when stored values merely re-round).
    over_cap = 0
    for i in range(n):
        if inside[i] and res[i] > hz_data["pop_today"][i] + RES_EPS:
            if res[i] > cap_per_ha * row_ha[i // w] + RES_EPS:
                over_cap += 1

    # Amenities survival + safe shelters fallback
    am_layer = snap.layers.get("osm.amenities")
    services_safe_share = None
    school_pts: list[tuple[float, float]] = []
    health_pts: list[tuple[float, float]] = []
    if am_layer and am_layer.features:
        svc_tot = svc_safe = 0
        for f in am_layer.features:
            pt = feature_point(f)
            if not pt:
                continue
            ci = _cell_of(m, pt[0], pt[1])
            if ci is None or not inside[ci]:
                continue
            props = f.get("properties") or {}
            cat = str(props.get("category") or props.get("kind") or "").lower()
            if cat in ("hospital", "school", "fire_station", "shelter", "health"):
                svc_tot += 1
                if max_zone[ci] == 0:
                    svc_safe += 1
                    if not shelters and cat in ("shelter", "school", "hospital"):
                        shelters.append(pt)
            if cat == "school":
                school_pts.append((frame.xy(pt[0], pt[1])))
            elif cat in ("hospital", "health"):
                health_pts.append((frame.xy(pt[0], pt[1])))
        if svc_tot > 0:
            services_safe_share = svc_safe / svc_tot

    # Road connectivity + shelter safe-street 500 m walk
    road_res = _road_lifelines(snap, hz_data, res, shelters, frame)

    # Energy & grid
    cdd_vals = [cov["cdd"][i] for i in range(n) if inside[i] and cov["cdd"][i] > 0]
    has_cdd = cov.get("has_cdd") and bool(cdd_vals)
    cooling_demand_gwh = None
    if has_cdd:
        cooling_demand_gwh = sum(
            24.0 * cov["cdd"][i] * (H_NEW_W_M2K if ps and res[i] > hz_data["pop_today"][i] else H_KEPT_W_M2K)
            / COOLING_EER * floor[i] / 1e9
            for i in range(n) if inside[i] and floor[i] > 0
        )

    solar_supply_gwh = None
    if cov.get("has_solar"):
        rooftop_gwh = sum(
            ROOF_USABLE_SHARE * built[i] * ROOF_KWP_PER_M2 * cov["solar"][i] * 365.25 / 1e6
            for i in range(n) if inside[i] and built[i] > 0 and max_zone[i] == 0
        )
        solar_supply_gwh = rooftop_gwh + solar_fields_gwh

    grid_survival = None
    sub_layer = snap.layers.get("osm.substations")
    if sub_layer and sub_layer.features:
        st = ss = 0
        for f in sub_layer.features:
            pt = feature_point(f)
            if pt:
                ci = _cell_of(m, pt[0], pt[1])
                if ci is not None and inside[ci]:
                    st += 1
                    if max_zone[ci] == 0:
                        ss += 1
        if st > 0:
            grid_survival = ss / st

    # Heat stress & microclimate
    hot_band = hz.bands.get("hot_days")
    heat_immunity = None
    if hot_band is not None and cov.get("has_ndvi"):
        pop_rows = [
            (i, res[i], hot_band[i], cov["ndvi"][i], cov["tree"][i] if cov.get("has_tree") else 0.0)
            for i in range(n)
            if inside[i] and res[i] > 0 and not math.isnan(hot_band[i]) and not math.isnan(cov["ndvi"][i])
        ]
        if pop_rows:
            hots = sorted(r[2] for r in pop_rows)
            ndvis = sorted(r[3] for r in pop_rows)
            hot_med = hots[len(hots) // 2]
            ndvi_med = ndvis[len(ndvis) // 2]
            heat_res = sum(
                r[1] for r in pop_rows
                if r[2] >= hot_med and r[3] < ndvi_med and (not cov.get("has_tree") or r[4] < 0.1)
            )
            heat_immunity = max(0.0, 1.0 - heat_res / sum(r[1] for r in pop_rows))

    # Green area & 300 m green access + 350 m large park cooling
    cell_green_ha = [green[i] * row_ha[i // w] for i in range(n)]
    green_area_ha = sum(cell_green_ha[i] for i in range(n) if inside[i])
    biomass_t = sum(biomass[i] * row_ha[i // w] for i in range(n) if inside[i])

    # Connected green patches (>= 1 ha for WHO 300 m, >= 10 ha for Aram 2019 350 m cooling)
    green_cells = {i for i in range(n) if inside[i] and green[i] >= 0.5}
    seen_g: set[int] = set()
    pts_1ha: list[tuple[float, float]] = []
    pts_10ha: list[tuple[float, float]] = []
    for start in green_cells:
        if start in seen_g:
            continue
        comp = [start]
        seen_g.add(start)
        stack = [start]
        area = 0.0
        while stack:
            cur = stack.pop()
            area += row_ha[cur // w]
            cy, cx = divmod(cur, w)
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    ny, nx = cy + dy, cx + dx
                    if 0 <= ny < h and 0 <= nx < w:
                        nb = ny * w + nx
                        if nb in green_cells and nb not in seen_g:
                            seen_g.add(nb)
                            stack.append(nb)
                            comp.append(nb)
        if area >= 1.0:
            for c in comp:
                y, x = divmod(c, w)
                pts_1ha.append(frame.xy(m["west"] + (x + 0.5) * m["pixel_deg"], m["north"] - (y + 0.5) * m["pixel_deg"]))
        if area >= 10.0:
            for c in comp:
                y, x = divmod(c, w)
                pts_10ha.append(frame.xy(m["west"] + (x + 0.5) * m["pixel_deg"], m["north"] - (y + 0.5) * m["pixel_deg"]))

    def _pop_within(pts: list[tuple[float, float]], radius: float) -> float | None:
        if not pts or total_res <= 0:
            return 0.0 if total_res > 0 and cov.get("has_cover") else None
        idx = PointIndex(pts, max(200.0, radius))
        cov_r = 0.0
        for i in range(n):
            if inside[i] and res[i] > 0:
                y, x = divmod(i, w)
                px_m, py_m = frame.xy(m["west"] + (x + 0.5) * m["pixel_deg"], m["north"] - (y + 0.5) * m["pixel_deg"])
                if idx.nearest(px_m, py_m, radius) <= radius:
                    cov_r += res[i]
        return cov_r / total_res

    green_300m_share = _pop_within(pts_1ha, 300.0) if cov.get("has_cover") else None
    park_cool_350m_share = _pop_within(pts_10ha, 350.0) if cov.get("has_cover") else None
    school_300m_share = _pop_within(school_pts, 300.0) if school_pts else None
    health_600m_share = _pop_within(health_pts, 600.0) if health_pts else None

    # Transit 400 m
    rail_layer = snap.layers.get("osm.railways")
    transit_share = None
    if rail_layer and rail_layer.features:
        rail_pts: list[tuple[float, float]] = []
        for f in rail_layer.features:
            g = f.get("geometry") or {}
            t = g.get("type")
            if t == "LineString":
                for p in g.get("coordinates") or []:
                    rail_pts.append(frame.xy(p[0], p[1]))
            elif t == "MultiLineString":
                for line in g.get("coordinates") or []:
                    for p in line:
                        rail_pts.append(frame.xy(p[0], p[1]))
        if rail_pts:
            transit_share = _pop_within(rail_pts, 400.0)

    return {
        "total_res": total_res,
        "exposed_res": exposed_res,
        "exposed_res_cells": exposed_res_cells,
        "sev_safe_pop_share": 1.0 - sev_exposed_res / total_res if total_res > 0 else 1.0,
        "sev_safe_floor_share": 1.0 - sev_exposed_floor / total_floor if total_floor > 0 else 1.0,
        "zone_built": zone_built,
        "bld_total": bld_total,
        "bld_exposed": bld_exposed,
        "over_cap": over_cap,
        "mean_move_m": mean_move_m,
        "unplaced": unplaced,
        "new_floor_m2": new_floor_m2,
        "embodied_co2_t": new_floor_m2 * EMBODIED_T_CO2_PER_M2,
        "network_survival_share": road_res.get("network_survival_share") if road_res.get("available") else None,
        "shelter_500m_share": road_res.get("shelter_500m_share") if road_res.get("available") else None,
        "services_safe_share": services_safe_share,
        "cooling_demand_gwh": cooling_demand_gwh,
        "solar_supply_gwh": solar_supply_gwh,
        "clean_energy_ratio": (solar_supply_gwh / cooling_demand_gwh) if (solar_supply_gwh is not None and cooling_demand_gwh and cooling_demand_gwh > 0) else None,
        "grid_survival": grid_survival,
        "heat_immunity": heat_immunity,
        "park_cool_350m_share": park_cool_350m_share,
        "green_area_ha": green_area_ha,
        "biomass_t": biomass_t,
        "green_300m_share": green_300m_share,
        "school_300m_share": school_300m_share,
        "health_600m_share": health_600m_share,
        "transit_400m_share": transit_share,
        "road_receipts": road_res.get("receipt_ids", []),
    }


def _weighted_avg(items: list[tuple[float, float | None]]) -> tuple[float | None, float]:
    tot_w = sum(w for w, _ in items)
    avail = [(w, v) for w, v in items if v is not None]
    if not avail or tot_w <= 0:
        return None, 0.0
    aw = sum(w for w, _ in avail)
    score = sum(w * v for w, v in avail) / aw
    return round(max(0.0, min(100.0, score)), 1), round(aw / tot_w, 3)


def _metric(
    key: str,
    label: str,
    unit: str,
    base: float | None,
    curr: float | None,
    score: float | None,
    better: str,
    receipts: list[str],
    *,
    reason: str | None = None,
    assumptions: list[str] | None = None,
    decimals: int = 1,
) -> HealthMetric:
    if curr is None or not receipts:
        return HealthMetric(
            key=key, label=label, unit=unit, available=False,
            unavailable_reason=(
                reason or "Required source layer is absent in this revision"
            ) if curr is None else "The metric computed but no source receipts were recorded for it",
            better=better, receipt_ids=receipts, assumption_keys=assumptions or [],
        )
    b = round(base, decimals) if base is not None else None
    c = round(curr, decimals)
    d = round(c - b, decimals) if b is not None else None
    return HealthMetric(
        key=key, label=label, unit=unit, available=True,
        baseline=b, current=c, delta=d, delta_pct=_pct_delta(c, b),
        score=round(max(0.0, min(100.0, score)), 1) if score is not None else None,
        better=better, receipt_ids=receipts, assumption_keys=assumptions or [],
    )


def evaluate_city_health(current: CitySnapshot, baseline: CitySnapshot | None = None) -> CityHealthEvaluation:
    """Compute physical City Health evaluation comparing ``current`` against ``baseline``."""
    base_snap = baseline or current
    if "grid.hazards" not in current.grids:
        raise ValueError(f"{current.project_id} has no grid.hazards asset to evaluate")

    hz_data = _hazard_arrays(base_snap)
    cov = _cover_arrays(base_snap, hz_data["inside"])
    row_ha, frame, kx, ky = _cell_geometry(base_snap.grids["grid.hazards"])
    m = base_snap.grids["grid.hazards"].meta
    computed_cap, cap_fallback = _density_cap(hz_data["pop_today"], hz_data["inside"], row_ha, m["width"])
    # A proposal records the cap its solver used (the edge-aware percentile of
    # twin_api.plan.build); it outranks the approximation computed without inside_share.
    cap_per_ha = (
        current.proposal_state.cap_per_ha
        if current.proposal_state is not None and current.proposal_state.cap_per_ha > 0
        else computed_cap
    )
    floor_base, _storey_m, _has_height = _floor_areas(base_snap, hz_data["inside"], hz_data["built_today"])

    b = _evaluate_single(base_snap, hz_data, cov, row_ha, frame, kx, ky, floor_base, cap_per_ha)
    c = b if current is base_snap else _evaluate_single(current, hz_data, cov, row_ha, frame, kx, ky, floor_base, cap_per_ha)

    hz_receipts = base_snap.grids["grid.hazards"].receipt_ids
    cov_receipts = base_snap.grids["grid.cover"].receipt_ids if "grid.cover" in base_snap.grids else []
    bld_receipts = base_snap.layers["osm.buildings"].receipt_ids if "osm.buildings" in base_snap.layers else []
    am_receipts = base_snap.layers["osm.amenities"].receipt_ids if "osm.amenities" in base_snap.layers else []
    sub_receipts = base_snap.layers["osm.substations"].receipt_ids if "osm.substations" in base_snap.layers else []
    rail_receipts = base_snap.layers["osm.railways"].receipt_ids if "osm.railways" in base_snap.layers else []
    road_receipts = c["road_receipts"] or b["road_receipts"]

    # Locks
    pop_ok = round(c["total_res"]) == round(b["total_res"]) and round(c["unplaced"]) == 0
    zone_ok = round(c["exposed_res_cells"]) == 0
    built_over = [h for h in b["zone_built"] if round(c["zone_built"][h]) > round(b["zone_built"][h])]
    built_ok = not built_over
    cap_ok = c["over_cap"] == 0
    green_ok = (round(c["green_area_ha"], 1) >= round(b["green_area_ha"], 1)) and (round(c["biomass_t"]) >= round(b["biomass_t"]))

    locks = [
        HealthLock(
            key="everyone_stays",
            label="Everyone stays",
            ok=pop_ok,
            value=round(c["total_res"]),
            limit=round(b["total_res"]),
            detail=(
                f"All {round(c['total_res']):,} residents remain housed in the city."
                if pop_ok
                else f"{round(c['unplaced']):,} residents could not fit under the {cap_per_ha:.1f}/ha cap."
                if c["unplaced"] > 0
                else f"Residents total {round(c['total_res']):,}, expected {round(b['total_res']):,}."
            ),
        ),
        HealthLock(
            key="no_resident_in_zone",
            label="Zero residents in worst-case zones",
            ok=zone_ok,
            value=round(c["exposed_res_cells"]),
            limit=0,
            detail=(
                "0 residents live on cells touching any counted worst-case zone."
                if zone_ok
                else f"{round(c['exposed_res_cells']):,} residents remain on cells intersecting worst-case zones."
            ),
        ),
        HealthLock(
            key="built_not_more_exposed",
            label="Built surface not more exposed",
            ok=built_ok,
            value=round(sum(c["zone_built"].values())),
            limit=round(sum(b["zone_built"].values())),
            detail=(
                "No counted hazard zone has more built surface than baseline."
                if built_ok
                else f"Zones exceeding baseline built surface: {', '.join(built_over)}."
            ),
        ),
        HealthLock(
            key="density_cap",
            label=f"Density cap ({cap_per_ha:.1f}/ha)",
            ok=cap_ok,
            value=c["over_cap"],
            limit=0,
            detail=(
                "No receiving cell exceeds the 90th-percentile city density cap." if cap_ok
                else f"{c['over_cap']} cells exceed {cap_per_ha:.1f}/ha."
            ) + (" The cap fell back to 250/ha: fewer than 20 populated cells." if cap_fallback else ""),
        ),
        HealthLock(
            key="greener_than_today",
            label="Greener & carbon-richer than Today",
            ok=green_ok,
            value=round(c["green_area_ha"], 1),
            limit=round(b["green_area_ha"], 1),
            detail=f"Green land {c['green_area_ha']:,.1f} ha (Today {b['green_area_ha']:,.1f} ha); biomass {round(c['biomass_t']):,} t C (Today {round(b['biomass_t']):,} t C).",
        ),
    ]
    locks_passed = all(lk.ok for lk in locks)

    # Pillar 1: Life Safety
    p1_curr, p1_cov = _weighted_avg([(0.70, c["sev_safe_pop_share"] * 100.0), (0.30, c["sev_safe_floor_share"] * 100.0)])
    p1_base, _ = _weighted_avg([(0.70, b["sev_safe_pop_share"] * 100.0), (0.30, b["sev_safe_floor_share"] * 100.0)])
    people_saved = max(0, round(b["exposed_res"] - c["exposed_res"]))
    people_saved_pct = round(100.0 * people_saved / b["exposed_res"], 1) if b["exposed_res"] > 0 else 0.0
    p1_metrics = [
        _metric("safety.safe_pop_share", "Severity-weighted population outside hazards", "%",
                b["sev_safe_pop_share"] * 100, c["sev_safe_pop_share"] * 100, c["sev_safe_pop_share"] * 100,
                "higher", hz_receipts),
        _metric("safety.safe_floor_share", "Severity-weighted floor area outside hazards", "%",
                b["sev_safe_floor_share"] * 100, c["sev_safe_floor_share"] * 100, c["sev_safe_floor_share"] * 100,
                "higher", hz_receipts),
        _metric("safety.exposed_residents", "Residents in hazard zones (zone-share sum)", "residents",
                b["exposed_res"], c["exposed_res"], None, "lower", hz_receipts, decimals=0),
        _metric("safety.buildings_exposed", "Buildings in hazard zones", "buildings",
                b["bld_exposed"] if b["bld_total"] else None,
                c["bld_exposed"] if c["bld_total"] else None,
                None, "lower", bld_receipts + hz_receipts,
                reason="osm.buildings layer is missing", decimals=0),
    ]

    # Pillar 2: Lifelines
    p2_curr, p2_cov = _weighted_avg([
        (0.40, c["network_survival_share"] * 100.0 if c["network_survival_share"] is not None else None),
        (0.30, c["services_safe_share"] * 100.0 if c["services_safe_share"] is not None else None),
        (0.30, c["shelter_500m_share"] * 100.0 if c["shelter_500m_share"] is not None else None),
    ])
    p2_base, _ = _weighted_avg([
        (0.40, b["network_survival_share"] * 100.0 if b["network_survival_share"] is not None else None),
        (0.30, b["services_safe_share"] * 100.0 if b["services_safe_share"] is not None else None),
        (0.30, b["shelter_500m_share"] * 100.0 if b["shelter_500m_share"] is not None else None),
    ])
    p2_metrics = [
        _metric("lifelines.network_survival", "Safe residents on connected road network", "%",
                b["network_survival_share"] * 100 if b["network_survival_share"] is not None else None,
                c["network_survival_share"] * 100 if c["network_survival_share"] is not None else None,
                c["network_survival_share"] * 100 if c["network_survival_share"] is not None else None,
                "higher", road_receipts + hz_receipts, reason="osm.roads layer missing"),
        _metric("lifelines.services_safe", "Critical services outside worst-case zones", "%",
                b["services_safe_share"] * 100 if b["services_safe_share"] is not None else None,
                c["services_safe_share"] * 100 if c["services_safe_share"] is not None else None,
                c["services_safe_share"] * 100 if c["services_safe_share"] is not None else None,
                "higher", am_receipts + hz_receipts, reason="osm.amenities layer missing"),
        _metric("lifelines.shelter_500m", "Residents within 500 m safe-street shelter walk", "%",
                b["shelter_500m_share"] * 100 if b["shelter_500m_share"] is not None else None,
                c["shelter_500m_share"] * 100 if c["shelter_500m_share"] is not None else None,
                c["shelter_500m_share"] * 100 if c["shelter_500m_share"] is not None else None,
                "higher", road_receipts + am_receipts, reason="No safe shelter sites or road graph available"),
    ]

    # Pillar 3: Energy & Grid
    en_score_c = min(100.0, c["clean_energy_ratio"] * 100.0) if c["clean_energy_ratio"] is not None else None
    en_score_b = min(100.0, b["clean_energy_ratio"] * 100.0) if b["clean_energy_ratio"] is not None else None
    p3_curr, p3_cov = _weighted_avg([
        (0.60, en_score_c),
        (0.40, c["grid_survival"] * 100.0 if c["grid_survival"] is not None else None),
    ])
    p3_base, _ = _weighted_avg([
        (0.60, en_score_b),
        (0.40, b["grid_survival"] * 100.0 if b["grid_survival"] is not None else None),
    ])
    p3_metrics = [
        _metric("energy.cooling_self_sufficiency", "Local clean generation vs 2041-2060 cooling demand", "%",
                b["clean_energy_ratio"] * 100 if b["clean_energy_ratio"] is not None else None,
                c["clean_energy_ratio"] * 100 if c["clean_energy_ratio"] is not None else None,
                en_score_c, "higher", cov_receipts + hz_receipts,
                reason="cooling_degree_days or solar_pvout band missing"),
        _metric("energy.solar_supply_gwh", "Safe rooftop & ground solar yield", "GWh/yr",
                b["solar_supply_gwh"], c["solar_supply_gwh"], None, "higher", cov_receipts,
                reason="solar_pvout band missing"),
        _metric("energy.cooling_demand_gwh", "Projected 2041-2060 cooling demand", "GWh/yr",
                b["cooling_demand_gwh"], c["cooling_demand_gwh"], None, "lower", cov_receipts,
                reason="cooling_degree_days band missing"),
        _metric("energy.substations_safe", "Substations outside worst-case zones", "%",
                b["grid_survival"] * 100 if b["grid_survival"] is not None else None,
                c["grid_survival"] * 100 if c["grid_survival"] is not None else None,
                c["grid_survival"] * 100 if c["grid_survival"] is not None else None,
                "higher", sub_receipts + hz_receipts, reason="osm.substations layer missing"),
    ]

    # Pillar 4: Climate & Heat Stress
    p4_curr, p4_cov = _weighted_avg([
        (0.60, c["heat_immunity"] * 100.0 if c["heat_immunity"] is not None else None),
        (0.40, c["park_cool_350m_share"] * 100.0 if c["park_cool_350m_share"] is not None else None),
    ])
    p4_base, _ = _weighted_avg([
        (0.60, b["heat_immunity"] * 100.0 if b["heat_immunity"] is not None else None),
        (0.40, b["park_cool_350m_share"] * 100.0 if b["park_cool_350m_share"] is not None else None),
    ])
    p4_metrics = [
        _metric("heat.stress_immunity", "Residents outside heat-priority cells", "%",
                b["heat_immunity"] * 100 if b["heat_immunity"] is not None else None,
                c["heat_immunity"] * 100 if c["heat_immunity"] is not None else None,
                c["heat_immunity"] * 100 if c["heat_immunity"] is not None else None,
                "higher", hz_receipts + cov_receipts, reason="hot_days or greenness band missing"),
        _metric("heat.park_cooling_350m", "Residents within 350 m cooling reach of parks >= 10 ha", "%",
                b["park_cool_350m_share"] * 100 if b["park_cool_350m_share"] is not None else None,
                c["park_cool_350m_share"] * 100 if c["park_cool_350m_share"] is not None else None,
                c["park_cool_350m_share"] * 100 if c["park_cool_350m_share"] is not None else None,
                "higher", cov_receipts,
                assumptions=["park_cooling_distance_m", "park_cooling_min_area_ha"],
                reason="land_cover bands missing"),
    ]

    # Pillar 5: Livability & Carbon
    bio_ratio_c = min(1.0, c["biomass_t"] / b["biomass_t"]) if b["biomass_t"] > 0 else 1.0
    embodied_penalty = min(0.35, c["embodied_co2_t"] / max(1.0, b["biomass_t"] * 3.67) * 0.15) if b["biomass_t"] > 0 else 0.0
    carbon_score_c = max(0.0, (bio_ratio_c - embodied_penalty) * 100.0) if cov.get("has_biomass") else None
    carbon_score_b = 100.0 if cov.get("has_biomass") else None
    svc_access_c = (
        0.5 * c["school_300m_share"] + 0.5 * c["health_600m_share"]
        if c["school_300m_share"] is not None and c["health_600m_share"] is not None
        else c["school_300m_share"] if c["school_300m_share"] is not None
        else c["health_600m_share"]
    )
    svc_access_b = (
        0.5 * b["school_300m_share"] + 0.5 * b["health_600m_share"]
        if b["school_300m_share"] is not None and b["health_600m_share"] is not None
        else b["school_300m_share"] if b["school_300m_share"] is not None
        else b["health_600m_share"]
    )
    p5_curr, p5_cov = _weighted_avg([
        (0.35, c["green_300m_share"] * 100.0 if c["green_300m_share"] is not None else None),
        (0.30, svc_access_c * 100.0 if svc_access_c is not None else None),
        (0.15, c["transit_400m_share"] * 100.0 if c["transit_400m_share"] is not None else None),
        (0.20, carbon_score_c),
    ])
    p5_base, _ = _weighted_avg([
        (0.35, b["green_300m_share"] * 100.0 if b["green_300m_share"] is not None else None),
        (0.30, svc_access_b * 100.0 if svc_access_b is not None else None),
        (0.15, b["transit_400m_share"] * 100.0 if b["transit_400m_share"] is not None else None),
        (0.20, carbon_score_b),
    ])
    p5_metrics = [
        _metric("livability.green_300m", "Residents within 300 m of green space >= 1 ha", "%",
                b["green_300m_share"] * 100 if b["green_300m_share"] is not None else None,
                c["green_300m_share"] * 100 if c["green_300m_share"] is not None else None,
                c["green_300m_share"] * 100 if c["green_300m_share"] is not None else None,
                "higher", cov_receipts, reason="land_cover bands missing"),
        _metric("livability.services_access", "Residents within school (300 m) / health (600 m) walk", "%",
                svc_access_b * 100 if svc_access_b is not None else None,
                svc_access_c * 100 if svc_access_c is not None else None,
                svc_access_c * 100 if svc_access_c is not None else None,
                "higher", am_receipts,
                assumptions=["school_walk_radius_m", "health_walk_radius_m"],
                reason="osm.amenities layer missing"),
        _metric("livability.transit_400m", "Residents within 400 m of rail or tram", "%",
                b["transit_400m_share"] * 100 if b["transit_400m_share"] is not None else None,
                c["transit_400m_share"] * 100 if c["transit_400m_share"] is not None else None,
                c["transit_400m_share"] * 100 if c["transit_400m_share"] is not None else None,
                "higher", rail_receipts, reason="osm.railways layer missing"),
        _metric("livability.biomass_t", "Above-ground biomass carbon stock", "t C",
                b["biomass_t"], c["biomass_t"], carbon_score_c, "higher", cov_receipts, decimals=0),
        _metric("livability.embodied_co2_t", "Embodied carbon of relocation housing", "t CO2e",
                b["embodied_co2_t"], c["embodied_co2_t"], None, "lower", hz_receipts,
                assumptions=["embodied_co2_kg_per_m2_new_residential"], decimals=0),
    ]

    pillars = [
        HealthPillar(
            key="life_safety", label=PILLAR_LABELS["life_safety"], weight=PILLAR_WEIGHTS["life_safety"],
            score=p1_curr, baseline_score=p1_base,
            delta=round(p1_curr - p1_base, 1) if (p1_curr is not None and p1_base is not None) else None,
            data_coverage=p1_cov,
            summary=f"{people_saved:,} residents saved from worst-case zones ({people_saved_pct:.1f}% reduction).",
            metrics=p1_metrics,
        ),
        HealthPillar(
            key="lifelines", label=PILLAR_LABELS["lifelines"], weight=PILLAR_WEIGHTS["lifelines"],
            score=p2_curr, baseline_score=p2_base,
            delta=round(p2_curr - p2_base, 1) if (p2_curr is not None and p2_base is not None) else None,
            data_coverage=p2_cov,
            summary=(
                f"{c['network_survival_share'] * 100:.1f}% of safe residents stay on the main connected road graph."
                if c["network_survival_share"] is not None else "Road network data unavailable for this revision."
            ),
            metrics=p2_metrics,
        ),
        HealthPillar(
            key="energy_grid", label=PILLAR_LABELS["energy_grid"], weight=PILLAR_WEIGHTS["energy_grid"],
            score=p3_curr, baseline_score=p3_base,
            delta=round(p3_curr - p3_base, 1) if (p3_curr is not None and p3_base is not None) else None,
            data_coverage=p3_cov,
            summary=(
                f"Safe solar covers {c['clean_energy_ratio'] * 100:.1f}% of projected cooling demand."
                if c["clean_energy_ratio"] is not None else "Cooling or solar atlas bands unavailable."
            ),
            metrics=p3_metrics,
        ),
        HealthPillar(
            key="climate_heat", label=PILLAR_LABELS["climate_heat"], weight=PILLAR_WEIGHTS["climate_heat"],
            score=p4_curr, baseline_score=p4_base,
            delta=round(p4_curr - p4_base, 1) if (p4_curr is not None and p4_base is not None) else None,
            data_coverage=p4_cov,
            summary=(
                f"{c['heat_immunity'] * 100:.1f}% of residents sit outside high-heat, low-green priority cells."
                if c["heat_immunity"] is not None else "Heat or greenness layers unavailable."
            ),
            metrics=p4_metrics,
        ),
        HealthPillar(
            key="livability_carbon", label=PILLAR_LABELS["livability_carbon"], weight=PILLAR_WEIGHTS["livability_carbon"],
            score=p5_curr, baseline_score=p5_base,
            delta=round(p5_curr - p5_base, 1) if (p5_curr is not None and p5_base is not None) else None,
            data_coverage=p5_cov,
            summary=f"Green land delta: {c['green_area_ha'] - b['green_area_ha']:+.1f} ha; biomass {c['biomass_t'] - b['biomass_t']:+,.0f} t C.",
            metrics=p5_metrics,
        ),
    ]

    # Weakest-link composite score over available pillars
    avail = [p for p in pillars if p.score is not None]
    w_sum = sum(p.weight for p in avail) or 1.0
    weighted_mean = sum(p.weight * (p.score or 0.0) for p in avail) / w_sum
    bottleneck = min(avail, key=lambda p: p.score or 0.0) if avail else None
    bottleneck_score = bottleneck.score if bottleneck else 0.0
    overall = round(0.65 * weighted_mean + 0.35 * (bottleneck_score or 0.0), 1)

    base_avail = [p for p in pillars if p.baseline_score is not None]
    bw_sum = sum(p.weight for p in base_avail) or 1.0
    b_mean = sum(p.weight * (p.baseline_score or 0.0) for p in base_avail) / bw_sum
    b_min = min((p.baseline_score or 0.0) for p in base_avail) if base_avail else 0.0
    baseline_overall = round(0.65 * b_mean + 0.35 * b_min, 1)

    total_coverage = round(sum(p.weight * p.data_coverage for p in pillars), 3)
    assumptions = sorted({a for p in pillars for mt in p.metrics for a in mt.assumption_keys})
    receipts = sorted({*current.receipt_ids, *base_snap.receipt_ids})

    return CityHealthEvaluation(
        project_id=current.project_id,
        ref=current.ref,
        commit_hash=current.commit_hash,
        compare_to_ref=base_snap.ref,
        compare_to_commit=base_snap.commit_hash,
        overall_score=overall,
        baseline_overall_score=baseline_overall,
        compliant_score=overall if locks_passed else 0.0,
        weighted_mean_score=round(weighted_mean, 1),
        bottleneck_pillar=bottleneck.key if bottleneck else None,
        bottleneck_score=bottleneck_score,
        locks_passed=locks_passed,
        locks=locks,
        headline_impact=HeadlineImpact(
            people_saved=people_saved,
            people_saved_pct=people_saved_pct,
            exposed_baseline=round(b["exposed_res"]),
            exposed_current=round(c["exposed_res"]),
            buildings_protected=max(0, b["bld_exposed"] - c["bld_exposed"]),
            buildings_exposed_baseline=b["bld_exposed"],
            buildings_exposed_current=c["bld_exposed"],
            roads_connected_pct=round(c["network_survival_share"] * 100.0, 1) if c["network_survival_share"] is not None else None,
            clean_energy_ratio=round(c["clean_energy_ratio"], 3) if c["clean_energy_ratio"] is not None else None,
            green_delta_ha=round(c["green_area_ha"] - b["green_area_ha"], 1),
            mean_move_m=round(c["mean_move_m"], 1),
            unplaced_residents=round(c["unplaced"]),
        ),
        pillars=pillars,
        data_coverage=total_coverage,
        receipt_ids=receipts,
        assumption_keys=assumptions,
        recipe=RECIPE,
        cached=False,
        evaluated_at=datetime.now(timezone.utc).isoformat(),
    )
