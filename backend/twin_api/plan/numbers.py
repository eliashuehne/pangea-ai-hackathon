"""Write data/numbers.d/plan.json, the plan's fragment of the number register.

Every entry follows ID schema version 1 (backend/twin_api/register.py on the branch
register-readme): id <city>.<area>.<subject>.<measure>, unit, one English
sentence as text, and a source that build can check against the call log or
against a script output. value is the expected value; build fills
data_version, verified and call_id itself.

Inputs: plan/plan_meta.json (build_plan.py) and plan/verification.json
(verify_plan.py --write). Run after both:
    uv run python -m twin_api.plan.numbers (from backend/)
"""
from __future__ import annotations

import json
from pathlib import Path

from ..paths import REPO_ROOT as ROOT
META = json.loads((ROOT / "plan/plan_meta.json").read_text())
VER = json.loads((ROOT / "plan/verification.json").read_text())
OUT = ROOT / "data/numbers.d/plan.json"

READS = VER["read_sites_calls"]
_LOG = {e.get("call_id"): e for e in map(json.loads, (ROOT / "data/calllog.jsonl").open(encoding="utf-8"))}
_SAVE = _LOG[VER["save_shapes_calls"][-1]]["response"]
SAVE_AREA_KM2 = (json.loads(_SAVE) if isinstance(_SAVE, str) else _SAVE)["payload"]["area_km2"]
SAVES = VER["save_shapes_calls"]
GRIDS = ["data/raw/6b9539797ece4388_export-grid-population-built-surface-flo.tif",
         "data/raw/28b471bd4bc88dc6_export-grid-land-cover-elevation-slope-s.tif",
         "data/raw/f890881da240e2da_export-grid-population-built-surface.tif"]
LABEL = {
    "flood_river": "river flood zone of the 1-in-500-year flood",
    "flood_coast": "coastal flood zone of the 1-in-1000-year storm tide on the sea level of 2100",
    "wildfire": "wildfire zone (wildland-urban interface or burnt 2017 to 2024)",
    "liquefaction": "liquefaction zone",
    "landslide": "landslide zone",
}


def reads(path, rnd=0):
    return {"kind": "toolkit", "tool": "read_sites", "call_ids": READS, "path": path, "round": rnd}


def build(path, step, rnd=0, scale=None):
    src = {"kind": "script", "script": "backend/twin_api/plan/build.py",
           "command": "uv run python -m twin_api.plan.build (from backend/)", "inputs": GRIDS,
           "call_ids": ["6b9539797ece4388", "28b471bd4bc88dc6", "f890881da240e2da",
                        "9924905561477caa"],
           "step": step, "output": "plan/plan_meta.json", "path": path, "round": rnd}
    if scale is not None:
        src["scale"] = scale
    return src


def verify(path, step, rnd=0):
    return {"kind": "script", "script": "backend/twin_api/plan/verify.py",
            "command": "uv run python -m twin_api.plan.verify (from backend/) --ref " + VER["shapes_ref"]
                       + " --saves " + ",".join(SAVES) + " --write",
            "inputs": ["plan/districts.geojson", "data/calllog.jsonl"],
            "call_ids": READS + SAVES, "step": step,
            "output": "plan/verification.json", "path": path, "round": rnd}


def get(obj, path):
    for key in path.split("."):
        obj = obj[key]
    return obj


numbers = []


def add(eid, unit, text, source, value, used_in=None):
    entry = {"id": eid, "value": value, "unit": unit, "text": text, "source": source}
    if used_in:
        entry["used_in"] = used_in
    numbers.append(entry)


MOVE_STEP = ("Everyone in a cell that touches a counted zone or lies partly outside the city "
             "boundary moves to the nearest safe built cell with room under the density cap; "
             "sources are served farthest first.")
GAP_STEP = ("Declared residents (or built_m2) times zone share per district, summed; where "
            "read_sites reports liquefaction as not modelled, the district counts as outside "
            "the zone because quake_pga is modelled there with zone share 0 "
            "(plan/plan_meta.json, liquefaction_gap_rule).")

# Hazard exposure with the plan: declared residents times zone share.
for h, label in LABEL.items():
    hz = VER["hazards"][h]
    if h == "liquefaction":
        # zone_share is null where the layer has no data, so the toolkit sum
        # cannot run; the verifier applies the quake_pga rule instead.
        add(f"valencia.plan.{h}.residents_in_zone", "residents",
            f"Declared residents that the plan places in the {label}: read_sites models "
            f"liquefaction under {hz['districts_modelled']} of 128 districts with zone share 0, "
            f"and the other {hz['districts_not_modelled']} count as outside because quake_pga, "
            "which the zone needs at 0.1 g or more, is modelled there with zone share 0.",
            verify(f"hazards.{h}.residents_in_zone", GAP_STEP), hz["residents_in_zone"],
            ["readme", "twin"])
        add(f"valencia.plan.{h}.built_m2_in_zone", "m2",
            f"Declared built area that the plan keeps for homes in the {label}, with the same "
            "rule for districts where read_sites has no liquefaction data.",
            verify(f"hazards.{h}.built_m2_in_zone", GAP_STEP), hz["built_m2_in_zone"],
            ["readme", "twin"])
        continue
    add(f"valencia.plan.{h}.residents_in_zone", "residents",
        f"Declared residents of the plan's housing polygons times their share in the {label}, "
        "summed over all 128 polygons as read_sites reports them.",
        reads(f"payload.sites|sumprod:residents*exposure.{h}.zone_share"),
        hz["residents_in_zone"], ["readme", "twin"])
    add(f"valencia.plan.{h}.built_m2_in_zone", "m2",
        f"Declared built area of the plan's housing polygons times their share in the {label}, "
        "summed over all 128 polygons.",
        reads(f"payload.sites|sumprod:built_m2*exposure.{h}.zone_share"),
        hz["built_m2_in_zone"], ["readme", "twin"])

add("valencia.plan.any_zone.residents", "residents",
    "Declared residents in at least one counted zone with the plan: per district, declared "
    "residents times the largest zone share of the five counted hazards, summed.",
    verify("any_zone.residents_in_zone_lower", GAP_STEP), VER["any_zone"]["residents_in_zone_lower"],
    ["readme", "twin"])
add("valencia.plan.any_zone.residents_upper", "residents",
    "Upper bound for the declared residents in at least one counted zone with the plan: per "
    "district, declared residents times the sum of the zone shares (at most 1), summed.",
    verify("any_zone.residents_in_zone_upper", GAP_STEP), VER["any_zone"]["residents_in_zone_upper"])
add("valencia.plan.population.residents", "residents",
    "Declared residents of all housing polygons of the plan, as read_sites echoes them.",
    reads("payload.sites|sum:residents"), VER["declared_residents"], ["readme", "twin"])
add("valencia.plan.districts.read_count", "count",
    "Housing polygons of the plan read back with read_sites.",
    reads("payload.sites|len"), VER["districts_read"])
add("valencia.plan.districts.count", "count",
    "Housing districts of the plan: blocks of 10 by 10 grid cells (about 1 km) that hold homes.",
    build("districts", MOVE_STEP), META["districts"], ["readme", "twin"])
add("valencia.plan.districts_outside_boundary.count", "count",
    "Housing districts that read_sites flags as reaching outside the Valencia boundary.",
    verify("districts_outside_boundary", "Count of read_sites sites with outside_boundary true."),
    VER["districts_outside_boundary"])
add("valencia.plan.housing.built_m2", "m2",
    "Built footprint (GHSL 2025) of the grid cells in the housing districts, declared as built_m2; "
    "new homes go up on these footprints.",
    reads("payload.sites|sum:built_m2"), VER["declared_built_m2"])
add("valencia.plan.housing.area_km2", "km2",
    "Area of the housing polygons in the saved plan, as save_shapes measures it.",
    {"kind": "toolkit", "tool": "save_shapes", "call_id": SAVES[-1], "path": "payload.area_km2",
     "round": 2}, round(SAVE_AREA_KM2, 2))
add("valencia.plan.moves.residents", "residents",
    "Residents who move in the plan.", build("residents_moved", MOVE_STEP),
    META["residents_moved"], ["readme", "twin"])
add("valencia.plan.moves_from_zone_cells.residents", "residents",
    "Residents who move because their cell touches at least one counted zone.",
    build("residents_moved_from_zone_cells", MOVE_STEP), META["residents_moved_from_zone_cells"])
add("valencia.plan.moves_from_boundary_cells.residents", "residents",
    "Residents who move from safe cells that lie partly outside the city boundary.",
    build("residents_moved_from_safe_edge_cells", MOVE_STEP),
    META["residents_moved_from_safe_edge_cells"])
add("valencia.plan.moves.mean_distance_m", "m",
    "Mean move distance between 100 m cell centres, weighted by residents.",
    build("move_distance_mean_m", MOVE_STEP), META["move_distance_mean_m"], ["readme", "twin"])
add("valencia.plan.moves.max_distance_m", "m",
    "Longest move, from El Perellonet in the south to the nearest safe built-up cell with room, "
    "which is also its nearest eligible cell.",
    build("move_distance_max_m", MOVE_STEP), META["move_distance_max_m"], ["readme", "twin"])
bands = META["long_moves"]["residents_by_distance_to_nearest_receiving_cell_m"]
add("valencia.plan.moves_nearest_10_15km.residents", "residents",
    "Residents of zone cells whose nearest safe built-up cell inside the boundary is 10 to 15 km away.",
    build('long_moves.residents_by_distance_to_nearest_receiving_cell_m["10000-15000"]', MOVE_STEP),
    bands["10000-15000"])
add("valencia.plan.moves_nearest_over_15km.residents", "residents",
    "Residents of zone cells whose nearest safe built-up cell inside the boundary is more than 15 km away.",
    build('long_moves.residents_by_distance_to_nearest_receiving_cell_m["15000+"]', MOVE_STEP),
    bands["15000+"])
LIMITS = json.loads((ROOT / "plan/limits.json").read_text())
CHECK = {"kind": "script", "script": "backend/twin_api/plan/check.py",
         "command": "uv run python -m twin_api.plan.check --write-limits (from backend/)",
         "inputs": ["plan/moves.json", "plan/plan_meta.json"],
         "call_ids": ["6b9539797ece4388", "28b471bd4bc88dc6", "f890881da240e2da"],
         "output": "plan/limits.json", "round": 0}
add("valencia.plan.moves_10km_or_more.residents", "residents",
    "Residents in the flows of plan/moves.json whose source and target blocks lie 10 km or more apart.",
    dict(CHECK, path="long_moves.residents_moving_10km_or_more",
         step="Sum of the residents of the block-to-block flows with a centre distance of 10 km or more."),
    LIMITS["long_moves"]["residents_moving_10km_or_more"], ["readme", "twin"])
add("valencia.plan.moves_nearest_10km_or_more.residents", "residents",
    "Residents of source cells whose nearest receiving cell lies 10 km or more away.",
    dict(CHECK, path="long_moves.residents_with_nearest_receiving_cell_10km_or_more",
         step="Sum of the residents of the source cells whose nearest eligible cell is 10 km or more away."),
    LIMITS["long_moves"]["residents_with_nearest_receiving_cell_10km_or_more"], ["readme", "twin"])
add("valencia.plan.el_perellonet.nearest_green_building_m", "m",
    "Distance from El Perellonet to the nearest safe cell with any building, a farm building on "
    "green land (built-up share 0) that the plan does not build on.",
    build("long_moves.safe_built_cells_nearer_than_nearest_receiving_cell[0].distance_m", MOVE_STEP),
    META["long_moves"]["safe_built_cells_nearer_than_nearest_receiving_cell"][0]["distance_m"])
add("valencia.plan.density.cap_per_ha", "residents/ha",
    "Density cap for move-ins: the 90th percentile of residents per hectare over Valencia's "
    "populated interior cells today.",
    build("density_cap_per_ha", MOVE_STEP, rnd=1), META["density_cap_per_ha"], ["readme", "twin"])
add("valencia.plan.density.max_receiving_cell_per_ha", "residents/ha",
    "Highest density of any cell that receives residents in the plan.",
    build("density_check.max_receiving_cell_density_after_moves_per_ha", MOVE_STEP, rnd=1),
    META["density_check"]["max_receiving_cell_density_after_moves_per_ha"])
add("valencia.plan.density.max_cell_today_per_ha", "residents/ha",
    "Density of the densest safe cell today; it keeps its residents and takes nobody new.",
    build("density_check.max_cell_density_today_per_ha", MOVE_STEP, rnd=1),
    META["density_check"]["max_cell_density_today_per_ha"])
add("valencia.plan.density.max_district_per_ha", "residents/ha",
    "Density of the densest district of the plan, on the area of its grid cells; it is above the "
    "cap because it contains cells that are that dense today.",
    build("max_district_density_per_ha", MOVE_STEP, rnd=1), META["max_district_density_per_ha"],
    ["twin"])
add("valencia.plan.cells_above_cap_today.count", "count",
    "Safe cells already denser than the cap today; their residents stay and they take nobody new.",
    build("density_check.cells_above_cap_today_kept_without_move_ins", MOVE_STEP),
    META["density_check"]["cells_above_cap_today_kept_without_move_ins"])
add("valencia.plan.districts_above_cap.count", "count",
    "Districts denser than the cap; each contains cells that are that dense today.",
    build("density_check.districts_above_cap", MOVE_STEP), META["density_check"]["districts_above_cap"])
add("valencia.plan.receiving_cells.count", "count",
    "Safe built-up cells that receive residents.", build("receiving_cells_used", MOVE_STEP),
    META["receiving_cells_used"])
add("valencia.plan.eligible_cells.count", "count",
    "Safe interior cells that are built (GHSL above 0), built-up (WorldCover share at least 0.5) "
    "and not green.", build("receiving_cells_eligible", MOVE_STEP), META["receiving_cells_eligible"])
add("valencia.plan.freed_land.area_km2", "km2",
    "Land freed from homes and buildings: every 100 m cell that touches a counted zone and had "
    "residents or buildings.",
    build("freed_area_m2", MOVE_STEP, rnd=2, scale=0.000001),
    round(META["freed_area_m2"] / 1e6, 2), ["readme", "twin"])
add("valencia.plan.freed_land.built_km2_before", "km2",
    "Built footprint (GHSL 2025) on the freed land today, in square kilometres.",
    build("freed_built_m2_before", MOVE_STEP, rnd=2, scale=0.000001),
    round(META["freed_built_m2_before"] / 1e6, 2), ["twin"])
add("valencia.plan.freed_land.built_m2", "m2",
    "Built footprint (GHSL 2025) on the freed land today.",
    build("freed_built_m2_before", MOVE_STEP), META["freed_built_m2_before"])
add("valencia.plan.freed_land_cells.count", "count",
    "100 m cells of freed land.", build("freed_cells", MOVE_STEP), META["freed_cells"])
add("valencia.plan.boundary_setback_cells.count", "count",
    "Housing cells with a side set back 10 m because it faces a cell not surely inside the boundary.",
    build("cells_set_back_from_boundary", MOVE_STEP), META["cells_set_back_from_boundary"])
add("valencia.plan.liquefaction_gap.count", "count",
    "Housing districts where read_sites has no liquefaction data under all or part of the polygon.",
    verify("data_gap_districts", "Districts with a data gap listed by verify_plan.py."),
    VER["data_gap_districts"])
add("valencia.plan.liquefaction_gap.no_zone_share_count", "count",
    "Housing districts for which read_sites gives no liquefaction zone share, because the layer has "
    "no data under the whole polygon.",
    verify("hazards.liquefaction.districts_not_modelled",
           "Count of districts where read_sites reports liquefaction as not modelled."),
    VER["hazards"]["liquefaction"]["districts_not_modelled"], ["readme"])
add("valencia.plan.liquefaction_gap.residents", "residents",
    "Declared residents in the districts where read_sites has no liquefaction data under all or "
    "part of the polygon.",
    verify("data_gap_residents", "Sum of declared residents of those districts."),
    VER["data_gap_residents"])
add("valencia.plan.liquefaction_gap.max_quake_pga_g", "g",
    "Highest 475-year peak ground acceleration inside Valencia, below the 0.1 g that the "
    "liquefaction zone needs.",
    build("liquefaction_gap_rule.max_quake_pga_g_in_city",
          "Maximum of the quake_pga band over the grid cells inside the boundary.", rnd=4),
    META["liquefaction_gap_rule"]["max_quake_pga_g_in_city"])

OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text(json.dumps({"area": "plan", "numbers": numbers}, indent=1, ensure_ascii=False) + "\n")
print(f"{len(numbers)} entries -> {OUT.relative_to(ROOT)}")
