#!/usr/bin/env python3
"""Utopia features beyond the minimum, rebuilt from toolkit data with one command.

Standard library only. Inputs and cited values are listed in features/config.json.

Features
- flood_park: the land the housing plan frees in the river zone (use "river
  retention park" in plan/freed_land_uses.json), split into three stages by
  the toolkit's river flood depth: wet in the 1-in-10-year flood, wet from the
  1-in-100-year flood, wet only in the 1-in-500-year flood.
- bridges: the river crossings of the network model (network/crossings.geojson),
  each with its 1-in-500-year water level (ground plus flood depth at the
  crossing's deepest point, read with read_sites) and a soffit at that level
  plus the freeboard of the cited guidance.
- metro: a second metro control centre on the safe cell farthest from the river
  and coastal zones, next to a metro line and to a substation that is itself
  outside the zones; flood gates at rail tunnel portals near the river zone;
  today's and the interim control centre as reference points.
- early_warning: river gauges where mapped rivers enter the city, sirens at
  every bridge and in every larger part of the flood park.

Receipts: every feature names the read_sites check (call id and site id) that
confirms its location and the values that place it. The checks are found in
data/calllog.jsonl by site id; a feature without a matching check stays
verified = false.

Usage (repo root):
  python3 -I backend/twin_api/features/build.py          rebuild every file
  python3 -I backend/twin_api/features/build.py sites    write the sites for the
                                                         read_sites and save_shapes
                                                         checks to features/receipt_sites.json
Options: --plan-dir DIR, --crossings FILE (defaults in features/config.json).
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from twin_api.grid import read_grid
    from twin_api.paths import REPO_ROOT
else:
    from ..grid import read_grid
    from ..paths import REPO_ROOT

CONFIG = REPO_ROOT / "features" / "config.json"
OUT_DIR = REPO_ROOT / "features"
FRAGMENT = REPO_ROOT / "data" / "numbers.d" / "features.json"
CALLLOG = REPO_ROOT / "data" / "calllog.jsonl"
SCRIPT = "backend/twin_api/features/build.py"
COMMAND = "python3 -I backend/twin_api/features/build.py"
COUNTED = ("flood_river", "flood_coast", "liquefaction", "landslide", "wildfire")
LAT0 = 39.47
KX = 111320.0 * math.cos(math.radians(LAT0))
KY = 110574.0


# ---------------------------------------------------------------- helpers

def rel(path: Path) -> str:
    """Path relative to the repo root, or the absolute path for an input outside the repo."""
    try:
        return str(path.resolve().relative_to(REPO_ROOT.resolve()))
    except ValueError:
        return str(path.resolve())


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_json(path: Path):
    return json.loads(path.read_text())


def write_json(path: Path, obj, indent=1) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=indent, ensure_ascii=False) + "\n")


def r6(v: float) -> float:
    return round(v, 6)


def xy(lon: float, lat: float) -> tuple[float, float]:
    """Local metres, equirectangular around Valencia (error under 0.5 % within the city)."""
    return ((lon + 0.376) * KX, (lat - LAT0) * KY)


def dist_point_seg(p, a, b) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    ll = dx * dx + dy * dy
    t = 0.0 if ll == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / ll))
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


def point_in_ring(pt, ring) -> bool:
    x, y = pt
    inside = False
    n = len(ring)
    for i in range(n):
        x1, y1 = ring[i]
        x2, y2 = ring[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            xc = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if xc > x:
                inside = not inside
    return inside


def point_in_multipolygon(pt, mp) -> bool:
    for poly in mp:
        if point_in_ring(pt, poly[0]) and not any(point_in_ring(pt, h) for h in poly[1:]):
            return True
    return False


def seg_intersection(p1, p2, q1, q2):
    d = (p2[0] - p1[0]) * (q2[1] - q1[1]) - (p2[1] - p1[1]) * (q2[0] - q1[0])
    if d == 0:
        return None
    t = ((q1[0] - p1[0]) * (q2[1] - q1[1]) - (q1[1] - p1[1]) * (q2[0] - q1[0])) / d
    u = ((q1[0] - p1[0]) * (p2[1] - p1[1]) - (q1[1] - p1[1]) * (p2[0] - p1[0])) / d
    if 0 <= t <= 1 and 0 <= u <= 1:
        return (p1[0] + t * (p2[0] - p1[0]), p1[1] + t * (p2[1] - p1[1]))
    return None


class Cells:
    """The plan's 100 m cells (plan/cells.csv) on the export_grid raster."""

    def __init__(self, plan_dir: Path, grid_meta: dict):
        self.rows = list(csv.DictReader((plan_dir / "cells.csv").open()))
        self.by_xy = {(int(c["x"]), int(c["y"])): c for c in self.rows}
        self.px = grid_meta["pixel_deg"]
        self.west = grid_meta["west"]
        self.north = grid_meta["north"]
        self.width = grid_meta["width"]

    def key(self, c) -> str:
        return "+".join(h for h in COUNTED if c[h] == "1")

    def safe(self, c) -> bool:
        return all(c[h] == "0" for h in COUNTED)

    def inside(self, c) -> bool:
        return c["inside_share"] in ("", "1", "1.0")

    def interior(self, c) -> bool:
        """Inside the city with all eight neighbour cells inside too: one cell of distance from the boundary."""
        x, y = int(c["x"]), int(c["y"])
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                n = self.by_xy.get((x + dx, y + dy))
                if n is None or not self.inside(n):
                    return False
        return True

    def area_m2(self, c) -> float:
        return float(c["area_ha"]) * 1e4

    def centre(self, c) -> tuple[float, float]:
        return (float(c["lon"]), float(c["lat"]))

    def at(self, lon: float, lat: float):
        return self.by_xy.get((int((lon - self.west) / self.px), int((self.north - lat) / self.px)))

    def corner(self, i: int, j: int) -> list[float]:
        return [r6(self.west + i * self.px), r6(self.north - j * self.px)]


def trace(cells: Cells, members: set) -> list:
    """Outline of a set of grid cells as GeoJSON MultiPolygon coordinates.

    Exterior rings run counter-clockwise, holes clockwise. Cells that touch only
    at a corner become separate polygons.
    """
    edges = {}
    for (x, y) in members:
        if (x, y + 1) not in members:
            edges.setdefault((x, y + 1), []).append((x + 1, y + 1))
        if (x + 1, y) not in members:
            edges.setdefault((x + 1, y + 1), []).append((x + 1, y))
        if (x, y - 1) not in members:
            edges.setdefault((x + 1, y), []).append((x, y))
        if (x - 1, y) not in members:
            edges.setdefault((x, y), []).append((x, y + 1))
    rings = []
    while edges:
        start = next(iter(edges))
        ring = [start]
        prev, cur = start, edges[start].pop()
        if not edges[start]:
            del edges[start]
        while cur != start:
            ring.append(cur)
            outs = edges[cur]
            if len(outs) == 1:
                nxt = outs.pop()
            else:
                d = (cur[0] - prev[0], cur[1] - prev[1])
                left = (d[1], -d[0])
                nxt = next((o for o in outs if (o[0] - cur[0], o[1] - cur[1]) == left), outs[0])
                outs.remove(nxt)
            if not outs:
                del edges[cur]
            prev, cur = cur, nxt
        # a hole ring touches itself where two hole cells meet at a corner: split it there
        for loop in split_loops(ring):
            simple = []
            n = len(loop)
            for k in range(n):
                a, b, c = loop[k - 1], loop[k], loop[(k + 1) % n]
                cross = (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])
                if cross != 0:
                    simple.append(b)
            if len(simple) >= 4:
                rings.append(simple)

    def signed(ring):  # in index space j points down: positive here means clockwise on the map
        s = 0
        for k in range(len(ring)):
            x1, y1 = ring[k]
            x2, y2 = ring[(k + 1) % len(ring)]
            s += x1 * y2 - x2 * y1
        return s / 2

    outer = [r for r in rings if signed(r) < 0]
    holes = [r for r in rings if signed(r) > 0]
    polys = [[r] for r in outer]
    for h in holes:
        a, b = h[0], h[1]
        d = (b[0] - a[0], b[1] - a[1])
        probe = ((a[0] + b[0]) / 2 - 0.01 * d[1], (a[1] + b[1]) / 2 + 0.01 * d[0])
        host = [p for p in polys if point_in_ring(probe, p[0])]
        host.sort(key=lambda p: abs(signed(p[0])))
        (host[0] if host else polys[0]).append(h)
    out = []
    for p in polys:
        coords = []
        for ring in p:
            pts = [cells.corner(i, j) for (i, j) in ring]
            pts.append(pts[0])
            coords.append(pts)
        out.append(coords)
    return out


def split_loops(ring: list) -> list[list]:
    """Split a closed vertex loop that visits a vertex twice into simple loops."""
    out, stack = [], [ring]
    while stack:
        r = stack.pop()
        seen, dup = {}, None
        for i, v in enumerate(r):
            if v in seen:
                dup = (seen[v], i)
                break
            seen[v] = i
        if dup is None:
            out.append(r)
            continue
        i, j = dup
        stack.append(r[i:j])
        stack.append(r[:i] + r[j:])
    return out


def components(members: set) -> list[set]:
    left, comps = set(members), []
    while left:
        seed = left.pop()
        comp, stack = {seed}, [seed]
        while stack:
            x, y = stack.pop()
            for n in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if n in left:
                    left.remove(n)
                    comp.add(n)
                    stack.append(n)
        comps.append(comp)
    comps.sort(key=lambda c: (-len(c), min(c)))
    return comps


def vertex_count(mp) -> int:
    return sum(len(ring) for poly in mp for ring in poly)


# ---------------------------------------------------------------- receipts

class Receipts:
    """read_sites answers in the call log, indexed by site id (the latest call wins)."""

    def __init__(self, path: Path):
        self.sites, self.args = {}, {}
        self.data_version = None
        if not path.exists():
            return
        rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
        rows.sort(key=lambda r: r.get("ts_utc") or "")
        for r in rows:
            if r.get("tool") != "read_sites" or r.get("status") != "finished":
                continue
            resp = r.get("response") or {}
            payload = resp.get("payload") or {}
            inline = {}
            for s in (r.get("args") or {}).get("sites") or []:
                inline[str(s.get("id"))] = s.get("geometry")
            for s in payload.get("sites") or []:
                sid = str(s.get("id"))
                self.sites[sid] = {"call_id": r["call_id"], "site": s,
                                   "geometry": inline.get(sid),
                                   "sites_ref": (r.get("args") or {}).get("sites_ref"),
                                   "layers": (r.get("args") or {}).get("layers")}
                self.data_version = r.get("data_version") or self.data_version

    def get(self, sid: str, geometry=None):
        rec = self.sites.get(sid)
        if rec is None:
            return None
        if geometry is not None and rec["geometry"] is not None:
            if json.dumps(round_geom(rec["geometry"])) != json.dumps(round_geom(geometry)):
                return None
        return rec


def round_geom(g):
    def rnd(c):
        if isinstance(c, (int, float)):
            return round(c, 6)
        return [rnd(x) for x in c]
    return {"type": g["type"], "coordinates": rnd(g["coordinates"])}


def value(rec, layer, field="value"):
    if rec is None:
        return None
    v = (rec["site"].get("values") or {}).get(layer) or {}
    return v.get(field)


def zone_shares(rec) -> dict:
    if rec is None:
        return {}
    ex = rec["site"].get("exposure") or {}
    return {h: (ex.get(h) or {}).get("zone_share") for h in COUNTED}


def receipt_fields(rec, sid) -> dict:
    return {"receipt": rec["call_id"] if rec else None, "receipt_site": sid,
            "verified": rec is not None}


# ---------------------------------------------------------------- inputs

class Inputs:
    def __init__(self, cfg: dict, plan_dir: Path, crossings: Path):
        self.cfg = cfg
        g = cfg["grids"]
        names, bands, meta = read_grid(str(REPO_ROOT / g["rp500_100m"]["path"]))
        self.g500 = dict(zip(names, bands))
        self.meta100 = meta
        names, bands, meta2 = read_grid(str(REPO_ROOT / g["rp10_rp100_100m"]["path"]))
        assert (meta2["width"], meta2["height"], round(meta2["west"], 9), round(meta2["north"], 9)) == \
               (meta["width"], meta["height"], round(meta["west"], 9), round(meta["north"], 9)), "grids not aligned"
        self.g10 = dict(zip(names, bands))
        names, bands, meta50 = read_grid(str(REPO_ROOT / g["zones_50m"]["path"]))
        self.g50 = dict(zip(names, bands))
        self.meta50 = meta50
        self.plan_dir = plan_dir
        self.cells = Cells(plan_dir, meta)
        self.crossings_path = crossings
        self.crossings = load_json(crossings) if crossings.exists() else None
        self.railways = load_json(REPO_ROOT / cfg["railways"]["path"])
        self.substations = load_json(REPO_ROOT / cfg["substations"]["path"])
        self.waterways = load_json(REPO_ROOT / cfg["waterways"]["path"])
        self.uses = load_json(REPO_ROOT / cfg["flood_park"]["use_from"]) if (REPO_ROOT / cfg["flood_park"]["use_from"]).exists() else {}
        self.boundary = self._boundary(cfg["boundary"]["find_place_call_id"])
        self.receipts = Receipts(CALLLOG)
        self.files = {}
        for label, path in [("plan_cells", plan_dir / "cells.csv"), ("crossings", crossings),
                            ("grid_rp500_100m", REPO_ROOT / g["rp500_100m"]["path"]),
                            ("grid_rp10_rp100_100m", REPO_ROOT / g["rp10_rp100_100m"]["path"]),
                            ("grid_zones_50m", REPO_ROOT / g["zones_50m"]["path"]),
                            ("railways", REPO_ROOT / cfg["railways"]["path"]),
                            ("substations", REPO_ROOT / cfg["substations"]["path"]),
                            ("waterways", REPO_ROOT / cfg["waterways"]["path"])]:
            if path.exists():
                self.files[label] = {"path": rel(path), "sha256": sha256(path)}

    def _boundary(self, call_id: str):
        for line in CALLLOG.read_text().splitlines():
            if call_id in line:
                r = json.loads(line)
                if r.get("call_id") == call_id:
                    return r["response"]["payload"]["candidates"][0]["preview"]["coordinates"]
        raise SystemExit(f"boundary call {call_id} not in the call log")

    def depth(self, band: str, c) -> float:
        src = self.g500 if band == "flood_river" else self.g10
        v = src[band][int(c["y"]) * self.cells.width + int(c["x"])]
        return 0.0 if v is None or math.isnan(v) else float(v)

    def safe_50m(self, c) -> bool:
        """All 50 m cells whose centre lies in the 100 m cell have flood_coast and flood_river:in_zone at 0."""
        lon, lat = self.cells.centre(c)
        half = self.cells.px / 2
        m = self.meta50
        x0 = int((lon - half - m["west"]) / m["pixel_deg"])
        x1 = int((lon + half - m["west"]) / m["pixel_deg"])
        y0 = int((m["north"] - (lat + half)) / m["pixel_deg"])
        y1 = int((m["north"] - (lat - half)) / m["pixel_deg"])
        for y in range(max(0, y0), min(m["height"], y1 + 1)):
            for x in range(max(0, x0), min(m["width"], x1 + 1)):
                clon = m["west"] + (x + 0.5) * m["pixel_deg"]
                clat = m["north"] - (y + 0.5) * m["pixel_deg"]
                if abs(clon - lon) > half or abs(clat - lat) > half:
                    continue
                for b in ("flood_coast", "flood_river:in_zone"):
                    v = self.g50[b][y * m["width"] + x]
                    if v is not None and not math.isnan(v) and v > 0:
                        return False
        return True


# ---------------------------------------------------------------- features

def flood_park(inp: Inputs) -> tuple[list, dict]:
    cfg = inp.cfg["flood_park"]
    cells = inp.cells
    use = ((inp.uses.get("uses") or {}).get(cfg["hazard_key"]) or {}).get("new_use")
    stages = {1: set(), 2: set(), 3: set()}
    stats = {s: {"cells": 0, "area_m2": 0.0, "water_rp500_m3": 0.0, "d10": 0.0, "d100": 0.0, "d500": 0.0}
             for s in stages}
    skipped_edge, suspect = 0, 0
    for c in cells.rows:
        if c["freed"] != "1" or cells.key(c) != cfg["hazard_key"]:
            continue
        if not cells.interior(c):
            skipped_edge += 1
            continue
        d10, d100, d500 = (inp.depth("flood_river_rp10", c), inp.depth("flood_river_rp100", c),
                           inp.depth("flood_river", c))
        if d500 > cfg["suspect_depth_m"]:
            suspect += 1
            d500 = 0.0
        s = 1 if d10 > 0 else 2 if d100 > 0 else 3
        stages[s].add((int(c["x"]), int(c["y"])))
        a = cells.area_m2(c)
        st = stats[s]
        st["cells"] += 1
        st["area_m2"] += a
        st["water_rp500_m3"] += d500 * a
        st["d10"] += d10 * a
        st["d100"] += d100 * a
        st["d500"] += d500 * a
    feats = []
    titles = {1: "Flood park, stage 1: wet in the 1-in-10-year flood",
              2: "Flood park, stage 2: wet from the 1-in-100-year flood",
              3: "Flood park, stage 3: wet only in the 1-in-500-year flood"}
    texts = {1: "Meadows and trees that tolerate frequent flooding. The stage has no homes and no buildings.",
             2: "Park lawns and paths that flood about once a century in the toolkit's river model.",
             3: "Event lawns and sports fields that only the 1-in-500-year flood reaches."}
    for s in (1, 2, 3):
        st = stats[s]
        a = st["area_m2"] or 1.0
        geom = {"type": "MultiPolygon", "coordinates": trace(cells, stages[s])}
        sid = f"FP-S{s}"
        rec = inp.receipts.get(sid)
        if rec is not None:
            area_tk = rec["site"].get("area_m2") or 0
            if abs(area_tk - st["area_m2"]) > 0.03 * st["area_m2"]:
                rec = None
        props = {
            "id": sid, "feature": "flood_park", "system": "feature", "kind": f"park_stage_{s}",
            "title": titles[s], "text": texts[s],
            "why_here": ("Land the housing plan frees in the river zone, with the hazard key flood_river, "
                         "at least one cell away from the city boundary. "
                         f"The stage follows the toolkit's river flood depth: stage {s} cells are "
                         + {1: "under water already in the 1-in-10-year flood.",
                            2: "dry in the 1-in-10-year flood and under water in the 1-in-100-year flood.",
                            3: "dry in the 1-in-100-year flood and under water in the 1-in-500-year flood."}[s]),
            "use": use,
            "cells": st["cells"],
            "area_m2": round(st["area_m2"]),
            "water_rp500_m3": round(st["water_rp500_m3"]),
            "mean_depth_rp10_m": round(st["d10"] / a, 2),
            "mean_depth_rp100_m": round(st["d100"] / a, 2),
            "mean_depth_rp500_m": round(st["d500"] / a, 2),
            "residents": 0,
            "numbers": [f"valencia.features.flood_park_stage{s}.area_km2",
                        f"valencia.features.flood_park_stage{s}.water_rp500_m3"],
            "call_ids": [inp.cfg["grids"]["rp500_100m"]["call_id"], inp.cfg["grids"]["rp10_rp100_100m"]["call_id"]],
        }
        props.update(receipt_fields(rec, sid))
        if rec:
            props["receipt_area_m2"] = round(rec["site"].get("area_m2"))
            props["receipt_mean_depth_rp500_m"] = value(rec, "flood_river", "mean")
            props["receipt_zone_share_flood_river"] = zone_shares(rec).get("flood_river")
        feats.append({"type": "Feature", "geometry": geom, "properties": props})
    ob_summary = None
    ob = cfg.get("old_bed")
    if ob and (REPO_ROOT / ob["path"]).exists():
        src = load_json(REPO_ROOT / ob["path"])["features"][0]
        g = src["geometry"]
        mp = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        rec = inp.receipts.get(ob["receipt_site"])
        if rec is not None and rec["call_id"] != ob["receipt"]:
            rec = None
        m = inp.meta50
        xs = [pt[0] for poly in mp for ring in poly for pt in ring]
        ys = [pt[1] for poly in mp for ring in poly for pt in ring]
        total, inside = 0, {1: 0, 2: 0, 3: 0}
        for j in range(int((m["north"] - max(ys)) / m["pixel_deg"]) - 1, int((m["north"] - min(ys)) / m["pixel_deg"]) + 2):
            for i in range(int((min(xs) - m["west"]) / m["pixel_deg"]) - 1, int((max(xs) - m["west"]) / m["pixel_deg"]) + 2):
                c = (m["west"] + (i + 0.5) * m["pixel_deg"], m["north"] - (j + 0.5) * m["pixel_deg"])
                if not point_in_multipolygon(c, mp):
                    continue
                total += 1
                cell = cells.at(*c)
                if cell is not None:
                    key = (int(cell["x"]), int(cell["y"]))
                    for st in (1, 2, 3):
                        if key in stages[st]:
                            inside[st] += 1
        area = rec["site"].get("area_m2") if rec else src["properties"].get("area_m2")
        mean = value(rec, "flood_river", "mean") if rec else src["properties"].get("depth_mean_m")
        n_in = sum(inside.values())
        ob_summary = {"cells_50m": total, "cells_50m_in_stage": {str(k): v for k, v in inside.items()},
                      "inside_park_share": round(n_in / total, 3) if total else None,
                      "area_m2": round(area) if area else None, "mean_depth_rp500_m": round(mean, 2) if mean else None}
        props = {
            "id": "FP-OB", "feature": "flood_park", "system": "feature", "kind": "park_old_riverbed",
            "title": "Flood park: the old Turia bed",
            "text": ("The old riverbed of the Turia, a park today, stays open as a floodway. In the toolkit's river model it carries "
                     f"the 1-in-500-year flood, {round(mean, 2)} m deep on average. It is part of stages 1 to 3 of the flood park and has no homes."),
            "why_here": ("River-zone cells (50 m) with a 1-in-500-year depth of 2 m or more, more than 500 m from the Turia channel, "
                         "connected to the crossings of the old riverbed. The network model built and checked this part "
                         f"(shapes ref {ob['shapes_ref']}). {n_in} of its {total} cells lie in stages 1 to 3, so it is not added to their area."),
            "area_m2": round(area) if area else None,
            "mean_depth_rp500_m": round(mean, 2) if mean else None,
            "water_rp500_m3": round(area * mean) if area and mean else None,
            "residents": 0,
            "part_of": [f"FP-S{k}" for k, v in inside.items() if v],
            "inside_park_share": ob_summary["inside_park_share"],
            "numbers": ["valencia.features.flood_park_old_bed.area_km2", "valencia.features.flood_park_old_bed.water_rp500_m3"],
            "call_ids": [ob["save_shapes"]],
            "source_file": ob["path"], "built_by": "network model (branch netzmodell)",
        }
        props.update(receipt_fields(rec, ob["receipt_site"]))
        feats.append({"type": "Feature", "geometry": g, "properties": props})
    summary = {
        "old_bed": ob_summary,
        "hazard_key": cfg["hazard_key"], "use": use,
        "stages": {str(s): {k: (round(v, 2) if isinstance(v, float) else v) for k, v in stats[s].items()} for s in stats},
        "area_m2": round(sum(st["area_m2"] for st in stats.values())),
        "water_rp500_m3": round(sum(st["water_rp500_m3"] for st in stats.values())),
        "edge_cells_left_out": skipped_edge, "suspect_depth_cells": suspect,
        "vertices": {f"FP-S{s}": vertex_count(f["geometry"]["coordinates"]) for s, f in zip((1, 2, 3), feats[:3])},
    }
    return feats, summary


def bridges(inp: Inputs) -> tuple[list, dict]:
    cfg = inp.cfg["bridges"]
    fb = cfg["freeboard_m"]
    if inp.crossings is None:
        return [], {"missing": rel(inp.crossings_path)}
    feats, rows = [], []
    for f in inp.crossings["features"]:
        p = f["properties"]
        if p.get("kind") not in cfg["kinds"]:
            continue
        anchor = p.get("anchor")
        if not anchor:
            continue
        sid = f"BR-{p['id']}"
        point = {"type": "Point", "coordinates": [r6(anchor[0]), r6(anchor[1])]}
        rec = inp.receipts.get(sid, point)
        ground, depth = value(rec, "elevation"), value(rec, "flood_river")
        if rec is not None and ground is not None and depth is not None:
            level, level_src = ground + depth, "read_sites at the anchor: elevation plus flood_river"
        else:
            ground, depth = p.get("ground_m"), p.get("depth_max_m")
            level, level_src = p.get("flood_level_m"), "network model: " + str(p.get("level_source"))
            rec = None
        if level is None:
            continue
        depth_anchor, suspect, suspect_rec = depth, None, None
        if rec is not None and p.get("receipt") and p.get("receipt_site"):
            srec = inp.receipts.get(p["receipt_site"])
            if srec is not None and srec["call_id"] == p["receipt"]:
                sus = [v for v in (value(srec, "flood_river", "suspect") or []) if isinstance(v, (int, float))]
                if sus:
                    suspect, suspect_rec = max(sus), srec
        if suspect is not None and suspect > depth:
            depth = suspect
            level = ground + depth
            level_src = ("read_sites: elevation at the anchor plus the deepest flood_river value on the crossing, "
                         "which read_sites lists as suspect")
        coast_rec = inp.receipts.get(f"{sid}-COAST", point) if "flood_coast" in (p.get("hazards") or []) else None
        tide, sea = value(coast_rec, "storm_tide_rp1000"), value(coast_rec, "sea_level_2100")
        coast_level = round(tide + sea, 3) if tide is not None and sea is not None else None
        governing = "coast" if coast_level is not None and coast_level > level else "river"
        if governing == "coast":
            level, level_src = coast_level, "read_sites at the anchor: storm_tide_rp1000 plus sea_level_2100"
        soffit = round(level + fb, 2)
        num = p["id"].lower()
        props = {
            "id": sid, "feature": "bridges", "system": "feature", "kind": "bridge",
            "crossing": p["id"], "crossing_kind": p.get("kind"), "name": p.get("name") or None,
            "title": f"Bridge {p['id']}" + (f": {p['name']}" if p.get("name") else ""),
            "text": (f"The bridge spans the {round(p.get('zone_length_m') or 0)} m of river zone without piers in the flow. "
                     f"Its soffit lies at {soffit} m, {fb} m above the 1-in-500-year water level of {round(level, 2)} m."
                     + (f" read_sites lists the deepest value on this crossing, {round(suspect, 2)} m, as suspect (over 10 m) "
                        "and leaves it out of its statistics; the bridge is designed for it anyway." if suspect_rec else "")),
            "why_here": (f"Crossing {p['id']} of the network model links parts of the city that the river zone separates. "
                         f"It carries {round(100 * (p.get('trips_share') or 0), 1)} % of the resident-weighted trips. "
                         "The water level is the ground plus the 1-in-500-year flood depth at the deepest point of the crossing."),
            "span_m": round(p.get("zone_length_m") or 0),
            "length_m": round(p.get("length_m") or 0),
            "ground_m": ground, "depth_rp500_m": depth, "depth_anchor_m": depth_anchor,
            "depth_suspect_max_m": round(suspect, 3) if suspect_rec else None,
            "suspect_receipt": suspect_rec["call_id"] if suspect_rec else None,
            "suspect_site": p.get("receipt_site") if suspect_rec else None,
            "water_level_rp500_m": round(level, 2), "freeboard_m": fb,
            "soffit_level_m": soffit, "clearance_above_ground_m": round(soffit - ground, 2) if ground is not None else None,
            "level_source": level_src,
            "coastal_level_m": coast_level, "governing_flood": governing,
            "coast_receipt": coast_rec["call_id"] if coast_rec else None,
            "trips_share": p.get("trips_share"),
            "numbers": [f"valencia.features.bridge_{num}.water_level_m", f"valencia.features.bridge_{num}.soffit_level_m"],
            "call_ids": sorted({c for c in [p.get("receipt"), p.get("receipt_anchor")] if c}),
            "anchor": point["coordinates"],
        }
        props.update(receipt_fields(rec, sid))
        feats.append({"type": "Feature", "geometry": f["geometry"], "properties": props})
        rows.append((p["id"], soffit))
    return feats, {"count": len(feats), "freeboard_m": fb, "source_file": rel(inp.crossings_path),
                   "old_riverbed": sum(1 for f in feats if f["properties"]["crossing_kind"] == "old_riverbed"),
                   "suspect_depth_used": [f["properties"]["crossing"] for f in feats if f["properties"]["suspect_receipt"]],
                   "verified": sum(1 for f in feats if f["properties"]["verified"])}


def rail_segments(inp: Inputs, classes) -> list:
    segs = []
    for f in inp.railways["features"]:
        if f["properties"].get("class") not in classes:
            continue
        g = f["geometry"]
        lines = [g["coordinates"]] if g["type"] == "LineString" else g["coordinates"]
        for line in lines:
            for a, b in zip(line, line[1:]):
                segs.append((xy(*a[:2]), xy(*b[:2])))
    return segs


class ZoneIndex:
    def __init__(self, pts):
        self.g = defaultdict(list)
        for p in pts:
            self.g[(int(p[0] // 500), int(p[1] // 500))].append(p)

    def dist(self, p, reach=4) -> float:
        best = 1e12
        gx, gy = int(p[0] // 500), int(p[1] // 500)
        for i in range(gx - reach, gx + reach + 1):
            for j in range(gy - reach, gy + reach + 1):
                for q in self.g.get((i, j), ()):
                    d = math.hypot(p[0] - q[0], p[1] - q[1])
                    if d < best:
                        best = d
        return best


def metro(inp: Inputs) -> tuple[list, dict]:
    cfg = inp.cfg["metro"]
    cells = inp.cells
    lines = rail_segments(inp, set(cfg["line_classes"]))
    water = ZoneIndex([xy(*cells.centre(c)) for c in cells.rows if c["flood_river"] == "1" or c["flood_coast"] == "1"])
    river = ZoneIndex([xy(*cells.centre(c)) for c in cells.rows if c["flood_river"] == "1"])
    subs = []
    for f in inp.substations["features"]:
        lon, lat = f["geometry"]["coordinates"][:2]
        p = xy(lon, lat)
        subs.append({"name": f["properties"].get("name"), "lonlat": [lon, lat], "p": p, "zone_m": water.dist(p)})
    safe_subs = [s for s in subs if s["zone_m"] >= cfg["substation_zone_margin_m"]]
    cands = []
    for c in cells.rows:
        if not cells.safe(c) or not cells.inside(c) or float(c["builtup_share"] or 0) < cfg["min_builtup_share"]:
            continue
        p = xy(*cells.centre(c))
        dz = water.dist(p)
        if dz < cfg["zone_margin_m"]:
            continue
        dl = min(dist_point_seg(p, a, b) for a, b in lines)
        if dl > cfg["max_to_line_m"]:
            continue
        ds, sub = min(((math.hypot(p[0] - s["p"][0], p[1] - s["p"][1]), s) for s in safe_subs), key=lambda t: t[0])
        if ds > cfg["max_to_substation_m"] or not inp.safe_50m(c):
            continue
        cands.append({"cell": c, "zone_m": dz, "line_m": dl, "sub_m": ds, "sub": sub})
    cands.sort(key=lambda t: (-t["zone_m"], t["line_m"]))
    feats = []
    best = cands[0] if cands else None
    if best:
        c = best["cell"]
        lon, lat = cells.centre(c)
        sid = "MC-01"
        point = {"type": "Point", "coordinates": [r6(lon), r6(lat)]}
        rec = inp.receipts.get(sid, point)
        zs = zone_shares(rec)
        ok = rec is not None and all(v == 0 for v in zs.values())
        props = {
            "id": sid, "feature": "metro_control", "system": "feature", "kind": "control_centre",
            "title": "Second metro control centre on safe ground",
            "text": ("A second control room for Metrovalencia, run in parallel with Valencia Sud. "
                     "It sits outside every counted hazard zone, next to a metro line and close to a substation that is outside the zones too."),
            "why_here": (f"Of {len(cands)} safe built cells within {cfg['max_to_line_m']} m of a metro or tram line and "
                         f"{cfg['max_to_substation_m']} m of a substation outside the zones, this cell lies farthest from the river and coastal zones: "
                         f"{round(best['zone_m'])} m. Nearest substation: {best['sub']['name'] or 'unnamed'}."),
            "distance_to_water_zone_m": round(best["zone_m"]),
            "distance_to_metro_line_m": round(best["line_m"]),
            "distance_to_substation_m": round(best["sub_m"]),
            "substation": best["sub"]["name"],
            "candidates": len(cands),
            "receipt_distance_to_railways_m": round(1000 * value(rec, "distance_to:railways", "km")) if rec else None,
            "receipt_distance_to_substations_m": round(1000 * value(rec, "distance_to:substations", "km")) if rec else None,
            "receipt_elevation_m": value(rec, "elevation"),
            "zone_shares": zs,
            "numbers": ["valencia.features.metro_control.distance_to_water_zone_m",
                        "valencia.features.metro_control.distance_to_railways_m",
                        "valencia.features.metro_control.distance_to_substations_m"],
            "call_ids": [inp.cfg["railways"]["call_id"], inp.cfg["substations"]["call_id"],
                         inp.cfg["grids"]["rp500_100m"]["call_id"], inp.cfg["grids"]["zones_50m"]["call_id"]],
        }
        props.update(receipt_fields(rec, sid))
        props["verified"] = ok
        feats.append({"type": "Feature", "geometry": point, "properties": props})
    for ref, kind, title in ((cfg["today"], "control_centre_2024", "Metro control centre at Valencia Sud, flooded in October 2024"),
                             (cfg["interim"], "control_centre_interim", "Interim metro control centre at Machado since November 2024")):
        point = {"type": "Point", "coordinates": [r6(ref["lonlat"][0]), r6(ref["lonlat"][1])]}
        rec = inp.receipts.get(ref["id"], point)
        zs = zone_shares(rec)
        props = {
            "id": ref["id"], "feature": "metro_control", "system": "feature", "kind": kind,
            "title": title,
            "text": ("This is a reference point. read_sites finds this site outside every counted hazard zone of the toolkit. "
                     "The toolkit models river floods only for catchments of 500 km2 and more." if kind == "control_centre_2024"
                     else "This is a reference point. After the flood, FGV controlled the lines that still ran from the Machado workshops."),
            "why_here": "Location from the cited Wikipedia article; the event from the cited Valencia Plaza article.",
            "elevation_m": value(rec, "elevation"),
            "depth_rp500_m": value(rec, "flood_river"), "depth_rp100_m": value(rec, "flood_river_rp100"),
            "zone_shares": zs,
            "sources": [ref["coord_source"], ref["event_source"]] + ([ref["rebuild_source"]] if ref.get("rebuild_source") else []),
            "numbers": ["valencia.features.metro_valencia_sud.depth_rp500_m"] if kind == "control_centre_2024" else [],
            "call_ids": [],
        }
        props.update(receipt_fields(rec, ref["id"]))
        feats.append({"type": "Feature", "geometry": point, "properties": props})
    # flood gates at rail tunnel portals near the river zone
    tg = cfg["tunnel_gates"]
    ends = defaultdict(lambda: {"open": 0, "tunnel": 0, "classes": set()})
    for f in inp.railways["features"]:
        pr = f["properties"]
        if pr.get("class") not in tg["rail_classes"]:
            continue
        g = f["geometry"]
        for line in ([g["coordinates"]] if g["type"] == "LineString" else g["coordinates"]):
            for pt in (line[0], line[-1]):
                e = ends[(r6(pt[0]), r6(pt[1]))]
                e["tunnel" if pr.get("is_tunnel") else "open"] += 1
                e["classes"].add(pr.get("class"))
    portals = []
    for k, e in sorted(ends.items()):
        if e["open"] and e["tunnel"]:
            c = cells.at(*k)
            if c is None or not cells.inside(c):
                continue
            dz = river.dist(xy(*k))
            if dz <= tg["max_to_river_zone_m"]:
                portals.append({"lonlat": k, "river_zone_m": dz, "classes": sorted(e["classes"]),
                                "in_zone": c["flood_river"] == "1"})
    merged = []
    for pt in sorted(portals, key=lambda t: t["river_zone_m"]):
        p = xy(*pt["lonlat"])
        if any(math.hypot(p[0] - q[0], p[1] - q[1]) < tg["merge_m"] for q in (xy(*m["lonlat"]) for m in merged)):
            continue
        merged.append(pt)
    merged.sort(key=lambda t: (t["lonlat"][0], t["lonlat"][1]))
    for i, pt in enumerate(merged, 1):
        sid = f"TG-{i:02d}"
        point = {"type": "Point", "coordinates": [pt["lonlat"][0], pt["lonlat"][1]]}
        rec = inp.receipts.get(sid, point)
        props = {
            "id": sid, "feature": "metro_control", "system": "feature", "kind": "tunnel_flood_gate",
            "title": "Flood gate at a rail tunnel portal",
            "text": "A gate closes the tunnel portal when the river gauges send a warning.",
            "why_here": (f"Rail tunnel portal ({', '.join(pt['classes'])}) "
                         + ("inside the river zone." if pt["in_zone"] else f"{round(pt['river_zone_m'])} m from the river zone.")),
            "distance_to_river_zone_m": round(pt["river_zone_m"]), "in_river_zone_cell": pt["in_zone"],
            "rail_classes": pt["classes"],
            "receipt_zone_share_flood_river": zone_shares(rec).get("flood_river"),
            "receipt_depth_rp500_m": value(rec, "flood_river"),
            "numbers": ["valencia.features.tunnel_gates.count"],
            "call_ids": [inp.cfg["railways"]["call_id"], inp.cfg["grids"]["rp500_100m"]["call_id"]],
        }
        props.update(receipt_fields(rec, sid))
        feats.append({"type": "Feature", "geometry": point, "properties": props})
    summary = {"candidates": len(cands), "best": {"lonlat": feats[0]["geometry"]["coordinates"], "zone_m": round(best["zone_m"]),
                                                 "line_m": round(best["line_m"]), "sub_m": round(best["sub_m"]),
                                                 "substation": best["sub"]["name"]} if best else None,
               "substations": [{"name": s["name"], "lonlat": s["lonlat"], "zone_m": round(s["zone_m"])} for s in subs],
               "tunnel_portals_near_river_zone": len(portals), "tunnel_gates": len(merged),
               "tunnel_gates_in_river_zone": sum(1 for f in feats if f["properties"]["kind"] == "tunnel_flood_gate"
                                                 and f["properties"].get("receipt_zone_share_flood_river") == 1)}
    return feats, summary


def early_warning(inp: Inputs, bridge_feats: list, park_feats: list, park_cells: dict) -> tuple[list, dict]:
    cfg = inp.cfg["early_warning"]
    cells = inp.cells
    rings = [ring for poly in inp.boundary for ring in poly]
    feats, gauges = [], []
    for f in inp.waterways["features"]:
        pr = f["properties"]
        if pr.get("class") not in cfg["gauge_waterway_classes"]:
            continue
        g = f["geometry"]
        for line in ([g["coordinates"]] if g["type"] == "LineString" else g["coordinates"]):
            for a, b in zip(line, line[1:]):
                ina = point_in_multipolygon(a[:2], inp.boundary)
                inb = point_in_multipolygon(b[:2], inp.boundary)
                if ina or not inb:
                    continue
                hits = [h for ring in rings for k in range(len(ring) - 1)
                        if (h := seg_intersection(a[:2], b[:2], ring[k], ring[k + 1])) is not None]
                if not hits:
                    continue
                hit = min(hits, key=lambda h: (h[0] - a[0]) ** 2 + (h[1] - a[1]) ** 2)
                # walk downstream from the entry to the first point on a cell wholly inside the city
                k0 = line.index(b)
                path = [hit] + [tuple(v[:2]) for v in line[k0:]]
                pt = None
                for p0, p1 in zip(path, path[1:]):
                    ll = math.hypot((p1[0] - p0[0]) * KX, (p1[1] - p0[1]) * KY)
                    for t in [i * 10.0 / ll for i in range(int(ll // 10) + 1)] if ll > 0 else [0.0]:
                        q = (p0[0] + (p1[0] - p0[0]) * t, p0[1] + (p1[1] - p0[1]) * t)
                        c = cells.at(*q)
                        along = math.hypot((q[0] - hit[0]) * KX, (q[1] - hit[1]) * KY)
                        if c is not None and cells.inside(c) and along >= cfg["gauge_min_from_entry_m"]:
                            pt = q
                            break
                    if pt:
                        break
                if pt is None:
                    continue
                gauges.append({"lonlat": (r6(pt[0]), r6(pt[1])), "name": pr.get("name"),
                               "from_entry_m": round(math.hypot((pt[0] - hit[0]) * KX, (pt[1] - hit[1]) * KY))})
    merged = []
    for gpt in gauges:
        p = xy(*gpt["lonlat"])
        if any(math.hypot(p[0] - q[0], p[1] - q[1]) < 200 for q in (xy(*m["lonlat"]) for m in merged)):
            continue
        merged.append(gpt)
    merged.sort(key=lambda t: t["lonlat"])
    for i, gpt in enumerate(merged, 1):
        sid = f"EW-G{i:02d}"
        point = {"type": "Point", "coordinates": list(gpt["lonlat"])}
        rec = inp.receipts.get(sid, point)
        props = {
            "id": sid, "feature": "early_warning", "system": "feature", "kind": "river_gauge",
            "title": "River gauge" + (f" on the {gpt['name']}" if gpt["name"] else ""),
            "text": "Measures the water level where the river enters the city and sends the warning to the sirens, the tunnel gates and the metro control centres.",
            "why_here": ("Where a mapped river (" + (gpt["name"] or "unnamed") + ") of the toolkit's waterways export enters the city: "
                         f"the first point along it at least {cfg['gauge_min_from_entry_m']} m from the boundary crossing on a cell wholly inside the city "
                         f"({gpt['from_entry_m']} m)."),
            "waterway": gpt["name"],
            "receipt_distance_to_waterways_m": round(1000 * value(rec, "distance_to:waterways", "km")) if rec and value(rec, "distance_to:waterways", "km") is not None else None,
            "receipt_depth_rp500_m": value(rec, "flood_river"),
            "receipt_zone_share_flood_river": zone_shares(rec).get("flood_river"),
            "numbers": ["valencia.features.early_warning.gauges_count"],
            "call_ids": [inp.cfg["waterways"]["call_id"], inp.cfg["boundary"]["find_place_call_id"]],
        }
        props.update(receipt_fields(rec, sid))
        feats.append({"type": "Feature", "geometry": point, "properties": props})
    # sirens at every bridge
    for bf in bridge_feats:
        bp = bf["properties"]
        sid = f"EW-S-{bp['crossing']}"
        point = {"type": "Point", "coordinates": bp["anchor"]}
        props = {
            "id": sid, "feature": "early_warning", "system": "feature", "kind": "siren_bridge",
            "title": f"Siren at bridge {bp['crossing']}",
            "text": "Sounds when a river gauge sends a warning, so that nobody stays on the low approaches or in the park below.",
            "why_here": f"Deepest point of crossing {bp['crossing']}, where the 1-in-500-year flood is {bp['depth_rp500_m']} m deep.",
            "depth_rp500_m": bp["depth_rp500_m"],
            "numbers": ["valencia.features.early_warning.sirens_count"],
            "call_ids": bp["call_ids"],
            "receipt": bp["receipt"], "receipt_site": bp["receipt_site"], "verified": bp["verified"],
        }
        feats.append({"type": "Feature", "geometry": point, "properties": props})
    # sirens in every larger part of the flood park
    allpark = set().union(*park_cells.values()) if park_cells else set()
    comps = [c for c in components(allpark) if len(c) >= cfg["park_siren_min_cells"]]
    inzone = inp.g500["flood_river:in_zone"]
    for i, comp in enumerate(comps, 1):
        cx = sum(x for x, _ in comp) / len(comp)
        cy = sum(y for _, y in comp) / len(comp)
        share = {t: (0.0 if math.isnan(inzone[t[1] * cells.width + t[0]]) else inzone[t[1] * cells.width + t[0]]) for t in comp}
        best_share = max(share.values())
        x, y = min((t for t in comp if share[t] >= min(1.0, best_share)),
                   key=lambda t: ((t[0] - cx) ** 2 + (t[1] - cy) ** 2, t))
        c = cells.by_xy[(x, y)]
        sid = f"EW-P{i:02d}"
        point = {"type": "Point", "coordinates": [r6(float(c["lon"])), r6(float(c["lat"]))]}
        rec = inp.receipts.get(sid, point)
        area = sum(cells.area_m2(cells.by_xy[t]) for t in comp)
        props = {
            "id": sid, "feature": "early_warning", "system": "feature", "kind": "siren_park",
            "title": "Siren in the flood park",
            "text": "Sounds when a river gauge sends a warning, so that park visitors leave the river zone in time.",
            "why_here": (f"Cell nearest the centre of a connected part of the flood park with {len(comp)} cells ({round(area / 1e4)} ha), "
                         "among the cells that lie wholly in the river zone."),
            "park_part_cells": len(comp), "park_part_area_m2": round(area),
            "receipt_depth_rp500_m": value(rec, "flood_river"), "receipt_depth_rp10_m": value(rec, "flood_river_rp10"),
            "numbers": ["valencia.features.early_warning.sirens_count"],
            "call_ids": [inp.cfg["grids"]["rp500_100m"]["call_id"], inp.cfg["grids"]["rp10_rp100_100m"]["call_id"]],
        }
        props.update(receipt_fields(rec, sid))
        feats.append({"type": "Feature", "geometry": point, "properties": props})
    summary = {"gauges": len(merged), "sirens": len(bridge_feats) + len(comps),
               "sirens_bridge": len(bridge_feats), "sirens_park": len(comps),
               "park_parts": len(components(allpark))}
    return feats, summary


# ---------------------------------------------------------------- register fragment

def numbers(inp: Inputs, park, bridges_f, metro_f, ew_f, summary) -> list:
    out = []
    rec_dv = None

    def add(entry):
        out.append(entry)

    def script(step, path, call_ids, inputs):
        return {"kind": "script", "script": SCRIPT, "command": COMMAND, "inputs": inputs,
                "call_ids": sorted(set(call_ids)), "step": step, "output": "features/meta.json", "path": path}

    g500 = inp.cfg["grids"]["rp500_100m"]
    g10 = inp.cfg["grids"]["rp10_rp100_100m"]
    grid_inputs = [g500["path"], g10["path"], rel(inp.plan_dir / "cells.csv")]
    stages_f = [f for f in park if f["properties"]["kind"].startswith("park_stage")]
    for f in stages_f:
        p = f["properties"]
        s = p["kind"][-1]
        if p["verified"]:
            add({"id": f"valencia.features.flood_park_stage{s}.area_km2", "unit": "km2",
                 "text": f"Area of stage {s} of the flood park, as read_sites measures the polygon.",
                 "source": {"kind": "toolkit", "tool": "read_sites", "call_id": p["receipt"],
                            "path": f"payload.sites[id={p['id']}].area_m2", "scale": 0.000001, "round": 3}})
            add({"id": f"valencia.features.flood_park_stage{s}.mean_depth_rp500_m", "unit": "m",
                 "text": f"Mean 1-in-500-year river flood depth over stage {s} of the flood park, from read_sites.",
                 "source": {"kind": "toolkit", "tool": "read_sites", "call_id": p["receipt"],
                            "path": f"payload.sites[id={p['id']}].values.flood_river.mean", "round": 3}})
            add({"id": f"valencia.features.flood_park_stage{s}.water_rp500_m3", "unit": "m3",
                 "text": f"Water that stage {s} of the flood park holds in the 1-in-500-year flood: mean depth times area, both from read_sites.",
                 "source": {"kind": "calc", "expr": "a * b * 1000000", "round": -3,
                            "inputs": {"a": f"valencia.features.flood_park_stage{s}.mean_depth_rp500_m",
                                       "b": f"valencia.features.flood_park_stage{s}.area_km2"}}})
        else:
            add({"id": f"valencia.features.flood_park_stage{s}.area_km2", "unit": "km2",
                 "text": f"Area of stage {s} of the flood park: freed river-zone cells of the plan in this flood stage.",
                 "source": script("Sum of plan cell areas (plan/cells.csv area_ha) of freed cells with hazard key flood_river, "
                                  "inside the city, by the stage that the toolkit's flood depths give.",
                                  f"flood_park.stages.{s}.area_m2", [g500["call_id"], g10["call_id"]], grid_inputs) | {"scale": 0.000001, "round": 2}})
            add({"id": f"valencia.features.flood_park_stage{s}.water_rp500_m3", "unit": "m3",
                 "text": f"Water that stage {s} of the flood park holds in the 1-in-500-year flood: cell depth times cell area, summed.",
                 "source": script("Sum over the stage's cells of the 1-in-500-year depth (export_grid band flood_river, cell mean, "
                                  "depths over 10 m left out) times the cell area.",
                                  f"flood_park.stages.{s}.water_rp500_m3", [g500["call_id"]], grid_inputs) | {"round": -3}})
    park_calls = {f["properties"]["receipt"] for f in stages_f}
    if stages_f and all(f["properties"]["verified"] for f in stages_f) and len(park_calls) == 1:
        cid = park_calls.pop()
        add({"id": "valencia.features.flood_park.area_km2", "unit": "km2",
             "text": "Area of the flood park on the river-zone land that the housing plan frees: the three stages as read_sites measures them.",
             "source": {"kind": "toolkit", "tool": "read_sites", "call_id": cid,
                        "path": "payload.sites|sum:area_m2", "scale": 0.000001, "round": 2}})
        add({"id": "valencia.features.flood_park.water_rp500_m3", "unit": "m3",
             "text": "Water that the whole flood park holds in the 1-in-500-year flood: area times mean depth of each stage from read_sites, summed.",
             "source": {"kind": "toolkit", "tool": "read_sites", "call_id": cid,
                        "path": "payload.sites|sumprod:area_m2*values.flood_river.mean", "round": -3}})
    for f in park:
        p = f["properties"]
        if p["kind"] != "park_old_riverbed" or not p["verified"]:
            continue
        site = f"payload.sites[id={p['receipt_site']}]"
        add({"id": "valencia.features.flood_park_old_bed.area_km2", "unit": "km2",
             "text": "Area of the old Turia bed within the flood park, as read_sites measures the polygon of the network model.",
             "source": {"kind": "toolkit", "tool": "read_sites", "call_id": p["receipt"],
                        "path": f"{site}.area_m2", "scale": 0.000001, "round": 2}})
        add({"id": "valencia.features.flood_park_old_bed.mean_depth_rp500_m", "unit": "m",
             "text": "Mean 1-in-500-year river flood depth over the old Turia bed, from read_sites.",
             "source": {"kind": "toolkit", "tool": "read_sites", "call_id": p["receipt"],
                        "path": f"{site}.values.flood_river.mean", "round": 2}})
        add({"id": "valencia.features.flood_park_old_bed.water_rp500_m3", "unit": "m3",
             "text": "Water on the old Turia bed in the 1-in-500-year flood: area times mean depth from read_sites. It is part of the flood park's total.",
             "source": {"kind": "toolkit", "tool": "read_sites", "call_id": p["receipt"],
                        "path": "payload.sites|sumprod:area_m2*values.flood_river.mean", "round": -3}})
        add({"id": "valencia.features.flood_park_old_bed.inside_park_share", "unit": "share",
             "value": summary["flood_park"]["old_bed"]["inside_park_share"],
             "text": "Share of the old Turia bed's 50 m cells that lie in stages 1 to 3 of the flood park.",
             "source": script("50 m cells of the network model's old-bed polygon whose centre falls in a 100 m cell of stages 1 to 3, "
                              "divided by all its 50 m cells.", "flood_park.old_bed.inside_park_share",
                              [p["receipt"], inp.cfg["grids"]["zones_50m"]["call_id"]],
                              [p["source_file"], rel(inp.plan_dir / "cells.csv")])})
    # bridges
    fbs = inp.cfg["bridges"]["freeboard_source"]
    if bridges_f:
        add({"id": "valencia.features.bridges.freeboard_m", "unit": "m", "value": inp.cfg["bridges"]["freeboard_m"],
             "text": "Freeboard between the design flood level and the bridge soffit, after Devon County Council's bridges guidance.",
             "source": {"kind": "external", "url": fbs["url"], "title": fbs["title"], "call_id": None,
                        "step": "600 mm as quoted; the features apply it to the 1-in-500-year water level."}})
        inside_repo = not Path(rel(inp.crossings_path)).is_absolute()
        add({"id": "valencia.features.bridges.count", "unit": "count", "value": len(bridges_f),
             "text": "River crossings of the network model that become bridges above the 1-in-500-year flood level.",
             "source": script("Crossings of kind old_riverbed, river_channel or river_shallow in network/crossings.geojson "
                              "(network model, branch netzmodell), each confirmed by a read_sites check at its deepest point.",
                              "bridges.count", [f["properties"]["receipt"] for f in bridges_f if f["properties"]["receipt"]],
                              [rel(inp.crossings_path)] if inside_repo else [])})
    if bridges_f:
        add({"id": "valencia.features.bridges.old_riverbed_count", "unit": "count",
             "value": summary["bridges"]["old_riverbed"],
             "text": "Bridges above the flood level that cross the old Turia bed.",
             "source": script("Bridges whose crossing has kind old_riverbed in network/crossings.geojson.",
                              "bridges.old_riverbed", [f["properties"]["receipt"] for f in bridges_f
                                                       if f["properties"]["crossing_kind"] == "old_riverbed" and f["properties"]["receipt"]], [])})
    for f in bridges_f:
        p = f["properties"]
        num = p["crossing"].lower()
        if not p["verified"]:
            continue
        base = f"payload.sites[id={p['id']}].values"
        add({"id": f"valencia.features.bridge_{num}.ground_m", "unit": "m",
             "text": f"Ground height (GLO-30 surface model) at the deepest point of crossing {p['crossing']}, from read_sites.",
             "source": {"kind": "toolkit", "tool": "read_sites", "call_id": p["receipt"], "path": f"{base}.elevation.value"}})
        add({"id": f"valencia.features.bridge_{num}.depth_rp500_m", "unit": "m",
             "text": f"1-in-500-year river flood depth at the anchor point of crossing {p['crossing']} (the deepest point the network model found), from read_sites.",
             "source": {"kind": "toolkit", "tool": "read_sites", "call_id": p["receipt"], "path": f"{base}.flood_river.value", "round": 2}})
        depth_id = f"valencia.features.bridge_{num}.depth_rp500_m"
        if p.get("suspect_receipt"):
            depth_id = f"valencia.features.bridge_{num}.depth_suspect_m"
            add({"id": depth_id, "unit": "m",
                 "text": (f"Deepest 1-in-500-year river flood depth on crossing {p['crossing']}, which read_sites lists as suspect "
                          "(over 10 m) and leaves out of its statistics; the bridge is designed for it."),
                 "source": {"kind": "toolkit", "tool": "read_sites", "call_id": p["suspect_receipt"],
                            "path": f"payload.sites[id={p['suspect_site']}].values.flood_river.suspect|max", "round": 2}})
        add({"id": f"valencia.features.bridge_{num}.water_level_m", "unit": "m",
             "text": f"1-in-500-year water level at crossing {p['crossing']}: ground at the anchor plus the flood depth the bridge is designed for.",
             "source": {"kind": "calc", "expr": "a + b", "round": 2, "inputs": {"a": f"valencia.features.bridge_{num}.ground_m",
                                                                                "b": depth_id}}})
        level_id = f"valencia.features.bridge_{num}.water_level_m"
        if p.get("coast_receipt"):
            cbase = f"payload.sites[id={p['id']}-COAST].values"
            add({"id": f"valencia.features.bridge_{num}.storm_tide_m", "unit": "m",
                 "text": f"1-in-1000-year storm tide at the nearest station to crossing {p['crossing']}, from read_sites.",
                 "source": {"kind": "toolkit", "tool": "read_sites", "call_id": p["coast_receipt"], "path": f"{cbase}.storm_tide_rp1000.value"}})
            add({"id": f"valencia.features.bridge_{num}.sea_level_rise_m", "unit": "m",
                 "text": f"Sea-level rise by 2100 (SSP5-8.5, 83rd percentile) at crossing {p['crossing']}, from read_sites.",
                 "source": {"kind": "toolkit", "tool": "read_sites", "call_id": p["coast_receipt"], "path": f"{cbase}.sea_level_2100.value"}})
            add({"id": f"valencia.features.bridge_{num}.coast_level_m", "unit": "m",
                 "text": f"Coastal flood level at crossing {p['crossing']}: storm tide plus sea-level rise, before the inland fall of 0.5 m per km.",
                 "source": {"kind": "calc", "expr": "a + b", "round": 3, "inputs": {"a": f"valencia.features.bridge_{num}.storm_tide_m",
                                                                                    "b": f"valencia.features.bridge_{num}.sea_level_rise_m"}}})
            if p.get("governing_flood") == "coast":
                level_id = f"valencia.features.bridge_{num}.coast_level_m"
        add({"id": f"valencia.features.bridge_{num}.soffit_level_m", "unit": "m",
             "text": f"Soffit of the bridge at crossing {p['crossing']}: the higher of the 1-in-500-year river level and the coastal level, plus the freeboard.",
             "source": {"kind": "calc", "expr": "a + b", "round": 2, "inputs": {"a": level_id,
                                                                                "b": "valencia.features.bridges.freeboard_m"}}})
    # metro
    for f in metro_f:
        p = f["properties"]
        if p["kind"] == "control_centre" and p["receipt"]:
            base = f"payload.sites[id={p['id']}].values"
            add({"id": "valencia.features.metro_control.distance_to_railways_m", "unit": "m",
                 "text": "Distance from the second metro control centre to the nearest railway, from read_sites.",
                 "source": {"kind": "toolkit", "tool": "read_sites", "call_id": p["receipt"],
                            "path": f'{base}["distance_to:railways"].km', "scale": 1000, "round": 0}})
            add({"id": "valencia.features.metro_control.distance_to_substations_m", "unit": "m",
                 "text": "Distance from the second metro control centre to the nearest substation, from read_sites.",
                 "source": {"kind": "toolkit", "tool": "read_sites", "call_id": p["receipt"],
                            "path": f'{base}["distance_to:substations"].km', "scale": 1000, "round": 0}})
            add({"id": "valencia.features.metro_control.flood_river_zone_share", "unit": "share",
                 "text": "Share of the second metro control centre in the river flood zone, from read_sites.",
                 "source": {"kind": "toolkit", "tool": "read_sites", "call_id": p["receipt"],
                            "path": f"payload.sites[id={p['id']}].exposure.flood_river.zone_share"}})
        if p["kind"] == "control_centre":
            add({"id": "valencia.features.metro_control.distance_to_water_zone_m", "unit": "m",
                 "value": p["distance_to_water_zone_m"],
                 "text": "Distance from the second metro control centre to the nearest 100 m cell in the river or coastal zone.",
                 "source": script("Distance from the site's cell centre to the nearest plan cell with flood_river or flood_coast set "
                                  "(plan/cells.csv, zone flags from export_grid).", "metro.best.zone_m",
                                  [g500["call_id"]], [rel(inp.plan_dir / "cells.csv")])})
        if p["kind"] == "control_centre_2024" and p["receipt"]:
            add({"id": "valencia.features.metro_valencia_sud.depth_rp500_m", "unit": "m",
                 "text": "1-in-500-year river flood depth in the toolkit at Valencia Sud, where the October 2024 flood destroyed the metro control room.",
                 "source": {"kind": "toolkit", "tool": "read_sites", "call_id": p["receipt"],
                            "path": f"payload.sites[id={p['id']}].values.flood_river.value"}})
    gates = [f for f in metro_f if f["properties"]["kind"] == "tunnel_flood_gate"]
    if gates:
        add({"id": "valencia.features.tunnel_gates.count", "unit": "count", "value": len(gates),
             "text": "Rail tunnel portals within 300 m of the river zone that get a flood gate.",
             "source": script("Tunnel portals are line ends where a tunnel and an open segment of the railways export meet; "
                              "portals within 300 m of a river-zone cell, merged within 50 m.", "metro.tunnel_gates",
                              [inp.cfg["railways"]["call_id"], g500["call_id"]], [inp.cfg["railways"]["path"], rel(inp.plan_dir / "cells.csv")])})
    if gates and all(f["properties"]["verified"] for f in gates):
        add({"id": "valencia.features.tunnel_gates.in_river_zone_count", "unit": "count",
             "value": summary["metro"]["tunnel_gates_in_river_zone"],
             "text": "Tunnel flood gates whose read_sites check puts them inside the river zone (zone share 1).",
             "source": script("Count of tunnel gates whose read_sites receipt reports exposure.flood_river.zone_share = 1.",
                              "metro.tunnel_gates_in_river_zone", [f["properties"]["receipt"] for f in gates], [])})
    g = [f for f in ew_f if f["properties"]["kind"] == "river_gauge"]
    sirens = [f for f in ew_f if f["properties"]["kind"].startswith("siren")]
    if g:
        add({"id": "valencia.features.early_warning.gauges_count", "unit": "count", "value": len(g),
             "text": "River gauges where mapped rivers enter the city.",
             "source": script("Points where a waterway of class river in the waterways export crosses the city boundary inwards, merged within 200 m.",
                              "early_warning.gauges", [inp.cfg["waterways"]["call_id"], inp.cfg["boundary"]["find_place_call_id"]],
                              [inp.cfg["waterways"]["path"]])})
    if sirens:
        add({"id": "valencia.features.early_warning.sirens_count", "unit": "count", "value": len(sirens),
             "text": "Sirens at the bridges and in the larger parts of the flood park.",
             "source": script("One siren at the deepest point of every bridge and one in every connected part of the flood park with at least 20 cells.",
                              "early_warning.sirens", [g500["call_id"], g10["call_id"]], grid_inputs)})
    return out


# ---------------------------------------------------------------- receipt sites

def receipt_sites(feats: list) -> dict:
    """The arguments for the read_sites and save_shapes checks that are still missing."""
    calls = {"save_shapes_flood_park": [], "read_sites_points": []}
    for f in feats:
        p = f["properties"]
        if p.get("verified") and p.get("receipt"):
            continue
        if p["feature"] == "flood_park":
            calls["save_shapes_flood_park"].append({"id": p["id"], "geometry": f["geometry"], "properties": {"residents": 0}})
        elif f["geometry"]["type"] == "Point" and p["kind"] not in ("siren_bridge",):
            calls["read_sites_points"].append({"id": p["receipt_site"], "geometry": f["geometry"]})
        elif p["feature"] == "bridges":
            calls["read_sites_points"].append({"id": p["receipt_site"], "geometry": {"type": "Point", "coordinates": p["anchor"]}})
    calls["layers"] = {
        "flood_park": ["flood_river", "flood_river_rp100", "flood_river_rp10", "land_cover"],
        "points": ["elevation", "flood_river", "flood_river_rp100", "flood_river_rp10", "distance_to:railways",
                   "distance_to:waterways"],
    }
    return calls


# ---------------------------------------------------------------- main

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("mode", nargs="?", default="build", choices=["build", "sites"])
    ap.add_argument("--plan-dir")
    ap.add_argument("--crossings")
    args = ap.parse_args(argv)
    cfg = load_json(CONFIG)
    plan_dir = Path(args.plan_dir) if args.plan_dir else REPO_ROOT / cfg["plan_dir"]
    crossings = Path(args.crossings) if args.crossings else REPO_ROOT / cfg["crossings"]
    if not args.crossings and not crossings.exists() and cfg.get("crossings_snapshot"):
        crossings = REPO_ROOT / cfg["crossings_snapshot"]["path"]
    inp = Inputs(cfg, plan_dir.resolve(), crossings.resolve())

    park, park_sum = flood_park(inp)
    park_all = {(int(c["x"]), int(c["y"])) for c in inp.cells.rows
                if c["freed"] == "1" and inp.cells.key(c) == cfg["flood_park"]["hazard_key"] and inp.cells.interior(c)}
    br, br_sum = bridges(inp)
    me, me_sum = metro(inp)
    ew, ew_sum = early_warning(inp, br, park, {0: park_all})
    allf = park + br + me + ew
    if args.mode == "sites":
        sites = receipt_sites(allf)
        write_json(OUT_DIR / "receipt_sites.json", sites)
        print(f"features/receipt_sites.json: {len(sites['save_shapes_flood_park'])} park polygons "
              f"({sum(vertex_count(s['geometry']['coordinates']) for s in sites['save_shapes_flood_park'])} vertices), "
              f"{len(sites['read_sites_points'])} points")
        return 0
    plan_meta = load_json(plan_dir / "plan_meta.json") if (plan_dir / "plan_meta.json").exists() else {}
    meta = {
        "generated_by": SCRIPT, "command": COMMAND,
        "plan": {"dir": rel(plan_dir), "version": plan_meta.get("version"), "plan": plan_meta.get("plan")},
        "data_version": inp.receipts.data_version,
        "boundary_ref": cfg["boundary"]["ref"],
        "inputs": inp.files,
        "flood_park": park_sum, "bridges": br_sum, "metro": me_sum, "early_warning": ew_sum,
        "features": {name: len([f for f in allf if f["properties"]["feature"] == name])
                     for name in ("flood_park", "bridges", "metro_control", "early_warning")},
        "verified": {name: sum(1 for f in allf if f["properties"]["feature"] == name and f["properties"]["verified"])
                     for name in ("flood_park", "bridges", "metro_control", "early_warning")},
    }
    for name, feats in (("flood_park", park), ("bridges", br), ("metro", me), ("early_warning", ew)):
        write_json(OUT_DIR / f"{name}.geojson", {"type": "FeatureCollection", "name": f"valencia_feature_{name}",
                                                 "generated_by": SCRIPT, "features": feats}, indent=None)
    write_json(OUT_DIR / "utopia.geojson", {"type": "FeatureCollection", "name": "valencia_utopia_features",
                                            "generated_by": SCRIPT, "boundary_ref": cfg["boundary"]["ref"],
                                            "features": allf}, indent=None)
    write_json(OUT_DIR / "meta.json", meta)
    nums = numbers(inp, park, br, me, ew, meta)
    write_json(FRAGMENT, {"area": "features", "numbers": nums})
    print(f"flood park: {park_sum['area_m2'] / 1e6:.2f} km2, water at 1-in-500 {park_sum['water_rp500_m3'] / 1e6:.2f} million m3, "
          f"stages {[park_sum['stages'][s]['cells'] for s in '123']} cells, vertices {park_sum['vertices']}")
    print(f"bridges: {br_sum}")
    print(f"metro: best {me_sum['best']}, tunnel gates {me_sum['tunnel_gates']}")
    print(f"early warning: {ew_sum}")
    print(f"verified: {meta['verified']} of {meta['features']}; numbers: {len(nums)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
