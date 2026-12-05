#!/usr/bin/env python3
"""Build data/screening/screening.csv from the check_city answers in the call log.

Every number comes from a logged PangeAI answer (find_place, check_city); the
only derived values are shares (residents in zone / residents 2025) and the
ranking, computed here. Run: python3 -I scripts/screening_table.py
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOG = ROOT / "data" / "calllog.jsonl"
OUT = ROOT / "data" / "screening" / "screening.csv"

COMPARED = ["flood_river", "flood_coast", "liquefaction", "landslide", "wildfire"]
OTHER = ["quake_pga", "hot_days"]
NEARLY_ALL = 0.5  # a compared zone holding half the residents or more is flagged


def main() -> int:
    entries = [json.loads(line) for line in open(LOG, encoding="utf-8")]
    places = {}
    for e in entries:
        if e["tool"] == "find_place" and e["status"] == "finished":
            resp = e["response"]
            for cand in resp["payload"]["candidates"]:
                places[cand["ref"]] = {
                    "query": e["args"].get("name"),
                    "display_name": cand["display_name"],
                    "admin_level": cand["admin_level"],
                    "area_km2": round(cand["area_km2"], 1),
                    "find_place_call_id": e["call_id"],
                }
    rows = []
    seen = set()
    for e in reversed(entries):  # latest complete answer per boundary
        if e["tool"] != "check_city" or e["status"] != "finished":
            continue
        ref = e["args"]["boundary_ref"]
        if ref in seen:
            continue
        seen.add(ref)
        p = e["response"]["payload"]
        pop = p["population_2025"]
        place = places.get(ref, {})
        row = {
            "city": place.get("display_name", ref).split(",")[0],
            "boundary_ref": ref,
            "admin_level": place.get("admin_level"),
            "area_km2": place.get("area_km2"),
            "residents_2025": round(pop),
            "lock_100k": p["population_check"]["passes"],
            "hazards_meeting_threshold": p["hazard_check"]["count"],
            "lock_2_hazards": p["hazard_check"]["passes"],
            "green_ha": round(p["land_today"]["green_ha"]),
            "biomass_carbon_t": round(p["land_today"]["biomass_carbon_t"]),
            "data_version": e["data_version"],
            "find_place_call_id": place.get("find_place_call_id"),
            "check_city_call_id": e["call_id"],
        }
        by_layer = {h["layer"]: h for h in p["hazards"]}
        flags = []
        compared_counts = []
        for layer in COMPARED + OTHER:
            h = by_layer.get(layer, {})
            res = h.get("residents_in_zone")
            share = (res / pop) if (res is not None and pop) else None
            row[f"{layer}_residents"] = None if res is None else round(res)
            row[f"{layer}_share"] = None if share is None else round(share, 3)
            row[f"{layer}_built_m2"] = (None if h.get("built_m2_in_zone") is None
                                        else round(h["built_m2_in_zone"]))
            row[f"{layer}_meets_threshold"] = h.get("meets_threshold")
            row[f"{layer}_city_wide"] = h.get("city_wide")
            row[f"{layer}_unmodelled_share"] = (None if h.get("unmodelled_resident_share") is None
                                                else round(h["unmodelled_resident_share"], 3))
            if layer in COMPARED and share is not None:
                compared_counts.append(share)
                if share >= NEARLY_ALL:
                    flags.append(f"{layer} {share:.0%}")
        row["max_compared_share"] = round(max(compared_counts), 3) if compared_counts else None
        row["sum_compared_residents"] = round(sum(
            row[f"{l}_residents"] or 0 for l in COMPARED))
        row["flags"] = "; ".join(flags)
        row["passes_locks"] = row["lock_100k"] and row["lock_2_hazards"]
        rows.append(row)

    # Rank: locks first, then the largest compared zone (smaller = fixable by
    # moving people), then more counted hazards, then fewer residents to move.
    rows.sort(key=lambda r: (not r["passes_locks"], r["max_compared_share"] or 9,
                             -r["hazards_meeting_threshold"], r["sum_compared_residents"]))
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    OUT.parent.mkdir(parents=True, exist_ok=True)
    cols = ["rank"] + [k for k in rows[0] if k != "rank"]
    with open(OUT, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    for r in rows:
        print(f"{r['rank']:>2} {r['city']:<28} pop={r['residents_2025']:>9,} "
              f"locks={'ok' if r['passes_locks'] else 'FAIL'} haz={r['hazards_meeting_threshold']} "
              f"max={r['max_compared_share']} flags=[{r['flags']}]")
    print(f"-> {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
