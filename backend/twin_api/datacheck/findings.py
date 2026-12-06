"""Our check of the toolkit data for Valencia: where the river zone lies, and where
plan v0e put people that the toolkit zones do not warn about.

Inputs, all in the call log or the repo:
- export_grid 6b9539797ece4388: 100 m grid with population and the counted zone bands
  (flood_river:in_zone is the share of the cell in the 1-in-500-year river zone).
- export_grid 9c59901d217b616d: river flood depth of the 1-in-100 and 1-in-10 events
  on the same grid.
- export_features 9800863458d2fb85: waterways; the OSM way "Riu Túria" is today's
  channel (backend/twin_api/datacheck/geo.py).
- plan/cells.csv (plan v0f) and plan v0e, rebuilt by backend/twin_api/plan/build.py
  with the v0f exclusions switched off.

Regions of the river zone (cell centres; distance to today's channel from the OSM way):
- south: south of 39.43 N (Albufera, pedanías)
- channel: up to 700 m from today's channel
- beach: east of 0.333 W and north of 39.458 N (Cabanyal, Malva-rosa)
- port: east of 0.333 W, south of 39.458 N (port and the old river mouth)
- north: north of 39.49 N
- old_bed: everything else, the old bed of the Turia and its mouth

Residents in the zone are population x zone share per cell, check_city's measure.

Usage: python -m twin_api.datacheck.findings (from backend/) [--write]
--write writes data/datacheck/valencia.json and data/numbers.d/datacheck.json.
"""
from __future__ import annotations

import csv
import json
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

from ..grid import num, read_grid
from ..paths import REPO_ROOT as ROOT
from .geo import (WATERWAYS_CALL, distance_to_line_m, in_port, south_of_channel,
                  turia_line)

GRID_A = ROOT / "data/raw/6b9539797ece4388_export-grid-population-built-surface-flo.tif"
GRID_RP = ROOT / "data/raw/9c59901d217b616d_export-grid-flood-river-rp100-flood-rive.tif"
OUT = ROOT / "data/datacheck/valencia.json"
FRAGMENT = ROOT / "data/numbers.d/datacheck.json"
CALLS = ["6b9539797ece4388", "9c59901d217b616d", WATERWAYS_CALL]
CHANNEL_BAND_M = 700
REGIONS = ("old_bed", "port", "beach", "channel", "south", "north")


def zone_region(lon: float, lat: float, line) -> str:
    if lat < 39.43:
        return "south"
    if distance_to_line_m(lon, lat, line) < CHANNEL_BAND_M:
        return "channel"
    if lon > -0.333 and lat >= 39.458:
        return "beach"
    if lon > -0.333:
        return "port"
    if lat > 39.49:
        return "north"
    return "old_bed"


def receive_area(lon: float, lat: float, line) -> str | None:
    """Where a move-in lands, for the receiving rules of v0f."""
    if south_of_channel(lon, lat, line):
        if lon > -0.345:
            return "south_pinedo"
        if lon < -0.410:
            return "south_faitanar"
        return "south_la_torre_sociopolis"
    if in_port(lon, lat):
        return "port"
    return None


def cells(path: Path):
    with open(path, encoding="utf-8") as fh:
        yield from csv.DictReader(fh)


def rebuild_v0e(with_meta: bool = False):
    from ..plan import build
    with tempfile.TemporaryDirectory() as tmp:
        plan_dir, build.PLAN, build.EXCLUDE_V0F = build.PLAN, Path(tmp), False
        try:
            import contextlib
            import io
            with contextlib.redirect_stdout(io.StringIO()):
                build.main(["build"])
        finally:
            build.PLAN, build.EXCLUDE_V0F = plan_dir, True
        rows = list(cells(Path(tmp) / "cells.csv"))
        meta = json.loads((Path(tmp) / "plan_meta.json").read_text())
        return (rows, meta) if with_meta else rows


def move_ins(rows, line) -> dict:
    out = defaultdict(lambda: {"cells": 0, "moved_in": 0.0, "residents_today": 0.0,
                               "residents_after": 0.0})
    for r in rows:
        mi = float(r["moved_in"] or 0)
        if mi <= 0:
            continue
        area = receive_area(float(r["lon"]), float(r["lat"]), line)
        if area is None:
            continue
        a = out[area]
        a["cells"] += 1
        a["moved_in"] += mi
        a["residents_today"] += float(r["population_today"])
        a["residents_after"] += float(r["residents_plan"])
    south = [out[k] for k in list(out) if k.startswith("south_")]
    res = {k: {kk: round(vv) for kk, vv in v.items()} for k, v in sorted(out.items())}
    res["south_of_channel"] = {k: round(sum(a[k] for a in south))
                               for k in ("cells", "moved_in", "residents_today", "residents_after")}
    for k in ("port", "south_la_torre_sociopolis", "south_faitanar", "south_pinedo"):
        res.setdefault(k, {"cells": 0, "moved_in": 0, "residents_today": 0, "residents_after": 0})
    res["south_and_port"] = {"moved_in": res["south_of_channel"]["moved_in"] + res["port"]["moved_in"]}
    return res


def compute() -> dict:
    line = turia_line()
    na, ba, ma = read_grid(str(GRID_A))
    nr, br, mr = read_grid(str(GRID_RP))
    assert all(ma[k] == mr[k] for k in ("width", "height", "pixel_deg", "west", "north"))
    A = {n: i for i, n in enumerate(na)}
    R = {n: i for i, n in enumerate(nr)}
    width, px, west, north = ma["width"], ma["pixel_deg"], ma["west"], ma["north"]
    pop, frz = ba[A["population"]], ba[A["flood_river:in_zone"]]
    rp10 = br[R["flood_river_rp10"]]

    zone = {k: {"residents_in_zone": 0.0, "residents_in_zone_on_rp10_wet_cells": 0.0}
            for k in REGIONS}
    v0f = list(cells(ROOT / "plan/cells.csv"))
    for r in v0f:
        x, y = int(r["x"]), int(r["y"])
        i = y * width + x
        z = num(frz[i])
        if z <= 0:
            continue
        lon, lat = west + (x + 0.5) * px, north - (y + 0.5) * px
        k = zone_region(lon, lat, line)
        zone[k]["residents_in_zone"] += num(pop[i]) * z
        if num(rp10[i]) > 0:
            zone[k]["residents_in_zone_on_rp10_wet_cells"] += num(pop[i]) * z
    total = sum(v["residents_in_zone"] for v in zone.values())
    river_zone = {k: {"residents_in_zone": round(v["residents_in_zone"]),
                      "residents_in_zone_on_rp10_wet_cells":
                          round(v["residents_in_zone_on_rp10_wet_cells"]),
                      "share_pct": round(100 * v["residents_in_zone"] / total, 1)}
                  for k, v in zone.items()}
    river_zone["total"] = {"residents_in_zone": round(total)}

    # Residents who leave cells whose only counted zone is the river zone, in the old
    # bed region. Source cells are the same in v0e and v0f.
    leave_old_bed = 0.0
    leave_all = 0.0
    zones = ("flood_river", "flood_coast", "liquefaction", "landslide", "wildfire")
    for r in v0f:
        if not r["role"].startswith("move"):
            continue
        p = float(r["population_today"])
        leave_all += p
        x, y = int(r["x"]), int(r["y"])
        lon, lat = west + (x + 0.5) * px, north - (y + 0.5) * px
        if [k for k in zones if r[k] == "1"] == ["flood_river"] and \
                zone_region(lon, lat, line) == "old_bed":
            leave_old_bed += p

    v0e, v0e_meta = rebuild_v0e(with_meta=True)
    # The first port rule of the check, before the polygon: east of 0.329 W and south
    # of 39.452 N. Kept for comparison with the polygon.
    box = [r for r in v0e if float(r["moved_in"] or 0) > 0
           and float(r["lon"]) > -0.329 and float(r["lat"]) < 39.452]
    return {
        "about": "Our check of the toolkit data for Valencia; see backend/twin_api/datacheck/findings.py.",
        "inputs": {"call_ids": CALLS,
                   "files": [str(p.relative_to(ROOT)) for p in (GRID_A, GRID_RP)]
                   + [f"data/raw/{WATERWAYS_CALL}_export-features-waterways.geojson",
                      "plan/cells.csv"]},
        "rules": {"channel_band_m": CHANNEL_BAND_M},
        "river_zone": river_zone,
        "moves": {
            "residents_moving": round(leave_all),
            "residents_leaving_old_bed_cells_with_river_zone_only": round(leave_old_bed),
            "note": "Source cells are the same in plan v0e and v0f.",
        },
        "move_ins_v0e": move_ins(v0e, line),
        "move_ins_v0e_port_box": {"rule": "east of 0.329 W and south of 39.452 N",
                                  "cells": len(box),
                                  "moved_in": round(sum(float(r["moved_in"]) for r in box))},
        "moves_v0e": {"mean_distance_m": v0e_meta["move_distance_mean_m"],
                      "max_distance_m": v0e_meta["move_distance_max_m"]},
        "move_ins_v0f": move_ins(v0f, line),
    }


ENTRIES = [
    ("river_zone.residents_in_zone", "river_zone.total.residents_in_zone", "residents",
     "Residents in the toolkit's river flood zone today (population x zone share per 100 m cell)."),
    ("river_zone_old_bed.residents_in_zone", "river_zone.old_bed.residents_in_zone", "residents",
     "Residents in the river zone in the old bed of the Turia and its mouth, more than 700 m from today's channel."),
    ("river_zone_old_bed.share_pct", "river_zone.old_bed.share_pct", "%",
     "Share of the river zone's residents who live in the old bed of the Turia and its mouth."),
    ("river_zone_old_bed.residents_rp10_wet", "river_zone.old_bed.residents_in_zone_on_rp10_wet_cells", "residents",
     "Residents in the river zone in the old bed on cells that the toolkit's river model floods already in the 1-in-10-year event."),
    ("river_zone_port.residents_in_zone", "river_zone.port.residents_in_zone", "residents",
     "Residents in the river zone in the port and at the old river mouth, east of 0.333 W and south of 39.458 N."),
    ("river_zone_beach.residents_in_zone", "river_zone.beach.residents_in_zone", "residents",
     "Residents in the river zone on the beach strip of Cabanyal and Malva-rosa, where no river runs."),
    ("river_zone_channel.residents_in_zone", "river_zone.channel.residents_in_zone", "residents",
     "Residents in the river zone within 700 m of today's Turia channel."),
    ("river_zone_south.residents_in_zone", "river_zone.south.residents_in_zone", "residents",
     "Residents in the river zone south of 39.43 N (Albufera and the southern pedanías)."),
    ("river_zone_north.residents_in_zone", "river_zone.north.residents_in_zone", "residents",
     "Residents in the river zone north of 39.49 N."),
    ("moves_old_bed.residents", "moves.residents_leaving_old_bed_cells_with_river_zone_only", "residents",
     "Residents who move in the plan only because their cell in the old bed touches the river zone (same in v0e and v0f)."),
    ("v0e_south_of_channel.moved_in", "move_ins_v0e.south_of_channel.moved_in", "residents",
     "Residents that plan v0e moved onto cells south of today's Turia channel."),
    ("v0e_la_torre.moved_in", "move_ins_v0e.south_la_torre_sociopolis.moved_in", "residents",
     "Residents that plan v0e moved to La Torre and Sociópolis, south of the channel."),
    ("v0e_la_torre.residents_today", "move_ins_v0e.south_la_torre_sociopolis.residents_today", "residents",
     "Residents today on the cells in La Torre and Sociópolis that took move-ins in plan v0e."),
    ("v0e_la_torre.residents_after", "move_ins_v0e.south_la_torre_sociopolis.residents_after", "residents",
     "Residents on the same cells in La Torre and Sociópolis after plan v0e."),
    ("v0e_faitanar.moved_in", "move_ins_v0e.south_faitanar.moved_in", "residents",
     "Residents that plan v0e moved to cells south-west of the channel near Faitanar."),
    ("v0e_pinedo.moved_in", "move_ins_v0e.south_pinedo.moved_in", "residents",
     "Residents that plan v0e moved to Pinedo, south of the channel mouth."),
    ("v0e_port.moved_in", "move_ins_v0e.port.moved_in", "residents",
     "Residents that plan v0e moved onto port land (container terminals, car terminal, tank farm, quays)."),
    ("v0e_port.cells", "move_ins_v0e.port.cells", "count",
     "100 m cells on port land that took move-ins in plan v0e."),
    ("v0e_port_box.moved_in", "move_ins_v0e_port_box.moved_in", "residents",
     "Residents that plan v0e moved onto cells east of 0.329 W and south of 39.452 N, the first port rule of the check before the traced polygon."),
    ("v0e_moves.mean_distance_m", "moves_v0e.mean_distance_m", "m",
     "Mean move of plan v0e, before the v0f rules."),
    ("v0e_moves.max_distance_m", "moves_v0e.max_distance_m", "m",
     "Longest move of plan v0e, before the v0f rules."),
    ("v0e_south_and_port.moved_in", "move_ins_v0e.south_and_port.moved_in", "residents",
     "Residents that plan v0e moved south of the channel or onto port land, and that plan v0f places elsewhere."),
    ("v0f_south_and_port.moved_in", "move_ins_v0f.south_and_port.moved_in", "residents",
     "Residents that plan v0f moves south of the channel or onto port land."),
]


def fragment() -> dict:
    src = {"kind": "script", "script": "backend/twin_api/datacheck/findings.py",
           "command": "python -m twin_api.datacheck.findings --write (from backend/)",
           "inputs": ["data/raw/6b9539797ece4388_export-grid-population-built-surface-flo.tif",
                      "data/raw/9c59901d217b616d_export-grid-flood-river-rp100-flood-rive.tif",
                      f"data/raw/{WATERWAYS_CALL}_export-features-waterways.geojson",
                      "plan/cells.csv", "backend/twin_api/plan/build.py"],
           "call_ids": CALLS, "output": str(OUT.relative_to(ROOT))}
    out = json.loads(OUT.read_text())
    from ..register import resolve
    nums = []
    for sub, path, unit, text in ENTRIES:
        value = resolve(out, path)
        nums.append({"id": f"valencia.datacheck.{sub}", "value": value, "unit": unit,
                     "text": text, "source": dict(src, path=path, step=text,
                                                  round=1 if unit == "%" else 0),
                     "used_in": ["readme"]})
    nums.append({
        "id": "valencia.datacheck.old_bed_pont_de_les_arts.depth_rp10_m", "unit": "m",
        "text": "Deepest water of the toolkit's 1-in-10-year river flood on the Pont de les Arts "
                "crossing over the old Turia bed (crossing X-road-f2e0d767).",
        "source": {"kind": "toolkit", "tool": "read_sites", "call_id": "2e67f4daf1d2c9e0",
                   "path": "payload.sites[id=X-road-f2e0d767].values.flood_river_rp10.max",
                   "round": 2},
        "used_in": ["readme"]})
    nums.append({
        "id": "valencia.datacheck.old_bed_pont_exposicio.depth_rp10_m", "unit": "m",
        "text": "Deepest water of the toolkit's 1-in-10-year river flood on a crossing of the old "
                "Turia bed at the Pont de l'Exposició (crossing X-road-c1c1d8df).",
        "source": {"kind": "toolkit", "tool": "read_sites", "call_id": "fdf69a52b75964bb",
                   "path": "payload.sites[id=X-road-c1c1d8df].values.flood_river_rp10.max",
                   "round": 2},
        "used_in": ["readme"]})
    nums.append({"id": "valencia.datacheck.channel_band.distance_m", "value": CHANNEL_BAND_M,
                 "unit": "m",
                 "text": "Distance from today's Turia channel within which river-zone cells count as "
                         "the channel region rather than the old bed in this check.",
                 "source": dict(src, path="rules.channel_band_m", round=0,
                                step="Rule of the check, set in zone_region."),
                 "used_in": ["readme"]})
    for sub, value, title in (
            ("poyo_cedex.catchment_km2", 422.3,
             "Hispanopedia (Spanish Wikipedia mirror), Rambla del Poyo, infobox citing CEDEX"),
            ("poyo_text.catchment_km2", 479,
             "Hispanopedia (Spanish Wikipedia mirror), Rambla del Poyo, lead text without source")):
        nums.append({
            "id": f"valencia.datacheck.{sub}", "value": value, "unit": "km2",
            "text": "Catchment area of the Rambla del Poyo, which drains into the Albufera south "
                    "of today's Turia channel.",
            "source": {"kind": "external", "url": "https://es.hispanopedia.com/wiki/Rambla_del_Poyo",
                       "title": title},
            "used_in": ["readme"]})
    nums.append({
        "id": "valencia.datacheck.v0f_room_at_cap.residents", "unit": "residents",
        "text": "Room under the density cap of 313.5 residents per hectare on the receiving cells "
                "of plan v0f, more than the residents who move.",
        "source": {"kind": "script", "script": "backend/twin_api/plan/build.py",
                   "command": "python -m twin_api.plan.build (from backend/)",
                   "inputs": ["data/raw/6b9539797ece4388_export-grid-population-built-surface-flo.tif",
                              "data/raw/28b471bd4bc88dc6_export-grid-land-cover-elevation-slope-s.tif",
                              f"data/raw/{WATERWAYS_CALL}_export-features-waterways.geojson"],
                   "call_ids": ["6b9539797ece4388", "28b471bd4bc88dc6", WATERWAYS_CALL],
                   "step": "Sum over receiving cells of max(0, cap x area - residents today).",
                   "output": "plan/plan_meta.json", "path": "density_cap_derivation.room_at_p90",
                   "round": 0},
        "used_in": ["readme"]})
    return {"area": "datacheck", "numbers": nums}


def main(argv) -> int:
    res = compute()
    print(json.dumps(res, indent=1, ensure_ascii=False))
    if "--write" in argv:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(res, indent=1, ensure_ascii=False) + "\n")
        FRAGMENT.write_text(json.dumps(fragment(), indent=1, ensure_ascii=False) + "\n")
        print(f"wrote {OUT.relative_to(ROOT)} and {FRAGMENT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
