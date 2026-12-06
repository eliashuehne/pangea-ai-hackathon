"""read_sites receipts for the city-system sites that have none yet.

Every site in systems/sites.geojson carries `receipt` (the call_id of a
read_sites check in data/calllog.jsonl) and `verified`. Energy and shelters
attach receipts in their own modules (twin_api.systems.energy,
twin_api.systems.shelter_receipts); the transit sites had none. This module
plans the read_sites calls for every energy and transit site still without a
receipt, checks the logged answers and writes the transit receipts. It makes
no toolkit call: Johannes' session runs the calls (requests/system-receipts.md).

How each kind is read. Counted hazards: flood_river, flood_coast,
liquefaction, landslide, wildfire. read_sites returns their exposure block
whatever the layers (call 80c57338d4b30dcc), so `layers` names only the values
a site needs.

- energy ground_pv, wind_cell (and any other energy site without a receipt):
  the site's own id and geometry, as twin_api.systems.energy.receipt_requests
  builds them, without the zone layers. twin_api.systems.energy attaches the
  receipt when it runs next; verify compares the read values with the site's
  numbers (solar yield, irradiation, wind power and speed).
- transit demand_point: MultiPoint groups of up to 10 points, layer
  population. read_sites reports for a MultiPoint the share of its points in
  each zone (test call 307a98c6fa465e4b, used the same way by
  twin_api.systems.shelter_receipts). A group with zone_share 0 for a hazard
  has every point outside that zone. The members of a failed group are read
  one by one in the next batch.
- transit crossing: the line cut into equal pieces of at most 25 m, one
  point in the middle of each piece, sent as a MultiPoint under the
  crossing's id, layers flood_river, flood_river_rp100, flood_river_rp10.
  zone_share times the line's length is its length in each zone; the largest
  value of each flood layer is its deepest point.

Pass rules (verify)
- every site: outside_boundary is false (crossings excepted, they may leave
  the city) and the sent geometry equals the geometry rebuilt from the
  current site file; a hazard that read_sites does not model is a data gap,
  not a failure.
- energy, demand_point: zone_share 0 for every counted hazard; energy values
  within TOL["energy_rel"] of the site's numbers.
- crossing: per hazard, |zone_share x length - length_in_<hazard>_m| within
  max(TOL["length_m"], TOL["length_rel"] x claimed); length_in_zone_m between
  the largest single-hazard length and the sum of them (each with the same
  tolerance); each claimed depth within max(TOL["depth_m"], TOL["depth_rel"] x
  claimed) of the largest read value.

Commands (from backend/, uv run python -m twin_api.systems.receipts ...)
  batch             write systems/receipt_batches.json: the read_sites calls
                    still needed, each sized to fit one answer page
  limits            check systems/receipt_batches.json against the toolkit
                    limits; exit code 1 on a breach
  show N            print request N as read_sites arguments (one line of JSON)
  verify [--write]  match the logged read_sites answers to the requests and
                    check them; exit code 1 if a site fails, is stale or has
                    no answer yet. --write records every checked site in
                    systems/receipts.json, puts the receipts into
                    systems/demand_points.geojson and systems/crossings.geojson
                    and rebuilds systems/sites.geojson
  audit             every verified site in systems/sites.geojson has a logged,
                    finished read_sites receipt; exit code 1 otherwise

twin_api.systems.transit puts the receipts from systems/receipts.json back
into its files on every rebuild (apply_ledger), as long as a site's geometry
is unchanged. Standard library only.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import sys
from pathlib import Path

from ..paths import REPO_ROOT as ROOT
from .common import distance_m, geom_key

SYSTEMS = ROOT / "systems"
FILES = {
    "energy": SYSTEMS / "energy.geojson",
    "demand": SYSTEMS / "demand_points.geojson",
    "crossings": SYSTEMS / "crossings.geojson",
    "sites": SYSTEMS / "sites.geojson",
    "shelter_receipts": SYSTEMS / "shelter_receipts.json",
}
BATCHES = SYSTEMS / "receipt_batches.json"
LEDGER = SYSTEMS / "receipts.json"
CALLLOG = ROOT / "data" / "calllog.jsonl"
LAYERS_FILE = ROOT / "data" / "layers.json"
SCRIPT = "backend/twin_api/systems/receipts.py"

BOUNDARY_REF = "e39384d8b7900f24"
COUNTED = ["flood_river", "flood_coast", "liquefaction", "landslide", "wildfire"]

# Toolkit limits for read_sites (PANGEAI_CHALLENGE.md): at most 50 sites and 10 layers per
# call. The brief names no vertex limit for inline sites; MAX_VERTICES applies the save_shapes
# limit as a cautious cap. Geometry types read_sites has answered inline in the call log.
MAX_SITES, MAX_LAYERS, MAX_VERTICES = 50, 10, 2000
TESTED_GEOMETRIES = {"Point", "MultiPoint", "Polygon", "MultiPolygon"}
VALENCIA_BBOX = (-0.60, 39.25, -0.20, 39.70)  # west, south, east, north: a sanity box

# Sites per answer page seen in the call log (Points: 13 at 1 layer in b43efd2c8e287fa2,
# 10 at 3 layers in b9b210ba610e0c56, 8 at 5 in ef05635ff47b6ea2, 7 at 6 in 9b82c437606a9f12;
# 12 MultiPoints of 10 points at 1 layer in 29d29ff71207e326). Requests are cut to these
# sizes so that each is likely one page; a longer answer pages with next_offset.
PAGE = {1: 12, 2: 11, 3: 10, 4: 9, 5: 8, 6: 7, 7: 7, 8: 6, 9: 6, 10: 5}
GROUP = 10           # demand points per MultiPoint group, the size tested for shelters
SAMPLE_M = 25.0      # largest piece of a crossing per sample point, the step of twin_api.systems.transit
DEMAND_LAYERS = ["population"]
CROSSING_LAYERS = ["flood_river", "flood_river_rp100", "flood_river_rp10"]
DEPTH_CLAIMS = {"flood_river": "max_depth_rp500_m", "flood_river_rp100": "max_depth_rp100_m",
                "flood_river_rp10": "max_depth_rp10_m"}
ENERGY_CLAIMS = {
    "ground_pv": {"pvout_kwh_per_kwp_day": "solar_pvout", "ghi_kwh_per_m2_day": "solar_ghi"},
    "wind_cell": {"wind_power_w_m2": "wind_power_100m", "wind_speed_ms": "wind_speed_100m"},
    "wind_turbine": {"wind_power_w_m2": "wind_power_100m", "wind_speed_ms": "wind_speed_100m"},
}
TOL = {"length_m": 100.0, "length_rel": 0.25, "depth_m": 0.5, "depth_rel": 0.25, "energy_rel": 0.02}


# ---------------------------------------------------------------- small helpers

def load_json(path: Path, default=None):
    if not Path(path).exists():
        return default
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def write_json(path: Path, obj, indent=1) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, indent=indent, ensure_ascii=False)
        fh.write("\n")


def write_batches(path: Path, out: dict) -> None:
    """Header indented, one request per line (the file stays small and diffs by request)."""
    head = json.dumps({k: v for k, v in out.items() if k != "requests"}, indent=1, ensure_ascii=False)
    lines = [json.dumps(r, separators=(",", ":"), ensure_ascii=False) for r in out["requests"]]
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(head[:-1].rstrip() + ',\n "requests": [\n  ' + ",\n  ".join(lines) + "\n ]\n}\n")


def fid(f) -> str:
    return (f.get("properties") or {}).get("id") or f.get("id")


def fingerprint(geom) -> str:
    """Short hash of a geometry, coordinates rounded to 7 decimals."""
    return hashlib.sha1(geom_key(geom).encode()).hexdigest()[:16]


def positions(coords):
    if isinstance(coords, (list, tuple)) and coords and isinstance(coords[0], (int, float)):
        yield coords
        return
    for part in coords or []:
        yield from positions(part)


def vertices(geom) -> int:
    return sum(1 for _ in positions(geom.get("coordinates")))


def page_size(layers) -> int:
    return PAGE[max(1, min(len(layers), MAX_LAYERS))]


def read_calllog(path: Path = CALLLOG) -> list:
    rows = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue
    return rows


def response(row):
    r = row.get("response")
    if isinstance(r, str):
        try:
            r = json.loads(r)
        except ValueError:
            return {}
    return r or {}


def inline_receipts(rows) -> dict:
    """site id -> list of {call_id, geometry, site, layers, ts, data_version} from finished
    read_sites calls with inline sites (as common.read_sites_receipts, from rows)."""
    out: dict = {}
    for row in rows:
        if row.get("tool") != "read_sites" or row.get("status") != "finished":
            continue
        args = row.get("args") or {}
        sent = {s.get("id"): s.get("geometry") for s in args.get("sites") or []}
        if not sent:
            continue
        for site in (response(row).get("payload") or {}).get("sites") or []:
            sid = site.get("id")
            if sid in sent:
                out.setdefault(sid, []).append({
                    "call_id": row["call_id"], "geometry": sent[sid], "site": site,
                    "layers": args.get("layers") or [], "ts": row.get("ts_utc") or "",
                    "data_version": row.get("data_version"),
                })
    return out


def find_receipt(receipts: dict, sid: str, geom: dict, layers) -> dict | None:
    """Latest answer for this id read on exactly this geometry with all the layers."""
    key = geom_key(geom)
    best = None
    for r in receipts.get(sid, []):
        if geom_key(r["geometry"]) != key or not set(layers) <= set(r["layers"]):
            continue
        if best is None or r["ts"] > best["ts"]:
            best = r
    return best


# ---------------------------------------------------------------- geometry of a reading

def sample_line(coords, step: float = 25.0):
    """Cut a line into n equal pieces of at most `step` metres and return the middle point
    of each piece (lon, lat rounded to 6 decimals) and the line's length in metres."""
    segs = [distance_m(coords[i][0], coords[i][1], coords[i + 1][0], coords[i + 1][1])
            for i in range(len(coords) - 1)]
    total = sum(segs)
    if not segs:
        return [[round(coords[0][0], 6), round(coords[0][1], 6)]], 0.0
    n = max(1, math.ceil(total / step - 1e-9))
    piece = total / n
    out, k, before = [], 0, 0.0
    for j in range(n):
        t = (j + 0.5) * piece
        while k < len(segs) - 1 and before + segs[k] < t:
            before += segs[k]
            k += 1
        f = 0.0 if segs[k] == 0 else min(1.0, max(0.0, (t - before) / segs[k]))
        a, b = coords[k], coords[k + 1]
        out.append([round(a[0] + f * (b[0] - a[0]), 6), round(a[1] + f * (b[1] - a[1]), 6)])
    return out, total


def crossing_geometry(feature) -> tuple:
    pts, length = sample_line(feature["geometry"]["coordinates"], SAMPLE_M)
    return {"type": "MultiPoint", "coordinates": pts}, length


def group_id(member_ids) -> str:
    return "DPG-" + hashlib.sha1("|".join(member_ids).encode()).hexdigest()[:10]


def group_geometry(points) -> dict:
    return {"type": "MultiPoint", "coordinates": [list(p["geometry"]["coordinates"][:2]) for p in points]}


# ---------------------------------------------------------------- planning

def chunk(sites, layers, cap=None):
    """Split sites into requests of at most one page and MAX_VERTICES vertices."""
    size = min(cap or page_size(layers), MAX_SITES)
    out, cur, verts = [], [], 0
    for s in sites:
        v = vertices(s["geometry"])
        if cur and (len(cur) == size or verts + v > MAX_VERTICES):
            out.append(cur)
            cur, verts = [], 0
        cur.append(s)
        verts += v
    if cur:
        out.append(cur)
    return out


def energy_sites(energy_fc, receipts) -> list:
    """Energy calls still needed, from twin_api.systems.energy.receipt_requests, without the
    counted zone layers (exposure comes with every answer) and without sites whose answer is
    already logged (the energy module attaches it when it runs next)."""
    from . import energy
    feats = [f for f in energy_fc.get("features") or []]
    for f in feats:
        f.setdefault("id", fid(f))
    out = []
    for call in energy.receipt_requests(feats):
        layers = [x for x in call["layers"] if x not in COUNTED]
        for s in call["sites"]:
            if find_receipt(receipts, s["id"], s["geometry"], []):
                continue
            out.append({"kind": call["kind"], "layers": layers, "site": s})
    return out


def plan(energy_fc, demand_fc, crossings_fc, ledger, receipts) -> dict:
    """All read_sites requests still needed, grouped by system and kind, numbered from 1."""
    entries = (ledger or {}).get("sites") or {}

    def state(f):
        e = entries.get(fid(f))
        if e and e.get("geometry") == fingerprint(f["geometry"]):
            return e
        return None

    groups = []  # (system, kind, layers, sites, members)
    # energy, by kind and layer set
    by_kind: dict = {}
    for item in energy_sites(energy_fc or {"features": []}, receipts):
        by_kind.setdefault((item["kind"], tuple(item["layers"])), []).append(item["site"])
    for (kind, layers), sites in sorted(by_kind.items()):
        groups.append(("energy", kind, list(layers), sites, {}))

    # demand points: groups of GROUP, members of a failed group alone
    grouped, alone = [], []
    for f in sorted((demand_fc or {}).get("features") or [], key=fid):
        e = state(f)
        if e is None:
            grouped.append(f)
        elif not e.get("pass") and e.get("read_as") != fid(f):
            alone.append(f)
    sites, members = [], {}
    for k in range(0, len(grouped), GROUP):
        part = grouped[k:k + GROUP]
        ids = [fid(p) for p in part]
        gid = group_id(ids)
        sites.append({"id": gid, "geometry": group_geometry(part), "properties": {"members": ids}})
        members[gid] = ids
    for f in alone:
        sites.append({"id": fid(f), "geometry": {"type": "Point", "coordinates": list(f["geometry"]["coordinates"][:2])}})
        members[fid(f)] = [fid(f)]
    if sites:
        groups.append(("transit", "demand_point", DEMAND_LAYERS, sites, members))

    # crossings by rank, the line sampled every SAMPLE_M at most
    sites = []
    for f in sorted((crossings_fc or {}).get("features") or [],
                    key=lambda f: ((f.get("properties") or {}).get("rank") or 10**9, fid(f))):
        if state(f) is not None:
            continue
        geom, length = crossing_geometry(f)
        sites.append({"id": fid(f), "geometry": geom,
                      "properties": {"sample_every_m": round(length / len(geom["coordinates"]), 2)}})
    if sites:
        groups.append(("transit", "crossing", CROSSING_LAYERS, sites, {}))

    requests = []
    for system, kind, layers, sites, members in groups:
        for part in chunk(sites, layers):
            req = {"n": len(requests) + 1, "system": system, "kind": kind,
                   "layers": list(layers), "boundary_ref": BOUNDARY_REF,
                   "vertices": sum(vertices(s["geometry"]) for s in part),
                   "expected_pages": math.ceil(len(part) / page_size(layers)),
                   "sites": part}
            if members:
                req["members"] = {s["id"]: members[s["id"]] for s in part}
            requests.append(req)
    count = {}
    for r in requests:
        c = count.setdefault(f"{r['system']}.{r['kind']}", {"requests": 0, "sites_read": 0, "sites_covered": 0})
        c["requests"] += 1
        c["sites_read"] += len(r["sites"])
        c["sites_covered"] += sum(len(v) for v in r.get("members", {}).values()) or len(r["sites"])
    return {
        "generated_by": SCRIPT,
        "command": "cd backend && uv run python -m twin_api.systems.receipts batch",
        "boundary_ref": BOUNDARY_REF,
        "method": {"demand_group_points": GROUP, "crossing_sample_max_m": SAMPLE_M,
                   "page_sizes_seen": PAGE, "tolerances": TOL},
        "limits": {"sites": MAX_SITES, "layers": MAX_LAYERS, "vertices": MAX_VERTICES,
                   "geometry_types": sorted(TESTED_GEOMETRIES)},
        "summary": count,
        "calls_expected": sum(r["expected_pages"] for r in requests),
        "requests": requests,
    }


def known_layers() -> set:
    data = load_json(LAYERS_FILE, {}) or {}
    return {(l.get("id") or l.get("name")) for l in (data.get("payload") or {}).get("layers") or []}


def check_limits(requests, layer_names=None) -> list:
    """Problems of each request against the toolkit limits (empty list: all within)."""
    problems = []
    infra = {"railways", "substations", "power_lines", "power_plants", "waterways",
             "protected_areas", "roads", "buildings"}
    seen_n = set()
    for r in requests:
        n = r.get("n")
        where = f"request {n}"
        if n in seen_n:
            problems.append(f"{where}: number used twice")
        seen_n.add(n)
        sites, layers = r.get("sites") or [], r.get("layers") or []
        if not 1 <= len(sites) <= MAX_SITES:
            problems.append(f"{where}: {len(sites)} sites (1 to {MAX_SITES})")
        if not 1 <= len(layers) <= MAX_LAYERS:
            problems.append(f"{where}: {len(layers)} layers (1 to {MAX_LAYERS})")
        for layer in layers:
            base = layer.split(":", 1)[1] if layer.startswith("distance_to:") else layer
            if layer.startswith("distance_to:") and base not in infra:
                problems.append(f"{where}: distance_to on {base}, not an infrastructure layer")
            elif layer_names and base not in layer_names:
                problems.append(f"{where}: unknown layer {layer}")
        verts = sum(vertices(s.get("geometry") or {}) for s in sites)
        if verts > MAX_VERTICES:
            problems.append(f"{where}: {verts} vertices (cap {MAX_VERTICES})")
        if r.get("vertices") is not None and r["vertices"] != verts:
            problems.append(f"{where}: vertices field {r['vertices']} != {verts}")
        ids = [s.get("id") for s in sites]
        if len(set(ids)) != len(ids):
            problems.append(f"{where}: duplicate site ids")
        w, s_, e, n_ = VALENCIA_BBOX
        for s in sites:
            g = s.get("geometry") or {}
            if not isinstance(s.get("id"), str) or not s["id"]:
                problems.append(f"{where}: site without id")
            if g.get("type") not in TESTED_GEOMETRIES:
                problems.append(f"{where} {s.get('id')}: geometry {g.get('type')} not tested with read_sites")
            pts = list(positions(g.get("coordinates")))
            if not pts:
                problems.append(f"{where} {s.get('id')}: empty geometry")
            if any(not (w <= p[0] <= e and s_ <= p[1] <= n_) for p in pts):
                problems.append(f"{where} {s.get('id')}: coordinate outside Valencia")
            members = (r.get("members") or {}).get(s.get("id"))
            if r.get("kind") == "demand_point" and members is None:
                problems.append(f"{where} {s.get('id')}: demand read without members")
            if members is not None and g.get("type") == "MultiPoint" and len(members) != len(pts):
                problems.append(f"{where} {s.get('id')}: {len(members)} members, {len(pts)} points")
            if members is not None and len(members) > GROUP:
                problems.append(f"{where} {s.get('id')}: {len(members)} members (at most {GROUP})")
    return problems


# ---------------------------------------------------------------- checks

def zone_check(site, boundary=True) -> tuple:
    """(problems, data gaps, zone shares) for the counted hazards of one answer."""
    exp = site.get("exposure") or {}
    problems, gaps, shares = [], {}, {}
    for h in COUNTED:
        e = exp.get(h) or {}
        shares[h] = e.get("zone_share")
        reason = e.get("reason") or ""
        if e.get("modelled") is False:
            gaps[h] = reason or "not modelled"
            continue
        m = re.search(r"not modelled for (\d+)% of its points", reason)
        if m:
            gaps[h] = f"not modelled for {m.group(1)}% of its points"
        elif e.get("unmodelled_share"):
            gaps[h] = f"not modelled on {e['unmodelled_share']:.0%} of the site"
        if e.get("zone_share") is None:
            problems.append(f"{h}: no zone_share")
        elif e["zone_share"] != 0:
            problems.append(f"{h}: zone_share {e['zone_share']}")
    if boundary and site.get("outside_boundary"):
        problems.append("outside_boundary")
    return problems, gaps, shares


def layer_value(site, layer):
    v = (site.get("values") or {}).get(layer) or {}
    return v.get("value") if v.get("value") is not None else v.get("mean")


def layer_max(site, layer):
    v = (site.get("values") or {}).get(layer) or {}
    return v.get("max") if v.get("max") is not None else v.get("value")


def within(got, claimed, abs_tol, rel_tol) -> bool:
    return abs(got - claimed) <= max(abs_tol, rel_tol * abs(claimed))


def energy_check(props, site) -> tuple:
    problems, gaps, shares = zone_check(site)
    values = {}
    for key, layer in ENERGY_CLAIMS.get(props.get("kind"), {}).items():
        got, claimed = layer_value(site, layer), props.get(key)
        values[layer] = got
        if claimed is None:
            continue
        if got is None:
            problems.append(f"{key}: read_sites gave no {layer}")
        elif not within(got, claimed, 0.0, TOL["energy_rel"]):
            problems.append(f"{key}: read_sites {layer} {got:.4g}, site {claimed}")
    return problems, {"zone_shares": shares, "data_gaps": gaps, "values": values}


def crossing_check(props, site, length_m) -> tuple:
    exp = site.get("exposure") or {}
    problems = []
    lengths, gaps = {}, {}
    for h in COUNTED:
        e = exp.get(h) or {}
        claimed = props.get(f"length_in_{h}_m") or 0
        reason = e.get("reason") or ""
        if e.get("modelled") is False:
            gaps[h] = reason or "not modelled"
            lengths[h] = None
            if claimed > TOL["length_m"]:
                problems.append(f"length_in_{h}_m: read_sites does not model {h} here, site {claimed} m")
            continue
        m = re.search(r"not modelled for (\d+)% of its points", reason)
        if m:
            gaps[h] = f"not modelled for {m.group(1)}% of its points"
        share = e.get("zone_share")
        if share is None:
            problems.append(f"{h}: no zone_share")
            lengths[h] = None
            continue
        got = share * length_m
        lengths[h] = round(got)
        if not within(got, claimed, TOL["length_m"], TOL["length_rel"]):
            problems.append(f"length_in_{h}_m: read_sites {got:.0f} m, site {claimed} m")
    known = [v for v in lengths.values() if v is not None]
    claimed_zone = props.get("length_in_zone_m")
    if claimed_zone is not None and known:
        low, high = max(known), min(length_m, sum(known))
        slack = max(TOL["length_m"], TOL["length_rel"] * claimed_zone)
        if not (low - slack <= claimed_zone <= high + slack):
            problems.append(f"length_in_zone_m: site {claimed_zone} m, read_sites {low:.0f} to {high:.0f} m")
    depths = {}
    for layer, key in DEPTH_CLAIMS.items():
        got, claimed = layer_max(site, layer), props.get(key)
        depths[layer] = got
        if claimed is None:
            continue
        if got is None:
            if claimed > TOL["depth_m"]:
                problems.append(f"{key}: read_sites gave no {layer}, site {claimed} m")
            continue
        if not within(got, claimed, TOL["depth_m"], TOL["depth_rel"]):
            problems.append(f"{key}: read_sites {got:.2f} m, site {claimed} m")
    return problems, {"length_m": round(length_m), "length_in_zone_m": lengths, "max_depth_m": depths,
                      "data_gaps": gaps, "outside_boundary": site.get("outside_boundary")}


# ---------------------------------------------------------------- verify

def verify(batches, receipts, energy_fc, demand_fc, crossings_fc) -> tuple:
    """Check every site of every request. Returns (results, report) where results maps a
    site id (each demand point of a group on its own) to its ledger entry, and report
    lists, per site read, its state: pass, fail, stale or missing."""
    feats = {
        "energy": {fid(f): f for f in (energy_fc or {}).get("features") or []},
        "demand": {fid(f): f for f in (demand_fc or {}).get("features") or []},
        "crossings": {fid(f): f for f in (crossings_fc or {}).get("features") or []},
    }
    results, report = {}, []
    for req in batches.get("requests") or []:
        kind, layers = req["kind"], req["layers"]
        for s in req["sites"]:
            sid, sent = s["id"], s["geometry"]
            row = {"request": req["n"], "system": req["system"], "kind": kind, "id": sid}
            # the geometry this site has now
            if kind == "crossing":
                f = feats["crossings"].get(sid)
                now = crossing_geometry(f) if f else None
                stale = now is None or geom_key(now[0]) != geom_key(sent)
            elif kind == "demand_point":
                pts = [feats["demand"].get(m) for m in req["members"][sid]]
                stale = any(p is None for p in pts) or geom_key(
                    group_geometry(pts) if sent["type"] == "MultiPoint" else
                    {"type": "Point", "coordinates": list(pts[0]["geometry"]["coordinates"][:2])}) != geom_key(sent)
            else:
                f = feats["energy"].get(sid)
                stale = f is None or geom_key((f["properties"].get("receipt_point") or f["geometry"])) != geom_key(sent)
            if stale:
                report.append({**row, "state": "stale", "problems": ["site changed or gone since the batch was written"]})
                continue
            rec = find_receipt(receipts, sid, sent, layers)
            if rec is None:
                report.append({**row, "state": "missing", "problems": []})
                continue
            site = rec["site"]
            base = {"system": req["system"], "kind": kind, "call_id": rec["call_id"], "read_as": sid,
                    "data_version": rec["data_version"]}
            if kind == "crossing":
                f = feats["crossings"][sid]
                problems, check = crossing_check(f["properties"], site, now[1])
                results[sid] = {**base, "geometry": fingerprint(f["geometry"]), "pass": not problems,
                                "problems": problems, "check": {**check, "samples": len(sent["coordinates"])}}
            elif kind == "demand_point":
                problems, gaps, shares = zone_check(site)
                vals = (site.get("values") or {}).get("population") or {}
                check = {"zone_shares": shares, "data_gaps": gaps, "points_read_together": len(pts),
                         "population_per_ha": {k: vals.get(k) for k in ("value", "min", "mean", "max")
                                               if vals.get(k) is not None}}
                for p in pts:
                    results[fid(p)] = {**base, "geometry": fingerprint(p["geometry"]), "pass": not problems,
                                       "problems": problems, "check": check}
            else:
                f = feats["energy"][sid]
                problems, check = energy_check(f["properties"], site)
                results[sid] = {**base, "geometry": fingerprint(f["geometry"]), "pass": not problems,
                                "problems": problems, "check": check}
            report.append({**row, "state": "pass" if not problems else "fail", "problems": problems,
                           "call_id": rec["call_id"]})
    return results, report


def apply_ledger(features, ledger) -> dict:
    """Put receipts from the ledger into transit features whose geometry is unchanged;
    every other transit feature gets receipt null and verified false."""
    entries = (ledger or {}).get("sites") or {}
    counts = {"features": 0, "receipt": 0, "verified": 0}
    for f in features:
        p = f["properties"]
        if p.get("system") not in (None, "transit"):
            continue
        counts["features"] += 1
        e = entries.get(fid(f))
        p.pop("receipt_check", None)
        p.pop("receipt_problems", None)
        if not e or e.get("geometry") != fingerprint(f["geometry"]):
            p["receipt"], p["verified"] = None, False
            continue
        p["receipt"] = e["call_id"]
        p["verified"] = bool(e["pass"])
        check = {k: v for k, v in (e.get("check") or {}).items()
                 if k != "population_per_ha" and not (k == "data_gaps" and not v)}
        p["receipt_check"] = {"read_as": e["read_as"], **check}
        if e.get("problems"):
            p["receipt_problems"] = e["problems"]
        counts["receipt"] += 1
        counts["verified"] += int(bool(e["pass"]))
    return counts


# ---------------------------------------------------------------- audit

def audit(sites_fc, rows, ledger=None, shelter_receipts=None) -> tuple:
    """Per system and kind: sites, verified, with receipt. Problems: a verified site whose
    receipt is not a finished read_sites call in the log. Evidence says how the call
    covers the site: direct (its id), group (a MultiPoint group holding it), heat spot
    (a tree row inside the heat spot that was read) or call only."""
    calls = {r.get("call_id"): r for r in rows}
    ids_in = {}
    for cid, r in calls.items():
        if r.get("tool") == "read_sites":
            ids_in[cid] = {s.get("id") for s in (response(r).get("payload") or {}).get("sites") or []}
    entries = (ledger or {}).get("sites") or {}
    shelter_sites = (shelter_receipts or {}).get("sites") or {}
    table, problems = {}, []
    for f in sites_fc.get("features") or []:
        p = f["properties"]
        key = f"{p.get('system')}.{p.get('kind')}"
        t = table.setdefault(key, {"sites": 0, "verified": 0, "receipt": 0, "evidence": {}})
        t["sites"] += 1
        rec = p.get("receipt")
        t["receipt"] += int(bool(rec))
        if not p.get("verified"):
            continue
        t["verified"] += 1
        row = calls.get(rec)
        if not rec or row is None:
            problems.append(f"{p.get('id')}: verified, receipt {rec!r} not in the call log")
            continue
        if row.get("tool") != "read_sites" or row.get("status") != "finished":
            problems.append(f"{p.get('id')}: verified, receipt {rec} is {row.get('tool')} {row.get('status')}")
            continue
        ids = ids_in.get(rec, set())
        coords = (f.get("geometry") or {}).get("coordinates")
        skey = f"{coords[0]:.7f},{coords[1]:.7f}" if isinstance(coords, list) and coords and isinstance(coords[0], (int, float)) else None
        if p.get("id") in ids:
            ev = "direct"
        elif (entries.get(p.get("id")) or {}).get("read_as") in ids:
            ev = "group"
        elif skey and (shelter_sites.get(skey) or {}).get("group") in ids:
            ev = "group"
        elif p.get("heat_spot") in ids:
            ev = "heat spot"
        else:
            ev = "call only"
        t["evidence"][ev] = t["evidence"].get(ev, 0) + 1
    return table, problems


# ---------------------------------------------------------------- command line

def load_inputs():
    return (load_json(FILES["energy"], {"features": []}), load_json(FILES["demand"], {"features": []}),
            load_json(FILES["crossings"], {"features": []}))


def cmd_batch() -> int:
    energy_fc, demand_fc, crossings_fc = load_inputs()
    rows = read_calllog()
    out = plan(energy_fc, demand_fc, crossings_fc, load_json(LEDGER, {}), inline_receipts(rows))
    problems = check_limits(out["requests"], known_layers())
    for line in problems:
        print("LIMIT", line, file=sys.stderr)
    if problems:
        print(f"{len(problems)} limit breaches, {BATCHES.relative_to(ROOT)} not written", file=sys.stderr)
        return 1
    write_batches(BATCHES, out)
    for key, c in out["summary"].items():
        print(f"{key}: {c['sites_covered']} sites in {c['sites_read']} reads, {c['requests']} requests")
    print(f"{len(out['requests'])} requests, about {out['calls_expected']} read_sites calls; "
          f"wrote {BATCHES.relative_to(ROOT)}")
    return 0


def cmd_limits() -> int:
    batches = load_json(BATCHES)
    if batches is None:
        print(f"{BATCHES.relative_to(ROOT)} missing: run batch first", file=sys.stderr)
        return 1
    problems = check_limits(batches["requests"], known_layers())
    for line in problems:
        print("LIMIT", line)
    reqs = batches["requests"]
    if reqs:
        print(f"{len(reqs)} requests; largest: {max(len(r['sites']) for r in reqs)} sites, "
              f"{max(len(r['layers']) for r in reqs)} layers, {max(r['vertices'] for r in reqs)} vertices")
    print("OK" if not problems else f"{len(problems)} limit breaches")
    return 0 if not problems else 1


def cmd_show(n: int) -> int:
    batches = load_json(BATCHES) or {"requests": []}
    req = next((r for r in batches["requests"] if r["n"] == n), None)
    if req is None:
        print(f"no request {n}", file=sys.stderr)
        return 1
    print(f"request {n}: {req['system']} {req['kind']}, {len(req['sites'])} sites, {req['vertices']} vertices, "
          f"about {req['expected_pages']} page(s); repeat with offset = next_offset until it is null",
          file=sys.stderr)
    args = {"sites": req["sites"], "layers": req["layers"], "boundary_ref": req["boundary_ref"]}
    print(json.dumps(args, separators=(",", ":"), ensure_ascii=False))
    return 0


def cmd_verify(write: bool) -> int:
    batches = load_json(BATCHES)
    if batches is None:
        print(f"{BATCHES.relative_to(ROOT)} missing: run batch first", file=sys.stderr)
        return 1
    energy_fc, demand_fc, crossings_fc = load_inputs()
    rows = read_calllog()
    results, report = verify(batches, inline_receipts(rows), energy_fc, demand_fc, crossings_fc)
    table = {}
    for r in report:
        t = table.setdefault(f"{r['system']}.{r['kind']}", {"pass": 0, "fail": 0, "stale": 0, "missing": 0})
        t[r["state"]] += 1
    for key, t in table.items():
        print(f"{key}: " + ", ".join(f"{v} {k}" for k, v in t.items()) + " (reads)")
    bad = [r for r in report if r["state"] in ("fail", "stale")]
    for r in bad[:80]:
        print(f"PROBLEM request {r['request']} {r['id']} ({r['state']}"
              f"{', ' + r['call_id'] if r.get('call_id') else ''}): {'; '.join(r['problems'])}")
    if len(bad) > 80:
        print(f"... and {len(bad) - 80} more")
    energy_read = [r for r in report if r["system"] == "energy" and r["state"] == "pass"]
    if energy_read:
        print(f"{len(energy_read)} energy sites read: run `uv run python -m twin_api.systems.energy` "
              "so it attaches their receipts")
    if write:
        ledger = load_json(LEDGER) or {}
        ledger.setdefault("sites", {})
        ledger["generated_by"] = SCRIPT
        ledger["method"] = ("transit sites read with read_sites (demand points in MultiPoint groups of up to "
                            f"{GROUP}; crossings as points at most {SAMPLE_M:.0f} m apart along the line); "
                            "see the module docstring for the pass rules")
        ledger["tolerances"] = TOL
        for sid, e in results.items():
            if e["system"] == "transit":
                ledger["sites"][sid] = e
        ledger["sites"] = dict(sorted(ledger["sites"].items()))
        write_json(LEDGER, ledger)
        for key in ("demand", "crossings"):
            fc = load_json(FILES[key])
            if fc is None:
                continue
            counts = apply_ledger(fc["features"], ledger)
            with open(FILES[key], "w", encoding="utf-8") as fh:
                json.dump(fc, fh, indent=1, ensure_ascii=False)
            print(f"{FILES[key].relative_to(ROOT)}: {counts['receipt']} of {counts['features']} sites with a "
                  f"receipt, {counts['verified']} verified")
        from . import sites
        sites.main([])
    missing = sum(1 for r in report if r["state"] == "missing")
    if not bad and not missing:
        print("OK")
        return 0
    print(f"{len(bad)} reads failed or stale, {missing} without an answer yet")
    return 1


def cmd_audit() -> int:
    table, problems = audit(load_json(FILES["sites"], {"features": []}), read_calllog(),
                            load_json(LEDGER, {}), load_json(FILES["shelter_receipts"], {}))
    for key in sorted(table):
        t = table[key]
        ev = ", ".join(f"{v} {k}" for k, v in sorted(t["evidence"].items()))
        print(f"{key}: {t['verified']} of {t['sites']} verified, {t['receipt']} with a receipt"
              f"{' (' + ev + ')' if ev else ''}")
    total = sum(t["sites"] for t in table.values())
    verified = sum(t["verified"] for t in table.values())
    print(f"all systems: {verified} of {total} sites verified")
    for line in problems[:80]:
        print("PROBLEM", line)
    print("OK" if not problems else f"{len(problems)} verified sites without a logged read_sites receipt")
    return 0 if not problems else 1


def main(argv) -> int:
    if argv[:1] == ["batch"]:
        return cmd_batch()
    if argv[:1] == ["limits"]:
        return cmd_limits()
    if argv[:1] == ["show"] and len(argv) == 2 and argv[1].isdigit():
        return cmd_show(int(argv[1]))
    if argv[:1] == ["verify"]:
        return cmd_verify("--write" in argv)
    if argv[:1] == ["audit"]:
        return cmd_audit()
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
