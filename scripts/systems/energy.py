#!/usr/bin/env python3
"""Energy system for Valencia: sun, wind and the grid, sized for the hottest
projected cooling demand.

Reads only files that are already in the repo (data/raw from the call log,
plan/ from the housing plan) and writes:

  systems/energy.geojson    sites: rooftop_pv (per housing district and per
                            10 x 10-cell block of other stock outside the
                            zones), wind_cell, substation_today,
                            substation_new, power_line_today
  data/numbers.d/energy.json  every number, with call_ids, formula and source
  systems/energy.md         the method in short, with the headline numbers
  requests/energy.md        the toolkit checks this system still needs

Method (each constant is in CONST below with its source):

1. Demand. Degree-day method: thermal cooling energy = 24 h x CDD x H, with
   H = specific heat transfer coefficient x conditioned floor area; electricity
   = thermal / SEER. CDD is the cooling_degree_days layer (SSP5-8.5,
   2041-2060, base 18 C, per layers.json the worst case is the models' 90th
   percentile). Floor area = GHSL built surface x storeys, storeys = GHSL
   building height / storey height, the storey height measured in the data
   (Overture num_floors against GHSL height). After the plan: the stock on
   cleared land is gone, the stock outside the zones stays, and every resident
   who moves gets today's city-wide floor area per resident in their new
   district. All floor area is cooled (the design case). Peak: the same H
   at the hottest temperature on record, over the 18 C base, divided by the
   full-load EER.
2. Supply. Rooftop PV on the roofs of the stock that stays outside the zones
   (housing districts and other stock): footprint x usable share x kWp per m2
   x solar_pvout x 365. Wind: cells outside every counted zone, with no green
   land cover, outside protected areas and at least the setback away from any
   housing cell; the resource is compared with the speed that counts as suitable.
3. Grid. Substations and power lines are tested against the counted zones of
   the 100 m grid (any zone share > 0 counts, as in the housing plan).
   Substations in a zone move to the nearest eligible safe cell to the load
   centre of the area they serve after the plan.
4. Balance. Annual PV against annual cooling electricity, PV capacity against
   the peak, and a battery that carries the peak for the standard 4 hours
   after sunset.

Usage: python3 -I scripts/systems/energy.py
Standard library only.
"""
from __future__ import annotations

import hashlib
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE.parent))
from grid_stats import COMPARED, num, read_grid  # noqa: E402
from build_plan import rectangles  # noqa: E402

SCRIPT = "scripts/systems/energy.py"
DATA_VERSION = "2026-12-02b"
RAW = ROOT / "data/raw"
CALL = {
    "layers": "e4ed8844b6adfe00",
    "boundary": "e39384d8b7900f24",
    "check_city": "9924905561477caa",
    "grid_people": "6b9539797ece4388",
    "grid_land": "28b471bd4bc88dc6",
    "grid_height": "e54371a0c1e50938",
    "grid_flood50": "b208de52e1b9ee72",
    "grid_extra": "9c59901d217b616d",
    "buildings": "1c93ea29099c3ea4",
    "substations": "ba6184d9d4c60671",
    "power_lines": "9da4aea3e52ec445",
    "power_plants": "030fadcaf1cfd1f3",
    "protected": "856950611c608c50",
}
FILE = {
    "grid_people": RAW / "6b9539797ece4388_export-grid-population-built-surface-flo.tif",
    "grid_land": RAW / "28b471bd4bc88dc6_export-grid-land-cover-elevation-slope-s.tif",
    "grid_height": RAW / "e54371a0c1e50938_export-grid-building-height-100m.tif",
    "grid_flood50": RAW / "b208de52e1b9ee72_export-grid-flood-coast-flood-river-elev.tif",
    "grid_extra": RAW / "9c59901d217b616d_export-grid-flood-river-rp100-flood-rive.tif",
    "buildings": RAW / "1c93ea29099c3ea4_export-features-buildings.geojson",
    "substations": RAW / "ba6184d9d4c60671_export-features-substations.geojson",
    "power_lines": RAW / "9da4aea3e52ec445_export-features-power-lines.geojson",
    "power_plants": RAW / "030fadcaf1cfd1f3_export-features-power-plants.geojson",
    "protected": RAW / "856950611c608c50_export-features-protected-areas.geojson",
    "layers": ROOT / "data/layers.json",
    "districts": ROOT / "plan/districts.geojson",
    "freed": ROOT / "plan/freed_land.geojson",
}
OUT_GEOJSON = ROOT / "systems/energy.geojson"
OUT_NUMBERS = ROOT / "data/numbers.d/energy.json"
OUT_MD = ROOT / "systems/energy.md"
OUT_REQ = ROOT / "requests/energy.md"

POPULATION = 860025  # check_city 9924905561477caa
T_BASE = 18.0        # base temperature of the cooling_degree_days layer (layers.json, TIFF metadata)
GREEN = ("tree cover", "shrubland", "grassland", "cropland", "wetland", "mangroves",
         "moss and lichen")
BLOCK = 10           # cells per block side for the other-stock aggregates (as build_plan)
SUB = 4              # samples per cell side when a polygon is laid on the grid
LINE_STEP_M = 10.0   # sampling step along power lines
DUP_M = 50.0         # substation points closer than this are one site
RETIRE_SHARE = 0.01  # design rule: a substation in a zone retires when the plan leaves
                     # under 1 % of the residents it serves today; otherwise it moves
M_PER_DEG_LAT = 110574.0   # same constants as build_plan.py
M_PER_DEG_LON_EQ = 111320.0

# External constants. Every value carries its source; data-derived values are
# computed below and are not listed here.
TABULA_XLSX = "https://www.episcope.eu/fileadmin/tabula/public/calc/tabula-calculator.xlsx"
CONST = {
    "h_floor_existing": {
        "value": round(1.2637771452811433 + 0.68, 3), "unit": "W/(m2 K) per m2 of floor area",
        "what": ("specific heat transfer coefficient (transmission + ventilation) of the existing stock: "
                 "Mediterranean apartment block 1960-1979"),
        "source": ("TABULA/EPISCOPE tabula-calculator.xlsx (20 Jul 2016), sheet Calc.Set.Building, row "
                   "ES.ME.AB.04.Gen.ReEx.001.001 (Spain, Mediterranean, apartment block 1960-1979, existing "
                   "state): h_Transmission 1.264 + h_Ventilation 0.68 W/(m2 K) per m2 of reference floor "
                   "area, " + TABULA_XLSX),
    },
    "h_floor_new": {
        "value": round(0.8890892331339777 + 0.425, 3), "unit": "W/(m2 K) per m2 of floor area",
        "what": ("specific heat transfer coefficient (transmission + ventilation) of new homes for the "
                 "residents who move: Mediterranean apartment block from 2007"),
        "source": ("TABULA/EPISCOPE tabula-calculator.xlsx (20 Jul 2016), sheet Calc.Set.Building, row "
                   "ES.ME.AB.06.Gen.ReEx.001.001 (Spain, Mediterranean, apartment block from 2007): "
                   "h_Transmission 0.889 + h_Ventilation 0.425 W/(m2 K), " + TABULA_XLSX),
    },
    "degree_day_method": {
        "value": 24, "unit": "h per day",
        "what": "hours per day in the degree-day formula Q = 24 h x H x degree days",
        "source": ("TABULA Calculation Method (Loga and Diefenbach, IWU, January 2013), Eq. (2), p. 7: "
                   "Q = 0.024 kh/d x (H_tr + H_ve) x accumulated temperature difference; the cooling base "
                   "temperature is the outdoor temperature above which a building needs cooling (BizEE, "
                   "https://www.degreedays.net/introduction), "
                   "https://www.episcope.eu/fileadmin/tabula/public/docs/report/TABULA_CommonCalculationMethod.pdf"),
    },
    "seer": {
        "value": 4.60, "unit": "-",
        "what": "seasonal energy efficiency ratio of the air conditioners (EU legal minimum)",
        "source": ("Commission Regulation (EU) No 206/2012, Annex I point 2(c), Table 6: minimum SEER "
                   "4.60 from 1 Jan 2014 for air conditioners under 6 kW with refrigerant GWP > 150, "
                   "https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX:32012R0206"),
    },
    "eer_full_load": {
        "value": 3.3, "unit": "-",
        "what": "energy efficiency ratio of a split air conditioner at full load and 35 C outdoor, used for the peak hour",
        "source": ("Viegand Maagoe and ARMINES for the European Commission, Review of Regulation 206/2012 "
                   "and 626/2011, Task 4 report (May 2018), section 4.1.1.5, p. 19: EER 3.3 for a 7.1 kW "
                   "split unit at T1 (35 C outdoor); 3.5 for a 3.5 kW unit. The lower value is used, "
                   "https://www.energimyndigheten.se/globalassets/energieffektivisering_/jag-ar-saljare-eller-"
                   "tillverkare/dokument/produkter-med-krav/luftkonditionering-och-luftluftvarmepumpar/"
                   "task-4---technologies.pdf"),
    },
    "t_design": {
        "value": 46.8, "unit": "C",
        "what": "design outdoor temperature for the peak hour: the highest temperature on record at Valencia airport",
        "source": ("AEMET, Avance climatologico agosto 2023: 46.8 C at Valencia airport on 10 August 2023, "
                   "https://www.aemet.es/es/noticias/2023/09/avance_agosto_2023"),
    },
    "roof_usable": {
        "value": 0.4, "unit": "m2 of suitable roof per m2 of ground-floor area",
        "what": "solar-architecturally suitable roof area per m2 of building footprint",
        "source": ("IEA-PVPS T7-4:2002, Potential for Building Integrated Photovoltaics, Table 2, p. 6: "
                   "utilisation factor 0.4 of the ground-floor area for roofs, "
                   "https://iea-pvps.org/wp-content/uploads/2020/01/rep7_04.pdf"),
    },
    "module_kwp_per_m2": {
        "value": 0.233, "unit": "kWp per m2 of module",
        "what": "power of a commercial crystalline-silicon module per m2 (23.3 % efficiency at 1 kW/m2)",
        "source": ("Fraunhofer ISE, Photovoltaics Report (updated 1 Dec 2026), slide 'Current Efficiencies "
                   "and Power of Commercial PV Modules', p. 33: weighted average efficiency 23.3 %, "
                   "https://www.ise.fraunhofer.de/content/dam/ise/de/documents/publications/studies/"
                   "Photovoltaics-Report.pdf"),
    },
    "module_to_roof": {
        "value": 0.70, "unit": "m2 of module per m2 of suitable roof",
        "what": "module area per m2 of suitable flat roof (rows need spacing)",
        "source": ("Gagnon et al. 2016, Rooftop Solar Photovoltaic Technical Potential in the United States, "
                   "NREL/TP-6A20-65298, Table 1, p. 13: ratio of module area to roof area 0.70 for flat "
                   "roofs, https://docs.nlr.gov/docs/fy16osti/65298.pdf"),
    },
    "pv_rooftop_factor": {
        "value": round((1 - 0.129) / (1 - 0.089), 3), "unit": "-",
        "what": "rooftop yield relative to the Global Solar Atlas PVOUT (12.9 % instead of 8.9 % losses)",
        "source": ("Global Solar Atlas 2.0 Technical Report (Solargis for World Bank/ESMAP, 2019), Tables 1.1 "
                   "and 3.5, p. 30: PVOUT is a free-standing system with 8.9 % losses; the small residential "
                   "rooftop variant has 12.9 %; factor = (1 - 0.129) / (1 - 0.089), "
                   "http://documents1.worldbank.org/curated/en/529431592893043403/txt/"
                   "Global-Solar-Atlas-2-0-Technical-Report.txt"),
    },
    "wind_setback": {
        "value": 500, "unit": "m",
        "what": "minimum distance from a wind turbine to housing (lower end of the range used in Spain)",
        "source": ("McKenna et al. 2022, Renewable Energy 182, 659-684, Table 3, p. 664: minimum setback "
                   "to settlements in Spain 500-1,000 m, "
                   "https://repository.tudelft.nl/file/File_1d7b71e7-d964-457e-9a93-f7cab595a0fe"),
    },
    "wind_setback_upper": {
        "value": 1000, "unit": "m",
        "what": "upper end of the setback range used in Spain",
        "source": "McKenna et al. 2022, Table 3, p. 664 (as wind_setback)",
    },
    "wind_viable_speed": {
        "value": 6.5, "unit": "m/s at 80 m",
        "what": "annual mean wind speed generally considered suitable for a wind plant",
        "source": ("US DOE WINDExchange, Maps and Data: 'At 80-meter heights, areas with annual average "
                   "wind speeds around 6.5 meters per second or greater are generally considered to have "
                   "a resource suitable for wind energy plant development', "
                   "https://www.energy.gov/cmei/systems/windexchange/maps-and-data"),
    },
    "storage_hours": {
        "value": 4, "unit": "h",
        "what": "battery duration that counts as peaking capacity",
        "source": ("Denholm et al. 2019, The Potential for Battery Energy Storage to Provide Peaking Capacity "
                   "in the United States, NREL/TP-6A20-74184, p. 1: storage for peaking capacity mostly has "
                   "4 hours, https://docs.nlr.gov/docs/fy19osti/74184.pdf"),
    },
    "battery_rte": {
        "value": 0.85, "unit": "-",
        "what": "round-trip efficiency of a utility Li-ion battery",
        "source": ("NREL/NLR Annual Technology Baseline 2025, Utility-Scale Battery Storage: round-trip "
                   "efficiency 85 %, https://atb.nlr.gov/electricity/2025/utility-scale_battery_storage"),
    },
}


# public ids in data/numbers.d/energy.json: valencia.energy.<object>.<measure>
NUMBER_IDS = {
    "cdd_design": "cooling_degree_days.floor_weighted",
    "cdd_max_cell": "cooling_degree_days.max_cell",
    "storey_height_m": "storey_height.measured",
    "floor_area_today_m2": "floor_area.today",
    "floor_area_per_resident_m2": "floor_area.per_resident_today",
    "residents_moved_in": "residents.moved_in_plan",
    "floor_area_kept_m2": "floor_area.kept",
    "floor_area_new_m2": "floor_area.new",
    "floor_area_after_m2": "floor_area.after_plan",
    "heat_transfer_city_mw_per_k": "heat_transfer.city",
    "heat_transfer_kept_mw_per_k": "heat_transfer.kept_stock",
    "heat_transfer_new_mw_per_k": "heat_transfer.new_floor_area",
    "pv_kwp_per_m2": "rooftop_pv.kwp_per_m2",
    "cooling_thermal_mwh_a": "cooling_thermal.annual",
    "cooling_electric_mwh_a": "cooling_electricity.annual",
    "cooling_electric_today_stock_mwh_a": "cooling_electricity.annual_today_stock",
    "cooling_change_vs_today_pct": "cooling_electricity.change_vs_today_stock",
    "cooling_peak_thermal_mw": "cooling_thermal.peak",
    "cooling_peak_electric_mw": "cooling_electricity.peak",
    "roof_area_outside_zones_m2": "roof_area.outside_zones",
    "roof_area_overture_total_m2": "roof_area.overture_total",
    "pv_capacity_mwp": "rooftop_pv.capacity",
    "pvout_weighted": "rooftop_pv.specific_yield",
    "pv_mwh_a": "rooftop_pv.annual_output",
    "pv_mwh_a_housing_districts": "rooftop_pv.annual_output_districts",
    "pv_sites_districts": "rooftop_pv.sites_districts",
    "pv_sites_other_stock": "rooftop_pv.sites_other_stock",
    "pv_mean_day_mwh": "rooftop_pv.mean_day_output",
    "wind_power_max_w_m2": "wind.power_density_max",
    "wind_speed_max_m_s": "wind.speed_max",
    "wind_energy_vs_viable": "wind.energy_share_of_viable_speed",
    "substation_points": "substations.points",
    "substation_sites": "substations.sites",
    "substation_sites_in_zone": "substations.sites_in_zone",
    "substation_points_in_zone": "substations.points_in_zone",
    "substation_new_sites": "substations.new_sites",
    "power_lines": "power_lines.count",
    "power_lines_in_zone": "power_lines.count_in_zone",
    "power_line_length_km": "power_lines.length_export",
    "power_line_length_in_city_km": "power_lines.length_in_city",
    "power_line_in_zone_km": "power_lines.length_in_zone",
    "power_plants_in_city": "power_plants.count_in_city",
    "pv_cover_energy_pct": "balance.pv_share_of_cooling_energy",
    "pv_cover_power_pct": "balance.pv_capacity_share_of_peak",
    "storage_power_mw": "storage.power",
    "storage_energy_mwh": "storage.energy",
    "storage_charge_mwh": "storage.charge_energy",
}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Grid:
    """The shared 100 m cell layout of the export_grid files."""

    def __init__(self, meta: dict):
        self.w, self.h = meta["width"], meta["height"]
        self.px, self.west, self.north = meta["pixel_deg"], meta["west"], meta["north"]
        self.n = self.w * self.h
        lat0 = math.radians(self.north - self.h * self.px / 2)
        self.kx = self.px * M_PER_DEG_LON_EQ * math.cos(lat0)  # metres per cell step, x
        self.ky = self.px * M_PER_DEG_LAT                      # metres per cell step, y

    def area_m2(self, i: int) -> float:
        lat = self.north - (i // self.w + 0.5) * self.px
        return (self.px * M_PER_DEG_LON_EQ * math.cos(math.radians(lat))) * (self.px * M_PER_DEG_LAT)

    def centre(self, i: int):
        y, x = divmod(i, self.w)
        return (self.west + (x + 0.5) * self.px, self.north - (y + 0.5) * self.px)

    def cell(self, lon: float, lat: float):
        x = int(math.floor((lon - self.west) / self.px))
        y = int(math.floor((self.north - lat) / self.px))
        if 0 <= x < self.w and 0 <= y < self.h:
            return y * self.w + x
        return None

    def xy_m(self, lon: float, lat: float):
        return ((lon - self.west) / self.px * self.kx, (self.north - lat) / self.px * self.ky)

    def cell_xy_m(self, i: int):
        y, x = divmod(i, self.w)
        return ((x + 0.5) * self.kx, (y + 0.5) * self.ky)

    def ring(self, x0, y0, x1, y1):
        lon0, lon1 = self.west + x0 * self.px, self.west + (x1 + 1) * self.px
        lat1, lat0 = self.north - y0 * self.px, self.north - (y1 + 1) * self.px
        r = [[lon0, lat0], [lon1, lat0], [lon1, lat1], [lon0, lat1], [lon0, lat0]]
        return [[[round(a, 7), round(b, 7)] for a, b in r]]

    def multipolygon(self, cells):
        return {"type": "MultiPolygon",
                "coordinates": [self.ring(*r) for r in rectangles(set(cells), self.w)]}


def polygon_rings(geom: dict):
    if geom["type"] == "Polygon":
        return list(geom["coordinates"])
    if geom["type"] == "MultiPolygon":
        return [r for poly in geom["coordinates"] for r in poly]
    return []


def rasterize(geom: dict, g: Grid, sub: int = SUB) -> dict:
    """Share of each 100 m cell inside a (Multi)Polygon, from sub x sub sample
    points per cell and the even-odd rule over all rings (holes included)."""
    edges = []
    for ring in polygon_rings(geom):
        pts = [((lon - g.west) / g.px, (g.north - lat) / g.px) for lon, lat in ring]
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            if y1 != y2:
                edges.append((x1, y1, x2, y2))
    if not edges:
        return {}
    ymin = max(0.0, min(min(e[1], e[3]) for e in edges))
    ymax = min(float(g.h), max(max(e[1], e[3]) for e in edges))
    counts = defaultdict(int)
    for r in range(int(math.floor(ymin * sub)), int(math.ceil(ymax * sub))):
        yy = (r + 0.5) / sub
        xs = sorted(x1 + (yy - y1) * (x2 - x1) / (y2 - y1)
                    for x1, y1, x2, y2 in edges if (y1 <= yy < y2) or (y2 <= yy < y1))
        row = int(yy)
        if not 0 <= row < g.h:
            continue
        for a, b in zip(xs[0::2], xs[1::2]):
            c0 = max(0, int(math.ceil(a * sub - 0.5)))
            c1 = min(g.w * sub - 1, int(math.floor(b * sub - 0.5)))
            for c in range(c0, c1 + 1):
                xx = (c + 0.5) / sub
                if a <= xx < b:
                    counts[row * g.w + int(xx)] += 1
    return {i: k / (sub * sub) for i, k in counts.items()}


def ring_area_m2(ring) -> float:
    lat0 = sum(p[1] for p in ring) / len(ring)
    kx, ky = M_PER_DEG_LON_EQ * math.cos(math.radians(lat0)), M_PER_DEG_LAT
    s = 0.0
    for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
        s += (x1 * kx) * (y2 * ky) - (x2 * kx) * (y1 * ky)
    return abs(s) / 2


def voltage_kv(v):
    if not v:
        return None
    vals = [float(x) for x in str(v).replace(",", ";").split(";") if x.strip()]
    return round(max(vals) / 1000, 1) if vals else None


def r(v, nd=0):
    if v is None:
        return None
    return int(round(v)) if nd == 0 else round(v, nd)


def main() -> int:
    missing = [k for k, c in CONST.items() if c["value"] is None]
    if missing:
        raise SystemExit(f"constants without a sourced value: {missing}")
    C = {k: c["value"] for k, c in CONST.items()}

    # ---------------- grids ----------------
    na, ba, ma = read_grid(str(FILE["grid_people"]))
    nb, bb, mb = read_grid(str(FILE["grid_land"]))
    nh, bh, mh = read_grid(str(FILE["grid_height"]))
    nx, bx, mx = read_grid(str(FILE["grid_extra"]))
    nf, bf, mf = read_grid(str(FILE["grid_flood50"]))
    for m in (mb, mh, mx):
        assert all(m[k] == ma[k] for k in ("width", "height", "pixel_deg", "west", "north"))
    g = Grid(ma)
    A = {n: i for i, n in enumerate(na)}
    B = {n: i for i, n in enumerate(nb)}
    X = {n: i for i, n in enumerate(nx)}
    F50 = {n: i for i, n in enumerate(nf)}
    pop, built = ba[A["population"]], ba[A["built_surface"]]
    height = bh[0]
    inside = [not math.isnan(v) for v in pop]
    counted = [z for z in COMPARED if z in A]
    zone = [max(num(ba[A[z]][i]) for z in counted) for i in range(g.n)]
    flood_depth = ba[A["flood_river"]]
    cdd = bb[B["cooling_degree_days"]]
    pvout = bb[B["solar_pvout"]]
    wpd = bb[B["wind_power_100m"]]
    wspd = bx[X["wind_speed_100m"]]
    green = [sum(num(bb[B["land_cover:" + c]][i]) for c in GREEN) for i in range(g.n)]
    builtup = bb[B["land_cover:built-up"]]
    cells_in = [i for i in range(g.n) if inside[i]]

    # 50 m flood grid: a 100 m cell is clean at 50 m when no 50 m cell whose
    # centre lies in it has a river or coast zone share
    g50 = Grid(mf)
    flood50 = defaultdict(float)
    for j in range(g50.n):
        lon, lat = g50.centre(j)
        i = g.cell(lon, lat)
        if i is None:
            continue
        v = max(num(bf[F50["flood_river:in_zone"]][j]), num(bf[F50["flood_coast"]][j]))
        flood50[i] = max(flood50[i], v)

    # layer facts for the record
    layers = {l["name"]: l for l in json.loads(FILE["layers"].read_text())["payload"]["layers"]}
    cdd_layer = layers["cooling_degree_days"]

    # ---------------- plan ----------------
    districts = json.loads(FILE["districts"].read_text())
    freed = json.loads(FILE["freed"].read_text())
    plan_name = (districts.get("plan") or {}).get("plan") or districts.get("name")
    plan_read = {
        "plan": plan_name,
        "districts_file": "plan/districts.geojson",
        "districts_sha256": sha256(FILE["districts"]),
        "freed_land_sha256": sha256(FILE["freed"]),
        "districts": len(districts["features"]),
        "residents": sum(f["properties"]["residents"] for f in districts["features"]),
    }
    dist_share = defaultdict(dict)   # cell -> {district id: share of cell}
    dist_cells = {}
    moved_in = {}
    for f in districts["features"]:
        p = f["properties"]
        fid = p.get("id") or f.get("id")
        cov = rasterize(f["geometry"], g)
        dist_cells[fid] = cov
        for i, s in cov.items():
            dist_share[i][fid] = dist_share[i].get(fid, 0.0) + s
        if p.get("residents_moved_in") is not None:
            moved_in[fid] = float(p["residents_moved_in"])
        elif p.get("residents_today") is not None:
            moved_in[fid] = max(0.0, p["residents"] - p["residents_today"])
        else:
            today = sum(num(pop[i]) * s for i, s in cov.items())
            moved_in[fid] = max(0.0, p["residents"] - today)
    freed_frac = defaultdict(float)
    for f in freed["features"]:
        for i, s in rasterize(f["geometry"], g).items():
            freed_frac[i] = min(1.0, freed_frac[i] + s)
    kept = [0.0 if not inside[i] else 1.0 - freed_frac.get(i, 0.0) for i in range(g.n)]
    # PV and new sites only on stock outside the zones: a whole zone-free cell,
    # or the part of a split cell the plan does not clear
    safe_roof = [kept[i] if inside[i] and (zone[i] == 0 or freed_frac.get(i, 0) > 0) else 0.0
                 for i in range(g.n)]
    res_moved_total = sum(moved_in.values())

    # ---------------- storey height from the data ----------------
    bld = json.loads(FILE["buildings"].read_text())
    fp_all = defaultdict(float)
    fp_known = defaultdict(float)
    fp_floors = defaultdict(float)
    overture_fp_total = 0.0
    for feat in bld["features"]:
        geom = feat["geometry"]
        polys = [geom["coordinates"]] if geom["type"] == "Polygon" else geom["coordinates"]
        a = sum(ring_area_m2(p[0]) - sum(ring_area_m2(h) for h in p[1:]) for p in polys)
        ring0 = polys[0][0]
        i = g.cell(sum(c[0] for c in ring0) / len(ring0), sum(c[1] for c in ring0) / len(ring0))
        if i is None or not inside[i]:
            continue
        overture_fp_total += a
        fp_all[i] += a
        nfl = feat["properties"].get("num_floors")
        if nfl:
            fp_known[i] += a
            fp_floors[i] += a * nfl
    cal_cells = [i for i in fp_all if fp_all[i] > 0 and fp_known[i] >= 0.8 * fp_all[i]
                 and num(height[i]) > 0 and num(built[i]) > 0]
    storey_m = (sum(num(built[i]) * num(height[i]) for i in cal_cells)
                / sum(num(built[i]) * fp_floors[i] / fp_known[i] for i in cal_cells))
    ratios = sorted(num(height[i]) / (fp_floors[i] / fp_known[i]) for i in cal_cells)
    storey_median = ratios[len(ratios) // 2]

    # ---------------- demand ----------------
    floor = [num(built[i]) * max(1.0, num(height[i]) / storey_m) if inside[i] else 0.0
             for i in range(g.n)]
    floor_today = sum(floor)
    floor_per_res = floor_today / POPULATION
    floor_kept = [floor[i] * kept[i] for i in range(g.n)]
    floor_new = defaultdict(float)
    for fid, cov in dist_cells.items():
        area = sum(g.area_m2(i) * s for i, s in cov.items())
        extra = moved_in[fid] * floor_per_res
        for i, s in cov.items():
            floor_new[i] += extra * g.area_m2(i) * s / area
    floor_after = [floor_kept[i] + floor_new.get(i, 0.0) for i in range(g.n)]
    res_after = defaultdict(float)   # plan residents spread over district cells by area
    for f in districts["features"]:
        fid = f["properties"].get("id") or f.get("id")
        cov = dist_cells[fid]
        area = sum(g.area_m2(i) * s for i, s in cov.items())
        for i, s in cov.items():
            res_after[i] += f["properties"]["residents"] * g.area_m2(i) * s / area
    F_after = sum(floor_after)
    F_kept = sum(floor_kept)
    F_new = sum(floor_new.values())
    h_cell = [C["h_floor_existing"] * floor_kept[i] + C["h_floor_new"] * floor_new.get(i, 0.0)
              for i in range(g.n)]                                   # W/K per cell
    H_kept = C["h_floor_existing"] * F_kept
    H_new = C["h_floor_new"] * F_new
    H_city = sum(h_cell)                                             # W/K
    cdd_w = sum(h_cell[i] * num(cdd[i]) for i in range(g.n)) / H_city
    e_th_mwh = 24 * cdd_w * H_city / 1e6                             # Wh -> MWh
    e_el_mwh = e_th_mwh / C["seer"]
    dT = C["t_design"] - T_BASE
    p_th_mw = H_city * dT / 1e6
    p_el_mw = p_th_mw / C["eer_full_load"]
    cell_e_el = [24 * num(cdd[i]) * h_cell[i] / C["seer"] / 1e6 for i in range(g.n)]   # MWh/a
    cell_p_el = [h_cell[i] * dT / C["eer_full_load"] / 1e6 for i in range(g.n)]        # MW
    # for comparison: today's stock in the same climate
    cdd_today_w = sum(floor[i] * num(cdd[i]) for i in range(g.n)) / floor_today
    e_el_today_mwh = 24 * cdd_today_w * C["h_floor_existing"] * floor_today / C["seer"] / 1e6

    # ---------------- rooftop PV ----------------
    roof = [num(built[i]) * safe_roof[i] for i in range(g.n)]
    usable = [roof[i] * C["roof_usable"] for i in range(g.n)]
    kwp_per_m2 = C["module_kwp_per_m2"] * C["module_to_roof"]
    kwp = [usable[i] * kwp_per_m2 for i in range(g.n)]
    pv_mwh = [kwp[i] * num(pvout[i]) * 365 * C["pv_rooftop_factor"] / 1000 for i in range(g.n)]
    roof_total = sum(roof)
    kwp_total = sum(kwp)
    pv_total_mwh = sum(pv_mwh)
    pvout_w = sum(kwp[i] * num(pvout[i]) for i in range(g.n)) / kwp_total

    # aggregate per district and per block of other stock
    feats = []
    agg = {}

    def bucket(key, kind):
        if key not in agg:
            agg[key] = {"kind": kind, "cells": defaultdict(float), "roof": 0.0, "kwp": 0.0,
                        "pv": 0.0, "floor": 0.0, "e": 0.0, "p": 0.0}
        return agg[key]

    for i in cells_in:
        shares = dist_share.get(i, {})
        rest = max(0.0, 1.0 - sum(shares.values()))
        parts = [(("D", fid), s) for fid, s in shares.items()]
        if rest > 1e-9:
            y, x = divmod(i, g.w)
            parts.append((("B", f"B-{x // BLOCK:02d}-{y // BLOCK:02d}"), rest))
        tot_share = sum(s for _, s in parts)
        for key, s in parts:
            w = s / tot_share if tot_share else 0.0
            new_part = floor_new.get(i, 0.0) * (s / sum(shares.values())) if key[0] == "D" else 0.0
            kept_part = floor_kept[i] * w
            fl = kept_part + new_part
            hh = C["h_floor_existing"] * kept_part + C["h_floor_new"] * new_part
            if roof[i] * w <= 0 and fl <= 0:
                continue
            b = bucket(key, "district" if key[0] == "D" else "block")
            b["cells"][i] += s
            b["roof"] += roof[i] * w
            b["kwp"] += kwp[i] * w
            b["pv"] += pv_mwh[i] * w
            b["floor"] += fl
            b["e"] += 24 * num(cdd[i]) * hh / C["seer"] / 1e6
            b["p"] += hh * dT / C["eer_full_load"] / 1e6

    dist_props = {(f["properties"].get("id") or f.get("id")): f for f in districts["features"]}
    pv_call_ids = [CALL["grid_people"], CALL["grid_land"], CALL["grid_height"], CALL["buildings"]]
    for key in sorted(agg, key=lambda k: (k[0], k[1])):
        b = agg[key]
        if b["roof"] <= 0 and b["floor"] <= 0:
            continue
        if key[0] == "D":
            src = dist_props[key[1]]
            geom, fid = src["geometry"], f"PV-{key[1]}"
            residents = src["properties"]["residents"]
        else:
            cells = [i for i, s in b["cells"].items() if s > 0]
            geom, fid = g.multipolygon(cells), f"PV-{key[1]}"
            residents = 0
        feats.append({
            "type": "Feature", "id": fid, "geometry": geom,
            "properties": {
                "id": fid, "kind": "rooftop_pv",
                "area_type": "housing_district" if key[0] == "D" else "other_stock_outside_zones",
                "district_id": key[1] if key[0] == "D" else None,
                "residents": residents,
                "roof_m2": r(b["roof"]),
                "usable_roof_m2": r(b["roof"] * C["roof_usable"]),
                "pv_kwp": r(b["kwp"]),
                "pv_mwh_a": r(b["pv"], 1),
                "floor_m2_after_plan": r(b["floor"]),
                "cooling_mwh_a": r(b["e"], 1),
                "cooling_peak_mw": r(b["p"], 3),
                "pv_share_of_cooling_pct": r(100 * b["pv"] / b["e"], 1) if b["e"] > 0 else None,
                "call_ids": pv_call_ids,
                "verified": False,
            },
        })
    n_pv_district = sum(1 for f in feats if f["properties"]["area_type"] == "housing_district")
    n_pv_block = sum(1 for f in feats if f["properties"]["area_type"] != "housing_district")
    pv_district_mwh = sum(f["properties"]["pv_mwh_a"] for f in feats
                          if f["properties"]["area_type"] == "housing_district")

    # ---------------- wind ----------------
    prot = json.loads(FILE["protected"].read_text())
    prot_frac = defaultdict(float)
    prot_names = defaultdict(set)
    for f in prot["features"]:
        for i, s in rasterize(f["geometry"], g).items():
            prot_frac[i] = min(1.0, prot_frac[i] + s)
            prot_names[i].add(f["properties"].get("name") or f["properties"].get("class"))
    housing = [i for i in cells_in if dist_share.get(i)]
    housing_set = set(housing)
    step0 = cells_in
    step1 = [i for i in step0 if zone[i] == 0 and freed_frac.get(i, 0) == 0]
    step2 = [i for i in step1 if green[i] == 0]
    step3 = [i for i in step2 if prot_frac.get(i, 0) == 0]
    sb = C["wind_setback"]
    wx, wy = int(math.ceil(sb / g.kx)) + 1, int(math.ceil(sb / g.ky)) + 1

    def near_housing(i, dist):
        y, x = divmod(i, g.w)
        for yy in range(max(0, y - wy), min(g.h, y + wy + 1)):
            for xx in range(max(0, x - wx), min(g.w, x + wx + 1)):
                j = yy * g.w + xx
                if j in housing_set and ((xx - x) * g.kx) ** 2 + ((yy - y) * g.ky) ** 2 < dist ** 2:
                    return True
        return False

    step4 = [i for i in step3 if not near_housing(i, sb)]

    def near_housing_dist(i, dist):
        y, x = divmod(i, g.w)
        rx, ry = int(math.ceil(dist / g.kx)) + 1, int(math.ceil(dist / g.ky)) + 1
        for yy in range(max(0, y - ry), min(g.h, y + ry + 1)):
            for xx in range(max(0, x - rx), min(g.w, x + rx + 1)):
                j = yy * g.w + xx
                if j in housing_set and ((xx - x) * g.kx) ** 2 + ((yy - y) * g.ky) ** 2 < dist ** 2:
                    return True
        return False
    best_all = max(cells_in, key=lambda i: num(wpd[i]))
    wind_steps = [
        ("in_municipality", len(step0)),
        ("outside_counted_zones", len(step1)),
        ("no_green_land_cover", len(step2)),
        ("outside_protected_areas", len(step3)),
        (f"at_least_{int(sb)}_m_from_housing", len(step4)),
    ]
    vmax = max(num(wspd[i]) for i in cells_in)
    wind_ratio = (vmax / C["wind_viable_speed"]) ** 3
    sb2 = C["wind_setback_upper"]
    step4b = [i for i in step3 if not near_housing_dist(i, sb2)]
    for i in sorted(step4, key=lambda i: -num(wpd[i])):
        lon, lat = g.centre(i)
        fid = f"WIND-{i // g.w:03d}-{i % g.w:03d}"
        feats.append({
            "type": "Feature", "id": fid,
            "geometry": {"type": "Point", "coordinates": [round(lon, 6), round(lat, 6)]},
            "properties": {
                "id": fid, "kind": "wind_cell", "recommended": False,
                "wind_power_w_m2": r(num(wpd[i]), 1),
                "wind_speed_m_s": r(num(wspd[i]), 2),
                "built_m2": r(num(built[i])),
                "reason": (f"passes every exclusion, but mean wind {num(wspd[i]):.2f} m/s at 100 m "
                           f"is below the {C['wind_viable_speed']} m/s at 80 m that counts as suitable"),
                "call_ids": [CALL["grid_land"], CALL["grid_extra"], CALL["grid_people"],
                             CALL["protected"]],
                "verified": False,
            },
        })

    # ---------------- grid: substations ----------------
    subs = json.loads(FILE["substations"].read_text())["features"]
    sites = []
    for k, f in enumerate(subs):
        lon, lat = f["geometry"]["coordinates"]
        xm, ym = g.xy_m(lon, lat)
        for s in sites:
            if math.hypot(s["xm"] - xm, s["ym"] - ym) < DUP_M:
                s["points"].append(k)
                break
        else:
            sites.append({"xm": xm, "ym": ym, "points": [k]})
    for n_site, s in enumerate(sites):
        pts = [subs[k] for k in s["points"]]
        named = [p for p in pts if p["properties"].get("name")] or pts
        main_pt = named[0]
        lon, lat = main_pt["geometry"]["coordinates"]
        i = g.cell(lon, lat)
        s.update({
            "id": f"SUB-{n_site + 1:02d}", "lon": lon, "lat": lat, "cell": i,
            "name": main_pt["properties"].get("name"),
            "voltage_kv": max([v for v in (voltage_kv(p["properties"].get("voltage")) for p in pts)
                               if v is not None], default=None),
            "zone_share": zone[i],
            "hazards": {z.split(":")[0]: round(num(ba[A[z]][i]), 3) for z in counted
                        if num(ba[A[z]][i]) > 0},
            "flood_depth_m": num(flood_depth[i]),
            "flood50": flood50.get(i, 0.0),
        })
        s["in_zone"] = s["zone_share"] > 0
    # service areas after the plan: each loaded cell to its nearest site
    load_cells = [i for i in cells_in if cell_p_el[i] > 0]
    serve = defaultdict(lambda: {"p": 0.0, "x": 0.0, "y": 0.0, "e": 0.0, "housing": 0,
                                 "res_today": 0.0, "res_after": 0.0})
    for i in cells_in:
        cx, cy = g.cell_xy_m(i)
        s = min(sites, key=lambda s: (s["xm"] - cx) ** 2 + (s["ym"] - cy) ** 2)
        serve[s["id"]]["res_today"] += num(pop[i])
        serve[s["id"]]["res_after"] += res_after.get(i, 0.0)
    for i in load_cells:
        cx, cy = g.cell_xy_m(i)
        s = min(sites, key=lambda s: (s["xm"] - cx) ** 2 + (s["ym"] - cy) ** 2)
        a = serve[s["id"]]
        a["p"] += cell_p_el[i]
        a["e"] += cell_e_el[i]
        a["x"] += cell_p_el[i] * cx
        a["y"] += cell_p_el[i] * cy
        a["housing"] += 1 if i in housing_set else 0
    eligible = [i for i in cells_in
                if zone[i] == 0 and freed_frac.get(i, 0) == 0 and flood50.get(i, 0) == 0
                and prot_frac.get(i, 0) == 0 and green[i] < 0.5 and num(builtup[i]) >= 0.5]
    taken = set()
    new_sites = []
    for s in sites:
        a = serve[s["id"]]
        s["serve_peak_mw"] = a["p"]
        s["serve_mwh_a"] = a["e"]
        s["serve_housing_cells"] = a["housing"]
        s["res_today"], s["res_after"] = a["res_today"], a["res_after"]
        if a["p"] > 0:
            s["load_x"], s["load_y"] = a["x"] / a["p"], a["y"] / a["p"]
        else:
            s["load_x"], s["load_y"] = s["xm"], s["ym"]
        if not s["in_zone"]:
            s["action"] = "keep"
            continue
        if a["res_after"] < RETIRE_SHARE * a["res_today"]:
            # the plan clears (almost) every home in the area this site serves
            s["action"] = "retire"
            continue
        s["action"] = "relocate"
        pool = [i for i in eligible if i not in taken]

        def d_load(i):
            cx, cy = g.cell_xy_m(i)
            return (cx - s["load_x"]) ** 2 + (cy - s["load_y"]) ** 2
        j = min(pool, key=d_load)
        taken.add(j)
        cx, cy = g.cell_xy_m(j)
        lon, lat = g.centre(j)
        new_sites.append({
            "id": s["id"].replace("SUB", "SUBNEW"), "replaces": s["id"], "cell": j,
            "lon": lon, "lat": lat,
            "dist_load_centre_m": math.hypot(cx - s["load_x"], cy - s["load_y"]),
            "dist_old_m": math.hypot(cx - s["xm"], cy - s["ym"]),
            "in_housing_cell": j in housing_set,
            "serve_peak_mw": s["serve_peak_mw"], "voltage_kv": s["voltage_kv"],
        })
    sub_call_ids = [CALL["substations"], CALL["grid_people"], CALL["grid_flood50"]]
    for s in sites:
        feats.append({
            "type": "Feature", "id": s["id"],
            "geometry": {"type": "Point", "coordinates": [round(s["lon"], 7), round(s["lat"], 7)]},
            "properties": {
                "id": s["id"], "kind": "substation_today", "name": s["name"],
                "voltage_kv": s["voltage_kv"], "source_points": len(s["points"]),
                "in_zone": s["in_zone"], "zone_share": r(s["zone_share"], 3),
                "hazards": s["hazards"],
                "flood_river_depth_m": r(s["flood_depth_m"], 2),
                "flood_zone_share_50m": r(s["flood50"], 3),
                "action": s["action"],
                "cooling_peak_mw_served_after_plan": r(s["serve_peak_mw"], 2),
                "residents_served_today": r(s["res_today"]),
                "residents_served_after_plan": r(s["res_after"]),
                "call_ids": sub_call_ids,
                "verified": False,
            },
        })
    for ns in new_sites:
        feats.append({
            "type": "Feature", "id": ns["id"],
            "geometry": {"type": "Point", "coordinates": [round(ns["lon"], 7), round(ns["lat"], 7)]},
            "properties": {
                "id": ns["id"], "kind": "substation_new", "replaces": ns["replaces"],
                "voltage_kv": ns["voltage_kv"],
                "distance_to_load_centre_m": r(ns["dist_load_centre_m"]),
                "distance_from_old_site_m": r(ns["dist_old_m"]),
                "in_housing_cell": ns["in_housing_cell"],
                "cooling_peak_mw_served_after_plan": r(ns["serve_peak_mw"], 2),
                "zone_share": 0, "flood_zone_share_50m": 0,
                "call_ids": sub_call_ids + [CALL["grid_land"], CALL["protected"]],
                "verified": False,
            },
        })

    # ---------------- grid: power lines ----------------
    lines = json.loads(FILE["power_lines"].read_text())["features"]
    line_stats = []
    for k, f in enumerate(lines):
        coords = f["geometry"]["coordinates"]
        length = 0.0
        length_in = 0.0
        in_zone_m = 0.0
        per = defaultdict(float)
        for (lon1, lat1), (lon2, lat2) in zip(coords, coords[1:]):
            x1, y1 = g.xy_m(lon1, lat1)
            x2, y2 = g.xy_m(lon2, lat2)
            seg = math.hypot(x2 - x1, y2 - y1)
            if seg == 0:
                continue
            nstep = max(1, int(math.ceil(seg / LINE_STEP_M)))
            for t in range(nstep):
                u = (t + 0.5) / nstep
                i = g.cell(lon1 + u * (lon2 - lon1), lat1 + u * (lat2 - lat1))
                part = seg / nstep
                length += part
                if i is None or not inside[i]:
                    continue
                length_in += part
                if zone[i] > 0:
                    in_zone_m += part
                    for z in counted:
                        if num(ba[A[z]][i]) > 0:
                            per[z.split(":")[0]] += part
        p = f["properties"]
        kv = p.get("voltage_kv_max")
        if in_zone_m == 0:
            action = "keep"
        elif "wildfire" in per and kv is not None and kv <= 66:
            action = "underground along safe streets (wildfire zone)"
        elif "wildfire" in per:
            action = "clear and keep a fire break under the line (wildfire zone)"
        else:
            action = "flood-proof the towers or reroute on safe ground when rebuilt (flood zone)"
        fid = f"LINE-{k + 1:03d}"
        line_stats.append({"id": fid, "kv": kv, "length": length, "length_in": length_in,
                           "in_zone": in_zone_m,
                           "per": dict(per)})
        feats.append({
            "type": "Feature", "id": fid, "geometry": f["geometry"],
            "properties": {
                "id": fid, "kind": "power_line_today", "operator": p.get("operator"),
                "voltage_kv_max": kv, "voltage_class": p.get("voltage_class"),
                "length_m": r(length), "length_in_municipality_m": r(length_in),
                "in_zone_m": r(in_zone_m),
                "in_zone_m_by_hazard": {h: r(v) for h, v in sorted(per.items())},
                "action": action,
                "call_ids": [CALL["power_lines"], CALL["grid_people"]],
                "verified": False,
            },
        })
    plants = json.loads(FILE["power_plants"].read_text())["features"]

    # ---------------- balance ----------------
    cover_energy = pv_total_mwh / e_el_mwh
    cover_power = (kwp_total / 1000) / p_el_mw
    storage_mw = p_el_mw
    storage_mwh = storage_mw * C["storage_hours"]
    charge_mwh = storage_mwh / C["battery_rte"]
    pv_day_mwh = pv_total_mwh / 365

    # ---------------- numbers ----------------
    G = [CALL["grid_people"]]
    L = [CALL["grid_land"]]
    Hh = [CALL["grid_height"]]
    nums = []

    def add(key, value, unit, what, call_ids, formula, note="", source=SCRIPT):
        if key in NUMBER_IDS:
            obj = NUMBER_IDS[key]
        elif key.startswith("const_"):
            obj = "constant." + key[len("const_"):]
        elif key.startswith("wind_cells_"):
            obj = "wind.cells_" + key[len("wind_cells_"):]
        elif key.startswith("power_line_in_"):
            obj = "power_lines.length_in_" + key[len("power_line_in_"):-len("_km")]
        else:
            raise KeyError(key)
        text = what[0].upper() + what[1:]
        nums.append({"id": "valencia.energy." + obj, "key": key, "value": value, "unit": unit,
                     "text": text if text.endswith(".") else text + ".", "source": source,
                     "data_version": DATA_VERSION, "call_ids": call_ids, "formula": formula,
                     "note": note})

    for k, c in CONST.items():
        add("const_" + k, c["value"], c["unit"], c["what"], [], "external constant",
            "used by " + SCRIPT, source=c["source"])
    add("cdd_design", r(cdd_w, 2), "K d per year",
        "cooling degree days (base 18 C, SSP5-8.5, 2041-2060), weighted by the heat transfer coefficient of each cell after the plan",
        L, "sum(H_i * CDD_i) / sum(H_i), H_i = h_floor_existing * floor_kept_i + h_floor_new * floor_new_i",
        f"layers.json ({CALL['layers']}): scenario {cdd_layer['scenario']}, years {cdd_layer['years']}, "
        f"worst case '{cdd_layer['worst_case']}', grain {cdd_layer['grain_m']} m; the export carries one band "
        "and does not say which model percentile it holds (see requests/energy.md)")
    add("cdd_max_cell", r(max(num(cdd[i]) for i in cells_in), 1), "K d per year",
        "highest cooling degree days of any cell in the municipality", L, "max over cells", "")
    add("storey_height_m", r(storey_m, 2), "m per storey",
        "storey height measured in the data: GHSL building height against Overture num_floors",
        Hh + [CALL["buildings"]] + G,
        "sum(built_i * height_i) / sum(built_i * mean_floors_i) over cells where >= 80% of the "
        "Overture footprint has num_floors",
        f"{len(cal_cells)} cells; median of the per-cell ratio {storey_median:.2f} m")
    add("floor_area_today_m2", r(floor_today), "m2",
        "floor area today: GHSL built surface x max(1, building height / storey height)",
        G + Hh + [CALL["buildings"]], "sum(built_i * max(1, height_i / storey_m))", "")
    add("floor_area_per_resident_m2", r(floor_per_res, 3), "m2 per resident",
        "today's floor area per resident (all uses)", G + Hh + [CALL["check_city"]],
        "floor_area_today / 860025", "")
    add("residents_moved_in", r(res_moved_total), "residents",
        "residents who move into the housing districts (plan)", [CALL["grid_people"]],
        "sum of residents_moved_in over plan/districts.geojson", f"plan read: {plan_name}")
    add("floor_area_kept_m2", r(F_kept), "m2", "floor area of the stock that stays (outside cleared land)",
        G + Hh, "sum(floor_i * (1 - cleared share_i))", "")
    add("floor_area_new_m2", r(F_new), "m2", "new floor area for the residents who move",
        G + Hh, "residents_moved_in * floor_area_per_resident", "new homes go up, not out")
    add("floor_area_after_m2", r(F_after), "m2", "cooled floor area after the plan (all of it cooled)",
        G + Hh, "floor_area_kept + floor_area_new", "design case: every m2 is cooled")
    add("heat_transfer_kept_mw_per_k", r(H_kept / 1e6, 3), "MW/K",
        "heat transfer coefficient of the stock that stays", G + Hh,
        "h_floor_existing * floor_area_kept", "")
    add("heat_transfer_new_mw_per_k", r(H_new / 1e6, 3), "MW/K",
        "heat transfer coefficient of the new floor area", G + Hh,
        "h_floor_new * floor_area_new", "")
    add("heat_transfer_city_mw_per_k", r(H_city / 1e6, 3), "MW/K",
        "heat transfer coefficient of the whole cooled floor area after the plan", G + Hh,
        "heat_transfer_kept + heat_transfer_new", "")
    add("cooling_thermal_mwh_a", r(e_th_mwh), "MWh per year", "cooling need (heat removed) per year",
        G + L + Hh, "24 h * cdd_design * heat_transfer_city", "degree-day method (TABULA Eq. 2)")
    add("cooling_electric_mwh_a", r(e_el_mwh), "MWh per year",
        "electricity for cooling per year, after the plan, 2041-2060 worst case",
        G + L + Hh, "cooling_thermal / SEER", "")
    add("cooling_electric_today_stock_mwh_a", r(e_el_today_mwh), "MWh per year",
        "same, for today's stock without the plan (comparison)", G + L + Hh,
        "24 h * CDD (weighted by today's floor area) * h_floor_existing * floor_area_today / SEER", "")
    add("cooling_change_vs_today_pct", r(100 * (e_el_mwh / e_el_today_mwh - 1), 1), "%",
        "change of the yearly cooling electricity from today's stock to the city after the plan",
        G + L + Hh, "(cooling_electric_mwh_a / cooling_electric_today_stock_mwh_a - 1) * 100",
        "new homes for the residents who move are built to the 2007 standard")
    add("cooling_peak_thermal_mw", r(p_th_mw, 1), "MW", "cooling load in the peak hour",
        G + Hh, "heat_transfer_city * (t_design - 18 C)",
        "same balance-point model as the CDD: load = H x (T_out - T_base)")
    add("cooling_peak_electric_mw", r(p_el_mw, 1), "MW", "electric cooling load in the peak hour",
        G + Hh, "cooling_peak_thermal / EER_full_load", "every m2 cooled at once (no diversity)")
    add("roof_area_outside_zones_m2", r(roof_total), "m2",
        "roof (building footprint) of the stock outside the zones", G,
        "sum(built_i) over kept cells outside the counted zones", "")
    add("roof_area_overture_total_m2", r(overture_fp_total), "m2",
        "cross-check: footprint of all Overture buildings in the municipality", [CALL["buildings"]],
        "sum of polygon areas", f"GHSL built surface of all cells: {r(sum(num(built[i]) for i in cells_in))} m2")
    add("pv_kwp_per_m2", r(kwp_per_m2, 4), "kWp per m2 of suitable roof",
        "installable PV power per m2 of suitable flat roof", [], "module_kwp_per_m2 * module_to_roof", "")
    add("pv_capacity_mwp", r(kwp_total / 1000, 2), "MWp", "rooftop PV capacity",
        G, "roof_area_outside_zones * roof_usable * pv_kwp_per_m2 / 1000", "")
    add("pvout_weighted", r(pvout_w, 4), "kWh per kWp per day", "solar yield, capacity-weighted",
        L, "sum(kwp_i * pvout_i) / sum(kwp_i)", "Global Solar Atlas PVOUT")
    add("pv_mwh_a", r(pv_total_mwh), "MWh per year", "rooftop PV output per year", G + L,
        "sum(kwp_i * pvout_i * 365 * pv_rooftop_factor) / 1000",
        "= pv_capacity * pvout_weighted * 365 * pv_rooftop_factor")
    add("pv_mwh_a_housing_districts", r(pv_district_mwh), "MWh per year",
        "rooftop PV output on the housing districts only", G + L, "as pv_mwh_a, district features only", "")
    add("pv_sites_districts", n_pv_district, "features", "rooftop_pv features on housing districts",
        G, "count", "")
    add("pv_sites_other_stock", n_pv_block, "features",
        "rooftop_pv features on other stock outside the zones (10 x 10-cell blocks)", G, "count", "")
    for name, cnt in wind_steps:
        add("wind_cells_" + name, cnt, "cells", f"wind exclusion step: {name.replace('_', ' ')}",
            G + L + [CALL["protected"]] if "protected" in name or "housing" in name else G + L,
            "cells left after this and every earlier step", "")
    add("wind_power_max_w_m2", r(num(wpd[best_all]), 1), "W/m2",
        "highest wind power density at 100 m in the municipality", L, "max over cells", "")
    add("wind_speed_max_m_s", r(vmax, 2), "m/s", "highest mean wind speed at 100 m in the municipality",
        [CALL["grid_extra"]], "max over cells", "")
    add("wind_energy_vs_viable", r(100 * wind_ratio, 1), "%",
        "kinetic energy flux at the best cell relative to a site with the wind speed that counts as suitable",
        [CALL["grid_extra"]], "(wind_speed_max / wind_viable_speed)^3 * 100",
        "power scales with v^3; the threshold is for 80 m, the data are for 100 m, where wind is "
        "stronger, so the comparison favours wind")
    add("wind_cells_at_least_upper_setback", len(step4b), "cells",
        f"wind cells left with the upper setback of {int(sb2)} m from housing",
        G + L + [CALL["protected"]], "as the last wind step, with wind_setback_upper", "")
    n_sub_zone = sum(1 for s in sites if s["in_zone"])
    add("substation_points", len(subs), "points", "substation points in the export", [CALL["substations"]],
        "count", "")
    add("substation_sites", len(sites), "sites", f"substation sites after merging points < {DUP_M:.0f} m apart",
        [CALL["substations"]], "count", "")
    add("substation_sites_in_zone", n_sub_zone, "sites", "substation sites in a counted zone (100 m cell share > 0)",
        [CALL["substations"], CALL["grid_people"]], "count of sites with zone share > 0", "")
    add("substation_points_in_zone", sum(1 for f in subs if zone[g.cell(*f["geometry"]["coordinates"])] > 0),
        "points", "substation points in a counted zone", [CALL["substations"], CALL["grid_people"]], "count", "")
    add("substation_new_sites", len(new_sites), "sites", "new substation sites outside every counted zone",
        [CALL["substations"], CALL["grid_people"], CALL["grid_land"], CALL["grid_flood50"], CALL["protected"]],
        "nearest eligible cell to the load centre of the area the old site serves", "")
    lz = [l for l in line_stats if l["in_zone"] > 0]
    add("power_lines", len(lines), "lines", "power lines in the export", [CALL["power_lines"]], "count", "")
    add("power_lines_in_zone", len(lz), "lines", "power lines with any length in a counted zone",
        [CALL["power_lines"], CALL["grid_people"]], "sampled every 10 m against the 100 m zone grid", "")
    add("power_line_length_km", r(sum(l["length"] for l in line_stats) / 1000, 2), "km",
        "length of all power lines in the export", [CALL["power_lines"]], "sum of segment lengths", "")
    add("power_line_length_in_city_km", r(sum(l["length_in"] for l in line_stats) / 1000, 2), "km",
        "length of the power lines inside the municipality", [CALL["power_lines"], CALL["grid_people"]],
        "sum of segment lengths on cells inside the boundary", "")
    add("power_line_in_zone_km", r(sum(l["in_zone"] for l in line_stats) / 1000, 2), "km",
        "power line length in a counted zone", [CALL["power_lines"], CALL["grid_people"]], "sum", "")
    for hz in ("flood_river", "flood_coast", "wildfire", "liquefaction", "landslide"):
        add(f"power_line_in_{hz}_km", r(sum(l["per"].get(hz, 0) for l in line_stats) / 1000, 2), "km",
            f"power line length in the {hz} zone", [CALL["power_lines"], CALL["grid_people"]], "sum",
            "a sample in several zones counts in each")
    add("power_plants_in_city", len(plants), "plants", "power plants in the municipality (WRI database)",
        [CALL["power_plants"]], "count",
        "the toolkit warns that 0 does not mean no plants: the WRI database misses small and new plants")
    add("pv_cover_energy_pct", r(100 * cover_energy, 1), "%",
        "rooftop PV output as share of the yearly cooling electricity", G + L + Hh,
        "pv_mwh_a / cooling_electric_mwh_a * 100", "")
    add("pv_cover_power_pct", r(100 * cover_power, 1), "%",
        "rooftop PV capacity as share of the peak electric cooling load", G + L + Hh,
        "pv_capacity_mwp / cooling_peak_electric_mw * 100", "capacity at standard test conditions; "
        "real output in the peak hour is lower")
    add("storage_power_mw", r(storage_mw, 1), "MW", "battery power: carries the full peak after sunset",
        G + Hh, "cooling_peak_electric_mw", "PV gives nothing after sunset")
    add("storage_energy_mwh", r(storage_mwh), "MWh", "battery energy", G + Hh,
        "storage_power_mw * storage_hours", "")
    add("storage_charge_mwh", r(charge_mwh), "MWh", "PV energy needed to fill the battery once",
        G + Hh, "storage_energy_mwh / battery_rte", "")
    add("pv_mean_day_mwh", r(pv_day_mwh), "MWh per day", "rooftop PV output on an average day",
        G + L, "pv_mwh_a / 365", "a summer day yields more than the average")

    def val(key):
        return next(n["value"] for n in nums if n["key"] == key)

    # ---------------- write ----------------
    header = {
        "generated_by": SCRIPT, "data_version": DATA_VERSION, "plan_read": plan_read,
        "boundary_ref": CALL["boundary"],
        "kinds": ["rooftop_pv", "wind_cell", "substation_today", "substation_new", "power_line_today"],
        "note": "verified is false until read_sites confirms each site (requests/energy.md)",
    }
    for f in feats:
        rest = {k: v for k, v in f["properties"].items() if k not in ("id", "verified")}
        # systems/README.md contract: receipt is the read_sites call id, null until checked
        f["properties"] = {"id": f["properties"]["id"], "system": "energy", **rest,
                           "receipt": None, "verified": False}
    OUT_GEOJSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_GEOJSON.write_text(json.dumps({"type": "FeatureCollection", "name": "valencia_energy",
                                       **header, "features": feats}, indent=1))
    OUT_NUMBERS.parent.mkdir(parents=True, exist_ok=True)
    OUT_NUMBERS.write_text(json.dumps([{k: v for k, v in n.items() if k != "key"} for n in nums],
                                      indent=1, ensure_ascii=False))

    sub_rows = "\n".join(
        f"| {s['id']} | {s['name'] or '(no name)'} | {s['voltage_kv'] or '?'} | "
        f"{', '.join(f'{k} {v:.2f}' for k, v in s['hazards'].items()) or '-'} | "
        f"{s['flood_depth_m']:.2f} | {s['res_today']:,.0f} | {s['res_after']:,.0f} | {s['action']} |"
        for s in sites)
    new_rows = "\n".join(
        f"| {ns['id']} | {ns['replaces']} | {ns['lat']:.5f}, {ns['lon']:.5f} | "
        f"{ns['dist_old_m']:.0f} | {ns['dist_load_centre_m']:.0f} | {ns['serve_peak_mw']:.1f} | "
        f"{'yes' if ns['in_housing_cell'] else 'no'} |"
        for ns in new_sites)
    const_rows = "\n".join(f"| `{k}` | {c['value']} {c['unit']} | {c['source']} |"
                           for k, c in CONST.items())
    wind_rows = "\n".join(f"| {name.replace('_', ' ')} | {cnt:,} |" for name, cnt in wind_steps)
    retired = [s for s in sites if s["action"] == "retire"]
    retired_txt = "; ".join(
        f"{s['id']} ({s['voltage_kv'] or '?'} kV) serves {s['res_today']:,.0f} residents today and "
        f"{s['res_after']:,.0f} after the plan, so it retires" for s in retired) or "none"
    md = f"""# Energy system for Valencia

The brief asks for "sun, wind and the grid, sized for the hottest projected cooling demand".

Built by `python3 -I {SCRIPT}`. Every number below is in `data/numbers.d/energy.json`
with its formula, call_ids and source; the sites are in `systems/energy.geojson`.
Plan read: `{plan_name}` (`plan/districts.geojson`, sha256 `{plan_read['districts_sha256'][:16]}…`,
{plan_read['districts']} districts, {plan_read['residents']:,} residents). Data version `{DATA_VERSION}`.

## Demand

Degree-day method: cooling energy = 24 h × CDD × H; electricity = cooling energy / SEER.

- **CDD**: layer `cooling_degree_days` from export `{CALL['grid_land']}`. Per `data/layers.json`
  (`{CALL['layers']}`): scenario {cdd_layer['scenario']}, years {cdd_layer['years']}, base 18 °C,
  worst case "{cdd_layer['worst_case']}", cells of {cdd_layer['grain_m'] / 1000:.1f} km.
  Weighted by each cell's heat transfer coefficient after the plan: **{val('cdd_design'):,} K·d per year**.
- **Floor area**: GHSL built surface × storeys, storeys = max(1, GHSL building height / {val('storey_height_m')} m).
  The storey height is measured in the data: GHSL height against Overture `num_floors` over
  {len(cal_cells):,} cells (median of the cells {storey_median:.2f} m).
- **After the plan**: the stock outside the cleared land stays ({val('floor_area_kept_m2'):,} m²);
  each of the {val('residents_moved_in'):,} residents who move gets today's
  {val('floor_area_per_resident_m2')} m² per resident in the new district ({val('floor_area_new_m2'):,} m²).
  Cooled floor area: **{val('floor_area_after_m2'):,} m²**. Design case: all of it is cooled.
- **H**: {C['h_floor_existing']} W/(m²·K) per m² for the stock that stays (TABULA, Spanish Mediterranean
  apartment block 1960-1979) and {C['h_floor_new']} W/(m²·K) per m² for the new floor area (apartment block
  from 2007). H = {val('heat_transfer_kept_mw_per_k')} + {val('heat_transfer_new_mw_per_k')}
  = {val('heat_transfer_city_mw_per_k')} MW/K.

**Cooling electricity: {val('cooling_electric_mwh_a'):,} MWh per year** (SEER {C['seer']}).
Today's stock in the same climate, all of it at the 1960-1979 coefficient, would need
{val('cooling_electric_today_stock_mwh_a'):,} MWh per year; the plan changes that by
{val('cooling_change_vs_today_pct')} % because the cleared stock is not rebuilt as it was and the new homes
for the residents who move follow the 2007 standard.

**Peak: {val('cooling_peak_electric_mw'):,} MW electric** = H × ({C['t_design']} °C − 18 °C) / EER {C['eer_full_load']}.
Assumption for the peak: the outdoor temperature equals the record of {C['t_design']} °C and every m²
is cooled at the same time. That is an upper bound; the projection for 2041-2060 may bring hotter days.

## Supply

**Rooftop PV** on the roofs of the stock that stays outside the zones (housing districts and other stock):
{val('roof_area_outside_zones_m2'):,} m² of roof × {C['roof_usable']} suitable × {val('pv_kwp_per_m2')} kWp/m²
({C['module_kwp_per_m2']} kWp per m² of module × {C['module_to_roof']} module per m² of flat roof)
= **{val('pv_capacity_mwp'):,} MWp**; × {val('pvout_weighted')} kWh/kWp per day × 365 × {C['pv_rooftop_factor']}
(rooftop losses) = **{val('pv_mwh_a'):,} MWh per year**, of which {val('pv_mwh_a_housing_districts'):,} MWh on the housing
districts. Cross-check of the roof area: all Overture buildings together cover
{val('roof_area_overture_total_m2'):,} m².

**Wind does not pay inside the municipality.** Exclusions step by step (100 m cells):

| Step | Cells left |
|---|---|
{wind_rows}

Even the best cell of the whole municipality has a mean wind speed of {val('wind_speed_max_m_s')} m/s at 100 m
({val('wind_power_max_w_m2')} W/m²). The US DOE counts about {C['wind_viable_speed']} m/s at 80 m as suitable
for a wind plant; the wind's energy at the best cell is {val('wind_energy_vs_viable')} % of that, and wind at 80 m
is weaker than at 100 m. With the upper Spanish setback of {C['wind_setback_upper']} m,
{val('wind_cells_at_least_upper_setback')} cells are left. Cells that pass every exclusion
are in the GeoJSON as `wind_cell` with `recommended: false`.

## Grid

{len(subs)} substation points, merged into {len(sites)} sites (points under {DUP_M:.0f} m apart are one
substation). **{n_sub_zone} sites lie in a counted zone** (100 m cell share > 0, the housing plan's rule):

| Site | Name | kV | Zone share | River depth RP500 (m) | Residents served today | after the plan | Action |
|---|---|---|---|---|---|---|---|
{sub_rows}

Retired: {retired_txt}. Rule: a site in a zone retires when the plan leaves under
{RETIRE_SHARE:.0%} of the residents it serves today (service area = nearest site); otherwise it moves.
New sites: outside every counted zone (also on the 50 m flood grid), outside protected areas, on land
that is already built (built-up share ≥ 0.5, green < 0.5), each the eligible cell nearest to the load
centre of the area the old site serves after the plan. A new site on a housing cell means an indoor
(gas-insulated) substation in a building plot.

| New | Replaces | Location (lat, lon) | From old site (m) | From load centre (m) | Peak cooling served (MW) | Housing cell |
|---|---|---|---|---|---|---|
{new_rows}

Until a site moves: lift the switchgear above the RP500 flood depth. Power lines: {len(lz)} of
{len(lines)} touch a zone, {val('power_line_in_zone_km')} of {val('power_line_length_in_city_km')} km inside the
municipality (river {val('power_line_in_flood_river_km')} km, coast {val('power_line_in_flood_coast_km')} km,
wildfire {val('power_line_in_wildfire_km')} km; a stretch in several zones counts in each). The action for
each line is in its `action` field. Power plants in the municipality per the WRI database: {len(plants)}
(the toolkit warns that 0 does not mean none).

## Balance

- Energy: PV {val('pv_mwh_a'):,} MWh per year against {val('cooling_electric_mwh_a'):,} MWh per year of cooling
  electricity = **{val('pv_cover_energy_pct')} %**.
- Power: {val('pv_capacity_mwp'):,} MWp against a {val('cooling_peak_electric_mw'):,} MW peak =
  {val('pv_cover_power_pct')} % (nameplate; PV gives less in the peak hour).
- Storage (rough): carry the full peak for {C['storage_hours']} h after sunset:
  {val('storage_power_mw'):,} MW / **{val('storage_energy_mwh'):,} MWh**. Filling it once takes
  {val('storage_charge_mwh'):,} MWh of PV (round-trip efficiency {C['battery_rte']}); an average day yields
  {val('pv_mean_day_mwh'):,} MWh of rooftop PV, {100 * val('pv_mean_day_mwh') / val('storage_charge_mwh'):.0f} % of
  one filling before any daytime cooling is served, so the rest has to come from the regional grid.

## Constants

| Constant | Value | Source |
|---|---|---|
{const_rows}

## Limits

- The degree-day method without solar gains and without diversity is a rough upper bound.
- The CDD layer has cells of {cdd_layer['grain_m'] / 1000:.1f} km; inside the city it has only
  {len(set(round(num(cdd[i]), 2) for i in cells_in))} distinct values.
- Only cooling electricity is modelled, not the city's other electricity use.
- No site is confirmed with `read_sites` yet (`verified: false`); see `requests/energy.md`.
"""
    OUT_MD.write_text(md)

    req_sub = "\n".join(f"| {ns['id']} | {ns['lat']:.6f} | {ns['lon']:.6f} |" for ns in new_sites)
    req_old = "\n".join(f"| {s['id']} | {s['lat']:.6f} | {s['lon']:.6f} | {s['name'] or ''} |" for s in sites)
    req_wind = "\n".join(f"| {f['id']} | {f['geometry']['coordinates'][1]} | {f['geometry']['coordinates'][0]} |"
                         for f in feats if f["properties"]["kind"] == "wind_cell") or "| (none) | | |"
    req = f"""# Toolkit-Anfragen: Strom

Erzeugt von `python3 -I {SCRIPT}`. Bitte über Johannes' Konto ausführen und die
call_ids in `data/calllog.jsonl` eintragen. Danach setzt das Skript `verified`.

## 1. read_sites: neue Umspannwerke

Werkzeug `read_sites`, Layer: flood_river, flood_coast, liquefaction, landslide, wildfire.
Wozu: Beleg, dass jeder neue Standort den Zonenanteil 0 hat (Punkte, Zellmitte).

| id | lat | lon |
|---|---|---|
{req_sub}

## 2. read_sites: heutige Umspannwerke

Gleiche Layer, dazu flood_river_rp100. Wozu: die Zonenlage der heutigen Werke
mit dem Toolkit statt mit dem 100-m-Raster belegen.

| id | lat | lon | Name |
|---|---|---|---|
{req_old}

## 3. read_sites: Windzellen

Gleiche Layer plus wind_power_100m, wind_speed_100m, land_cover. Wozu: die
übrig gebliebenen Zellen belegen (sie werden nicht empfohlen).

| id | lat | lon |
|---|---|---|
{req_wind}

## 4. Welche Perzentile trägt der CDD-Export?

Werkzeug `list_layers` oder `get_dataset` für `cooling_degree_days`. `data/layers.json`
nennt als Worst Case das 90. Perzentil der Modelle; der Export `{CALL['grid_land']}`
hat aber nur ein Band ohne Angabe. Bei `hot_days` ist Band 3 das P90. Wozu: belegen,
dass der Bedarf auf dem Worst Case beruht. Ist das Band der Median, bitte
`export_grid` mit dem P90-Band.

## 5. Kraftwerke

`export_features` `power_plants` meldet 0 in der Gemeinde mit dem Hinweis, dass 0
nicht „keine“ heißt. Optional: eine zweite Quelle für Kraftwerke und
Solaranlagen im Umkreis von 20 km, falls das Toolkit eine hat.
"""
    OUT_REQ.parent.mkdir(parents=True, exist_ok=True)
    OUT_REQ.write_text(req)

    summary = {
        "plan_read": plan_read,
        "cooling_electric_mwh_a": val("cooling_electric_mwh_a"),
        "cooling_peak_electric_mw": val("cooling_peak_electric_mw"),
        "pv_capacity_mwp": val("pv_capacity_mwp"),
        "pv_mwh_a": val("pv_mwh_a"),
        "pv_cover_energy_pct": val("pv_cover_energy_pct"),
        "wind_steps": wind_steps,
        "substation_sites_in_zone": n_sub_zone,
        "substation_new_sites": len(new_sites),
        "power_lines_in_zone": len(lz),
        "storage_energy_mwh": val("storage_energy_mwh"),
        "numbers": len(nums),
        "features": len(feats),
    }
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
