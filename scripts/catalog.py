#!/usr/bin/env python3
"""Write data/catalog.json: one entry for every data file in the repo, with
what it is, where it came from and how to read it.

For each tracked file under data/, plan/ and systems/ (and new files there):
  path, bytes, sha256, format, category, description,
  provenance: the toolkit call (call_id, tool, arguments without geometry,
  data_version, time) for raw exports, or the script and command that made a
  derived file, with the call_ids of its inputs,
  content: band names, grid size, pixel size and extent for GeoTIFFs;
  feature count, geometry types and property keys for GeoJSON; columns and
  rows for CSV; top-level keys for JSON.

Also: a summary of the call log, the city boundaries found with find_place,
and the shapes refs that matter.

Standard library only. Run: python3 -I scripts/catalog.py
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from grid_stats import read_grid  # noqa: E402

LOG = ROOT / "data/calllog.jsonl"
OUT = ROOT / "data/catalog.json"
RAW_RE = re.compile(r"^([0-9a-f]{16})_(.+)$")

# Files that are not raw exports: what they are and what makes them.
KNOWN = [
    ("data/README.md", "doc",
     "Entry point to the data: where things are, how to cite and read them, how to add data.", None),
    ("data/catalog.json", "doc", "This catalogue.", {"script": "scripts/catalog.py",
                                                     "command": "python3 -I scripts/catalog.py"}),
    ("data/calllog.jsonl", "log",
     "One line per PangeAI toolkit call of the eight brief tools: arguments, full response, "
     "call_id, data_version, downloaded files. Cite entries by call_id; union merges can "
     "reorder lines.", {"script": "scripts/calllog.py", "command": "python3 -I scripts/calllog.py hook"}),
    ("data/layers.json", "toolkit_response",
     "list_layers response e4ed8844b6adfe00: every layer with unit, in-zone rule, grain and licence.",
     None),
    ("data/screening/screening.csv", "derived",
     "City screening: check_city exposure per counted hazard for the candidate cities.",
     {"script": "scripts/screening_table.py", "command": "python3 -I scripts/screening_table.py"}),
    ("data/derived/san_francisco_venue.json", "derived",
     "Hackathon venue at 144 Townsend Street, San Francisco: location of OpenStreetMap way 129176910 "
     "and the read_sites values at that point (dca5dee6abeb0b7d): liquefaction class high, quake_pga 0.41 g.",
     None),
    ("data/boundary.geojson", "boundary",
     "Valencia boundary as the simplified preview outline of find_place 6d3ee25abd3381f0 (ref "
     "e39384d8b7900f24). read_sites tests against the exact boundary behind the ref, which the "
     "preview does not reproduce; use the ref for checks and this file for drawing.", None),
    ("data/derived/valencia_limits.json", "derived",
     "Limits of the data for Valencia from the 100 m grid: quake_pga range, the 0.1 g needed for the "
     "liquefaction zone, and cells and residents without a liquefaction value today (twin_api.limits).",
     None),
    ("data/derived/*_exposure_100m.json", "derived",
     "Residents and built area in each counted zone from the 100 m grid export, with bounds.",
     {"script": "scripts/grid_stats.py", "command": "python3 -I scripts/grid_stats.py"}),
    ("data/derived/*_network_check.json", "derived",
     "Street network today and with the zones removed: parts, crossings and residents per part.",
     {"script": "scripts/network_check.py", "command": "python3 -I scripts/network_check.py"}),
    ("data/numbers.d/README.md", "doc",
     "Schema of the number register: ID form, areas and owners, fields, source kinds.", None),
    ("data/numbers.d/plan.json", "register",
     "Plan fragment of the number register (ID schema 1); register.py build merges it.",
     {"script": "backend/twin_api/plan/numbers.py", "command": "uv run python -m twin_api.plan.numbers (from backend/)"}),
    ("data/numbers.d/*.json", "register",
     "Fragment of the number register (ID schema 1); register.py build merges the fragments.", None),
    ("data/numbers.json", "register",
     "Number register built from data/numbers.d by register.py build: id, value, unit, text, "
     "source, data_version, verified, call_id.", {"script": "backend/twin_api/register.py",
                                                    "command": "uv run python -m twin_api.register (from backend/) build"}),
    ("plan/districts.geojson", "plan",
     "Housing plan: 128 districts (MultiPolygon of 100 m cells), declared residents and built_m2, "
     "each with its read_sites receipt, verified flag, read_sites area and data gaps.",
     {"script": "backend/twin_api/plan/build.py", "command": "uv run python -m twin_api.plan.build (from backend/), then "
      "uv run python -m twin_api.plan.verify (from backend/) --ref <ref> --saves <ids> --write"}),
    ("plan/freed_land.geojson", "plan",
     "Land freed by the plan: zone cells that had residents or buildings, by block and hazard, "
     "with residents and built area before.",
     {"script": "backend/twin_api/plan/build.py", "command": "uv run python -m twin_api.plan.build (from backend/)"}),
    ("plan/moves.json", "plan",
     "Residents moved between 1 km blocks (from_block, to_block, residents).",
     {"script": "backend/twin_api/plan/build.py", "command": "uv run python -m twin_api.plan.build (from backend/)"}),
    ("plan/plan_meta.json", "plan",
     "Plan rules in plain sentences, sources, density check, long-move check, liquefaction gap "
     "rule and the plan's totals.",
     {"script": "backend/twin_api/plan/build.py", "command": "uv run python -m twin_api.plan.build (from backend/)"}),
    ("plan/verification.json", "plan",
     "Totals from the read_sites receipts: residents and built area per hazard zone, boundary "
     "check, data gaps, quake_pga check, the save_shapes and read_sites call_ids.",
     {"script": "backend/twin_api/plan/verify.py", "command": "uv run python -m twin_api.plan.verify (from backend/) --ref "
      "<ref> --saves <ids> --write"}),
    ("plan/cells.csv", "plan",
     "One row per 100 m grid cell inside the boundary: position, residents and built area "
     "today, zone flags, land cover, role in the plan, residents with the plan, district.",
     {"script": "backend/twin_api/plan/build.py", "command": "uv run python -m twin_api.plan.build (from backend/)"}),
    ("data/fixtures.json", "backend",
     "Fixture data source of the backend (twin_api): projects with the layers and files the "
     "API serves in fixture mode.", None),
    ("systems/README.md", "doc", "Overview of the city systems layers in systems/.", None),
    ("systems/*_meta.json", "systems", "Metadata of a city systems layer: sources, method and totals.", None),
    ("systems/*config.json", "systems", "Configuration of a city systems layer.", None),
    ("systems/*.md", "doc", "Notes on a city systems layer.", None),
    ("plan/limits.json", "plan",
     "Two limits of the data for the housing plan: grid cells without a liquefaction value and "
     "the residents with long moves, with definitions and inputs.",
     {"script": "backend/twin_api/plan/check.py",
      "command": "uv run python -m twin_api.plan.check --write-limits (from backend/)"}),
    ("systems/transit_coverage.json", "systems",
     "Transit coverage today and with the plan: residents within the walking radius of stations, "
     "network and proposals.", {"script": "backend/twin_api/systems/transit.py", "command": None}),
    ("systems/*.json", "systems", "City systems data as JSON; see systems/README.md.", None),
    ("systems/*.geojson", "systems",
     "City systems layer as GeoJSON; method and sources in the matching *_meta.json and systems/README.md.", None),
    ("data/bonus/*", "bonus",
     "Bonus model output (satellite finds in the hazard zones); see scripts/bonus/.", None),
    ("data/raw/osm_services_*.json", "raw_external",
     "OpenStreetMap services around Valencia: Overpass API answer (out center tags) for schools, "
     "clinics, doctors, hospitals, healthcare=*, fire stations and police in the bounding box of "
     "data/boundary.geojson, saved unedited; file name carries the UTC download date. ODbL 1.0, "
     "(c) OpenStreetMap contributors.",
     {"script": "scripts/fetch_osm_services.py", "command": "python3 -I scripts/fetch_osm_services.py"}),
    ("data/impact/services.geojson", "impact",
     "Services inside the Valencia boundary outline from OpenStreetMap, one point per element "
     "(ways and relations at their centre): kind school, health, health_other, fire_station or "
     "police, with name, osm_id, osm_type and the matching tag. ODbL 1.0, (c) OpenStreetMap "
     "contributors. See data/impact/README.md.",
     {"script": "scripts/fetch_osm_services.py", "command": "python3 -I scripts/fetch_osm_services.py"}),
    ("data/impact/assumptions.json", "impact",
     "Sourced assumptions of the city impact model (docs/impact-model.md, section 6): key, value, "
     "unit, sentence, source, URL and access date per value.", None),
    ("data/impact/README.md", "doc",
     "Impact model data: services from OpenStreetMap (query, date, counts, attribution), the "
     "sourced assumptions and the toolkit export plan.", None),
]


def known(path: str):
    """(category, description, produced_by, generic) for a known file; generic is True
    when only a wildcard pattern matched, so the file's own description wins."""
    for pattern, cat, desc, prod in KNOWN:
        if pattern.endswith("/*") and path.startswith(pattern[:-1]):
            return cat, desc, prod, True
        if Path(path).match(pattern):
            return cat, desc, prod, "*" in pattern
    return None


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def slim_args(args: dict) -> dict:
    """Arguments without inline geometry, so the catalog stays readable."""
    out = {}
    for k, v in (args or {}).items():
        if k in ("features", "sites", "geometry"):
            out[k] = f"<{len(v)} items>" if isinstance(v, list) else "<geometry>"
        else:
            out[k] = v
    return out


def content(path: Path) -> dict:
    suf = path.suffix.lower()
    try:
        if suf in (".tif", ".tiff"):
            names, _bands, meta = read_grid(str(path))
            return {"bands": names, "width": meta["width"], "height": meta["height"],
                    "pixel_deg": meta["pixel_deg"], "west": meta["west"], "north": meta["north"],
                    "crs": "EPSG:4326 (lon/lat)", "nodata": "NaN (outside the boundary)",
                    "read_with": "scripts/grid_stats.py read_grid(path) -> (band_names, bands, meta)"}
        if suf == ".geojson":
            d = json.loads(path.read_text(encoding="utf-8"))
            feats = d.get("features", [])
            keys = sorted({k for f in feats for k in (f.get("properties") or {})})
            return {"features": len(feats),
                    "geometry_types": sorted({(f.get("geometry") or {}).get("type") for f in feats
                                              if f.get("geometry")}),
                    "property_keys": keys[:60]}
        if suf == ".csv":
            with open(path, encoding="utf-8", newline="") as fh:
                rows = list(csv.reader(fh))
            return {"columns": rows[0] if rows else [], "rows": max(0, len(rows) - 1)}
        if suf == ".json":
            d = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                return {"keys": list(d)[:60]}
            if isinstance(d, list):
                return {"items": len(d), "item_keys": list(d[0])[:40] if d and isinstance(d[0], dict) else None}
        if suf == ".jsonl":
            with open(path, encoding="utf-8") as fh:
                return {"lines": sum(1 for _ in fh)}
    except Exception as exc:  # a file that cannot be read is listed with the reason
        return {"unreadable": str(exc)[:200]}
    return {}


def main() -> int:
    entries = [json.loads(line) for line in LOG.open(encoding="utf-8")]
    by_id = {e["call_id"]: e for e in entries if e.get("call_id")}
    cities = {}
    for e in entries:
        if e.get("tool") == "find_place" and e.get("call_id"):
            r = e["response"]
            r = json.loads(r) if isinstance(r, str) else r
            for c in (r or {}).get("payload", {}).get("candidates", [])[:1]:
                cities[c["ref"]] = {"name": c.get("display_name"), "find_place_call": e["call_id"],
                                    "area_km2": round(c.get("area_km2") or 0, 1), "bbox": c.get("bbox")}
    shapes = {}
    for e in entries:
        if e.get("tool") == "save_shapes" and e.get("call_id"):
            r = e["response"]
            r = json.loads(r) if isinstance(r, str) else r
            ref = ((r or {}).get("payload") or {}).get("ref")
            if ref:
                ids = [f.get("id") for f in (e.get("args") or {}).get("features", [])][:3]
                shapes[ref] = {"save_shapes_call": e["call_id"],
                               "feature_count": r["payload"].get("feature_count"),
                               "first_ids": ids, "append_to": (e.get("args") or {}).get("append_to")}

    tracked = subprocess.run(["git", "ls-files", "data", "plan", "systems"], cwd=ROOT, capture_output=True,
                             text=True, check=True).stdout.split()
    untracked = subprocess.run(["git", "ls-files", "--others", "--exclude-standard", "data", "plan", "systems"],
                               cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
    files = []
    for rel in sorted(set(tracked) | set(untracked)):
        if rel == "data/catalog.json":
            continue
        path = ROOT / rel
        if not path.is_file():
            continue
        item = {"path": rel, "bytes": path.stat().st_size, "sha256": sha256(path),
                "format": path.suffix.lstrip(".").lower() or None,
                "in_git": rel in tracked}
        m = RAW_RE.match(path.name)
        if rel.startswith("data/raw/") and m:
            cid = m.group(1)
            call = by_id.get(cid, {})
            args = call.get("args") or {}
            area = args.get("area") or {}
            ref = area.get("shapes_ref") or args.get("boundary_ref")
            bbox = area.get("bbox") or args.get("bbox")
            if ref in cities:
                where = cities[ref]["name"].split(",")[0] + f" (boundary {ref})"
            elif ref in shapes:
                where = f"saved shapes {ref} (save_shapes {shapes[ref]['save_shapes_call']}, " \
                        f"ids {', '.join(str(i) for i in shapes[ref]['first_ids'])})"
            elif ref:
                where = f"shapes {ref}"
            else:
                where = f"bounding box {bbox}" if bbox else None
            what = ", ".join(args.get("layers") or []) or args.get("kind") or m.group(2)
            grain = f"{args['cell_m']} m grid of " if args.get("cell_m") else ""
            item.update({
                "category": "raw_export",
                "description": f"{call.get('tool', 'toolkit export')}: {grain}{what}"
                               + (f" for {where}" if where else ""),
                "provenance": {"call_id": cid, "tool": call.get("tool"), "args": slim_args(args),
                               "data_version": call.get("data_version"), "ts_utc": call.get("ts_utc"),
                               "in_calllog": bool(call)},
            })
        else:
            k = known(rel)
            generic = True
            if k:
                cat, desc, prod, generic = k
                item.update({"category": cat, "description": desc})
                if prod:
                    item["produced_by"] = prod
            else:
                item.update({"category": rel.split("/")[0], "description": None})
            if path.suffix == ".json":
                try:
                    d = json.loads(path.read_text(encoding="utf-8"))
                except Exception:
                    d = None
                if isinstance(d, dict):
                    own = next((d[k] for k in ("what", "description", "title", "name")
                                if isinstance(d.get(k), str)), None)
                    if own:
                        item["description_by_owner"] = own[:300]
                        if generic or not item.get("description"):
                            item["description"] = own[:300]
                    cids = d.get("call_ids")
                    if isinstance(cids, list) and cids:
                        item.setdefault("provenance", {})["call_ids"] = cids[:50]
        if item["format"] in ("tif", "tiff", "geojson", "csv", "json", "jsonl"):
            item["content"] = content(path)
        files.append(item)

    refs = {
        "valencia_boundary": "e39384d8b7900f24",
        "valencia_plan_shapes": json.loads((ROOT / "plan/verification.json").read_text())["shapes_ref"]
        if (ROOT / "plan/verification.json").exists() else None,
        "superseded_plan_shapes": ["a22f987b97120fea", "1c683c08f3696ebc", "34a5761b01e9b538"],
    }
    out = {
        "schema": 1,
        "generated_by": "python3 -I scripts/catalog.py",
        "how_to_use": "Every file under data/, plan/ and systems/ is listed with its source. Raw exports "
                      "carry their toolkit call_id in the file name; look the call up in "
                      "data/calllog.jsonl by call_id. Numbers for the README, twin and film come "
                      "from the register (data/numbers.json, built from data/numbers.d).",
        "calllog": {
            "path": "data/calllog.jsonl",
            "lines": len(entries),
            "tools": dict(Counter(e.get("tool") for e in entries)),
            "status": dict(Counter(e.get("status") for e in entries)),
            "data_versions": sorted({e.get("data_version") for e in entries if e.get("data_version")}),
            "fields": sorted({k for e in entries for k in e}),
        },
        "cities": cities,
        "saved_shapes": shapes,
        "refs": refs,
        "files": files,
    }
    missing = [f["path"] for f in files if f.get("category") == "raw_export"
               and not f["provenance"]["in_calllog"]]
    undescribed = [f["path"] for f in files if not f.get("description")]
    downloads = {Path(p).name for e in entries for p in (e.get("files") or []) if isinstance(p, str)}
    present = {Path(f["path"]).name for f in files}
    ids = [e.get("call_id") for e in entries if e.get("call_id")]
    dup_ids = sorted({c for c in ids if ids.count(c) > 1})
    out["checks"] = {
        "calllog_duplicate_call_ids": dup_ids,
        "raw_files_without_calllog_entry": missing,
        "files_without_description": undescribed,
        "logged_downloads_missing_in_repo": sorted(downloads - present),
        "files_not_in_git": [f["path"] for f in files if not f["in_git"]],
    }
    OUT.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    print(f"{len(files)} files -> {OUT.relative_to(ROOT)}")
    for k, v in out["checks"].items():
        print(f"  {k}: {len(v)} {v[:6]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
