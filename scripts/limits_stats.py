#!/usr/bin/env python3
"""Numbers for the README section on the limits of the data.

Reads the 100 m export_grid GeoTIFF of the boundary (population, the
liquefaction class bands, quake_pga) and the list_layers answer in the call
log, and writes data/derived/valencia_limits.json:

- residents and cells today where the liquefaction map has no value (every
  liquefaction class band and the in_zone band are empty on a cell with
  population);
- the lowest and highest quake_pga (475-year peak ground acceleration, g)
  on cells with population inside the boundary;
- the shaking from which list_layers counts a liquefaction zone, read from
  its in_zone_rule text ("... and quake_pga >= 0.1");
- the smallest river catchment the river flood layer models, read from its
  rule_source text ("Catchments under 500 km2 are not modelled").

Usage: python3 -I scripts/limits_stats.py [--grid <grid_100m.tif>] [--out <json>]
Standard library only.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from grid_stats import read_grid  # noqa: E402

LOG = ROOT / "data" / "calllog.jsonl"
GRID = "data/raw/6b9539797ece4388_export-grid-population-built-surface-flo.tif"
LIST_LAYERS = "e4ed8844b6adfe00"


def list_layers() -> list:
    with open(LOG, encoding="utf-8") as fh:
        for line in fh:
            entry = json.loads(line)
            if entry.get("call_id") == LIST_LAYERS:
                return entry["response"]["payload"]["layers"]
    raise SystemExit(f"call {LIST_LAYERS} not in {LOG}")


def river_min_catchment_km2() -> float:
    layer = next(l for l in list_layers() if l["name"] == "flood_river")
    m = re.search(r"[Cc]atchments under\s*([0-9.]+)\s*km2", layer.get("rule_source") or "")
    if not m:
        raise SystemExit("no catchment threshold in the rule_source of flood_river")
    return float(m.group(1))


def liquefaction_rule_pga() -> float:
    with open(LOG, encoding="utf-8") as fh:
        for line in fh:
            entry = json.loads(line)
            if entry.get("call_id") == LIST_LAYERS:
                layers = entry["response"]["payload"]["layers"]
                rule = next(l["in_zone_rule"] for l in layers if l["name"] == "liquefaction")
                m = re.search(r"quake_pga\s*>=\s*([0-9.]+)", rule)
                if not m:
                    raise SystemExit(f"no quake_pga threshold in rule {rule!r}")
                return float(m.group(1))
    raise SystemExit(f"call {LIST_LAYERS} not in {LOG}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--grid", default=GRID)
    ap.add_argument("--out", default="data/derived/valencia_limits.json")
    ns = ap.parse_args()

    names, bands, _meta = read_grid(str(ROOT / ns.grid))
    col = {n: i for i, n in enumerate(names)}
    pop = bands[col["population"]]
    liq = [bands[col[n]] for n in names if n.startswith("liquefaction:")]
    pga = bands[col["quake_pga"]]

    no_data_res, no_data_cells, pga_vals = 0.0, 0, []
    for i, p in enumerate(pop):
        if math.isnan(p):
            continue
        if all(math.isnan(b[i]) for b in liq):
            no_data_res += p
            no_data_cells += 1
        if not math.isnan(pga[i]):
            pga_vals.append(pga[i])

    out = {
        "grid": ns.grid,
        "grid_call_id": Path(ns.grid).name.split("_")[0],
        "list_layers_call_id": LIST_LAYERS,
        "liquefaction_no_data_residents_today": round(no_data_res),
        "liquefaction_no_data_cells_today": no_data_cells,
        "quake_pga_min_g": round(min(pga_vals), 4),
        "quake_pga_max_g": round(max(pga_vals), 4),
        "liquefaction_zone_min_pga_g": liquefaction_rule_pga(),
        "flood_river_min_catchment_km2": river_min_catchment_km2(),
    }
    (ROOT / ns.out).write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
