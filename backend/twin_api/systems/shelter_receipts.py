"""read_sites receipts for the shelter sites, in groups.

A group is one MultiPoint site holding up to GROUP shelter points. read_sites
reports for a MultiPoint, per hazard, the share of its points inside the zone
(tested on 5 December 2026: one safe point and one point in the old Turia bed
gave flood_river zone_share 0.5, call_id 307a98c6fa465e4b). A group with
zone_share 0 for a hazard therefore has every one of its points outside that
zone. Grouping keeps the evidence for some 400 sites to a few calls.

Commands
  batch    write systems/shelter_receipts_pending.json with groups for every
           site in systems/shelters.geojson that has no receipt yet, and print
           the read_sites "sites" argument (one line of JSON)
  ingest <call_id>...
           read those read_sites calls from data/calllog.jsonl, match their
           groups to the pending file and record every member site in
           systems/shelter_receipts.json (keyed by "lon,lat" of the site)

After ingest, run uv run python -m twin_api.systems.shelters (from backend/) to put the receipts
into the site features. Standard library only.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from ..paths import REPO_ROOT as ROOT
SITES = ROOT / "systems/shelters.geojson"
PENDING = ROOT / "systems/shelter_receipts_pending.json"
RECEIPTS = ROOT / "systems/shelter_receipts.json"
CALLLOG = ROOT / "data/calllog.jsonl"
COUNTED = ["flood_river", "flood_coast", "liquefaction", "landslide", "wildfire"]
GROUP = 10
TEST_CALL = "307a98c6fa465e4b"


def key(coords):
    return f"{coords[0]:.7f},{coords[1]:.7f}"


def load(path, default):
    if path.exists():
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    return default


def save(path, obj):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, indent=1)
        fh.write("\n")


def batch():
    sites = load(SITES, None)["features"]
    rec = load(RECEIPTS, {"sites": {}, "groups": {}})
    todo = [f for f in sites if key(f["geometry"]["coordinates"]) not in rec["sites"]]
    n = len(rec.get("groups", {}))
    pend = load(PENDING, {"groups": {}})
    batch_no = 1 + max([int(g.split("-")[1]) for g in list(rec["groups"]) + list(pend["groups"])] or [0])
    groups = {}
    for k in range(0, len(todo), GROUP):
        gid = f"G-{batch_no}-{k // GROUP + 1:02d}"
        part = todo[k:k + GROUP]
        groups[gid] = {"sites": [f["id"] for f in part],
                       "keys": [key(f["geometry"]["coordinates"]) for f in part],
                       "coordinates": [f["geometry"]["coordinates"] for f in part]}
    save(PENDING, {"groups": groups})
    arg = [{"id": gid, "geometry": {"type": "MultiPoint", "coordinates": g["coordinates"]}}
           for gid, g in groups.items()]
    print(f"{len(todo)} sites without receipt in {len(groups)} groups (batch {batch_no}; "
          f"{n} groups already recorded)", file=sys.stderr)
    print(json.dumps(arg, separators=(",", ":")))


def ingest(call_ids):
    pend = load(PENDING, {"groups": {}})["groups"]
    rec = load(RECEIPTS, {"sites": {}, "groups": {}})
    rec.setdefault("method", "read_sites on MultiPoint groups of shelter points; zone_share is "
                   f"the share of the group's points inside the zone (test call {TEST_CALL})")
    found = 0
    with open(CALLLOG, encoding="utf-8") as fh:
        rows = [json.loads(line) for line in fh if line.strip()]
    for row in rows:
        if row.get("call_id") not in call_ids or row.get("tool") != "read_sites":
            continue
        resp = row.get("response")
        if isinstance(resp, str):
            resp = json.loads(resp)
        for site in (resp.get("payload") or {}).get("sites", []):
            gid = site.get("id")
            if gid not in pend:
                continue
            exp = site.get("exposure") or {}
            shares = {h: (exp.get(h) or {}).get("zone_share") for h in COUNTED}
            modelled = all((exp.get(h) or {}).get("modelled") for h in COUNTED)
            zone_free = modelled and all(v == 0 for v in shares.values())
            # "not modelled for 20% of its points": the layer has no data there
            gaps = {}
            for h in COUNTED:
                m = re.search(r"not modelled for (\d+)% of its points", (exp.get(h) or {}).get("reason") or "")
                if m:
                    gaps[h] = round(int(m.group(1)) / 100 * len(pend[gid]["sites"]))
            elev = (site.get("values") or {}).get("elevation") or {}
            rec["groups"][gid] = {"call_id": row["call_id"], "data_version": row.get("data_version"),
                                  "sites": pend[gid]["sites"], "keys": pend[gid]["keys"],
                                  "zone_share": shares, "zone_free": zone_free,
                                  "points_without_data": gaps,
                                  "outside_boundary": site.get("outside_boundary"),
                                  "elevation_min_m": elev.get("min"), "elevation_max_m": elev.get("max")}
            for sid, k in zip(pend[gid]["sites"], pend[gid]["keys"]):
                rec["sites"][k] = {"call_id": row["call_id"], "group": gid, "site_id_at_receipt": sid,
                                   "zone_share": shares, "zone_free": zone_free}
            found += 1
    save(RECEIPTS, rec)
    bad = [g for g, v in rec["groups"].items() if not v["zone_free"]]
    gaps = {}
    for v in rec["groups"].values():
        for h, n in (v.get("points_without_data") or {}).items():
            gaps[h] = gaps.get(h, 0) + n
    print(f"points without data per hazard: {gaps}", file=sys.stderr)
    print(f"recorded {found} groups; {len(rec['sites'])} sites with receipts; "
          f"groups not zone-free: {bad}", file=sys.stderr)


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "batch":
        batch()
    elif len(sys.argv) >= 3 and sys.argv[1] == "ingest":
        ingest(set(sys.argv[2:]))
    else:
        print(__doc__)
        raise SystemExit(2)
