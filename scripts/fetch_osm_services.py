#!/usr/bin/env python3
"""One-off tool: fetch public services of Valencia from OpenStreetMap.

Asks the Overpass API for schools, health facilities, fire stations and police
inside the bounding box of data/boundary.geojson, keeps the raw answer in
data/raw/osm_services_<UTC date>.json (never edited), reduces ways and
relations to the centre Overpass reports, keeps the points that lie inside the
boundary outline and writes data/impact/services.geojson.

Kinds (property `kind`):
  school        amenity=school
  health        amenity=clinic|doctors|hospital, healthcare=centre|clinic|doctor|hospital
  health_other  any other healthcare=* value (pharmacy, dentist, physiotherapist, ...)
  fire_station  amenity=fire_station
  police        amenity=police
An element that matches several kinds gets the first in this order:
fire_station, police, health, school, health_other.

Properties: kind, name, osm_id, osm_type, and tag (the OSM tag that set the kind).

Standard library only.
  python3 -I scripts/fetch_osm_services.py            # download, then build
  python3 -I scripts/fetch_osm_services.py --raw data/raw/osm_services_2026-12-06.json
                                                     # rebuild from a saved answer
Data (c) OpenStreetMap contributors, ODbL 1.0.
"""
from __future__ import annotations

import argparse
import json
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BOUNDARY = ROOT / "data/boundary.geojson"
RAW_DIR = ROOT / "data/raw"
OUT = ROOT / "data/impact/services.geojson"
ENDPOINTS = ["https://overpass-api.de/api/interpreter",
             "https://overpass.private.coffee/api/interpreter",
             "https://overpass.kumi.systems/api/interpreter"]

HEALTH_CORE = {"centre", "clinic", "doctor", "hospital"}
KIND_ORDER = ["fire_station", "police", "health", "school", "health_other"]


def query(bbox: list[float]) -> str:
    west, south, east, north = bbox
    return (
        f"[out:json][timeout:180][bbox:{south},{west},{north},{east}];\n"
        "(\n"
        '  nwr["amenity"="school"];\n'
        '  nwr["amenity"~"^(clinic|doctors|hospital)$"];\n'
        '  nwr["healthcare"];\n'
        '  nwr["amenity"="fire_station"];\n'
        '  nwr["amenity"="police"];\n'
        ");\n"
        "out center tags;\n"
    )


def boundary_polygons() -> tuple[list[list[list[float]]], list[float]]:
    """Polygons as lists of rings (each a list of [lon, lat]) and the bbox."""
    d = json.loads(BOUNDARY.read_text(encoding="utf-8"))
    polys = []
    for f in d["features"]:
        g = f["geometry"]
        polys.extend(g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]])
    pts = [p for poly in polys for ring in poly for p in ring]
    bbox = [min(p[0] for p in pts), min(p[1] for p in pts),
            max(p[0] for p in pts), max(p[1] for p in pts)]
    return polys, bbox


def in_ring(x: float, y: float, ring: list[list[float]]) -> bool:
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def in_boundary(x: float, y: float, polys) -> bool:
    for poly in polys:
        if in_ring(x, y, poly[0]) and not any(in_ring(x, y, hole) for hole in poly[1:]):
            return True
    return False


def classify(tags: dict) -> tuple[str, str] | None:
    """(kind, tag) for an element, or None if it matches no kind."""
    amenity = tags.get("amenity")
    healthcare = tags.get("healthcare")
    found = {}
    if amenity == "fire_station":
        found["fire_station"] = "amenity=fire_station"
    if amenity == "police":
        found["police"] = "amenity=police"
    if amenity in ("clinic", "doctors", "hospital"):
        found["health"] = f"amenity={amenity}"
    elif healthcare in HEALTH_CORE:
        found["health"] = f"healthcare={healthcare}"
    if amenity == "school":
        found["school"] = "amenity=school"
    if healthcare and "health" not in found:
        found["health_other"] = f"healthcare={healthcare}"
    for kind in KIND_ORDER:
        if kind in found:
            return kind, found[kind]
    return None


def tls_context() -> ssl.SSLContext:
    """Default verifying context; the python.org build on macOS ships without CA
    certificates, so fall back to the system bundle when none are loaded."""
    ctx = ssl.create_default_context()
    if not ctx.get_ca_certs() and Path("/etc/ssl/cert.pem").exists():
        ctx.load_verify_locations("/etc/ssl/cert.pem")
    return ctx


def download(q: str) -> tuple[bytes, str]:
    """Answer and endpoint; tries each public Overpass instance up to three times."""
    data = urllib.parse.urlencode({"data": q}).encode()
    last = None
    for attempt in range(3):
        for endpoint in ENDPOINTS:
            req = urllib.request.Request(endpoint, data=data, headers={
                "User-Agent": "fetch_osm_services.py (python urllib, one-off download)"})
            try:
                with urllib.request.urlopen(req, timeout=240, context=tls_context()) as resp:
                    return resp.read(), endpoint
            except (urllib.error.URLError, TimeoutError) as exc:
                last = exc
                print(f"  {endpoint}: {exc}", file=sys.stderr)
        time.sleep(10 * (attempt + 1))
    raise SystemExit(f"no Overpass instance answered: {last}")


def build(raw_path: Path, polys, bbox, endpoint: str | None) -> dict:
    answer = json.loads(raw_path.read_text(encoding="utf-8"))
    feats, kinds_bbox, outside = [], Counter(), Counter()
    skipped = 0
    for el in answer.get("elements", []):
        tags = el.get("tags") or {}
        hit = classify(tags)
        if not hit:
            skipped += 1
            continue
        kind, tag = hit
        if el["type"] == "node":
            lon, lat = el.get("lon"), el.get("lat")
        else:
            c = el.get("center") or {}
            lon, lat = c.get("lon"), c.get("lat")
        if lon is None or lat is None:
            skipped += 1
            continue
        kinds_bbox[kind] += 1
        if not in_boundary(lon, lat, polys):
            outside[kind] += 1
            continue
        feats.append({
            "type": "Feature",
            "id": f"{el['type']}/{el['id']}",
            "geometry": {"type": "Point", "coordinates": [round(lon, 7), round(lat, 7)]},
            "properties": {"kind": kind, "name": tags.get("name"), "osm_id": el["id"],
                           "osm_type": el["type"], "tag": tag},
        })
    feats.sort(key=lambda f: (KIND_ORDER.index(f["properties"]["kind"]), f["id"]))
    counts = Counter(f["properties"]["kind"] for f in feats)
    osm3s = answer.get("osm3s") or {}
    return {
        "type": "FeatureCollection",
        "name": "valencia_services_osm",
        "source": {
            "what": "Schools, health facilities, fire stations and police inside the Valencia "
                    "boundary outline (data/boundary.geojson), from OpenStreetMap via the Overpass API.",
            "raw": str(raw_path.relative_to(ROOT)),
            "overpass_endpoint": endpoint,
            "osm_base_utc": osm3s.get("timestamp_osm_base"),
            "bbox": bbox,
            "made_by": "python3 -I scripts/fetch_osm_services.py",
            "licence": "ODbL 1.0",
            "attribution": "(c) OpenStreetMap contributors",
            "counts": {k: counts.get(k, 0) for k in KIND_ORDER},
            "counts_in_bbox": {k: kinds_bbox.get(k, 0) for k in KIND_ORDER},
            "outside_boundary": {k: outside.get(k, 0) for k in KIND_ORDER},
            "elements_skipped": skipped,
        },
        "features": feats,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--raw", help="rebuild from this saved Overpass answer instead of downloading")
    ap.add_argument("--endpoint", help="Overpass instance that gave the saved answer (with --raw)")
    args = ap.parse_args()
    polys, bbox = boundary_polygons()
    if args.raw:
        raw_path = (ROOT / args.raw) if not Path(args.raw).is_absolute() else Path(args.raw)
        endpoint = args.endpoint
    else:
        q = query(bbox)
        body, endpoint = download(q)
        json.loads(body)  # fail before writing if the answer is not JSON
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        raw_path = RAW_DIR / f"osm_services_{day}.json"
        raw_path.write_bytes(body)
        print(f"query:\n{q}")
        print(f"raw answer from {endpoint}: {raw_path.relative_to(ROOT)} ({len(body)} bytes)")
    fc = build(raw_path, polys, bbox, endpoint)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(fc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    src = fc["source"]
    print(f"{len(fc['features'])} services -> {OUT.relative_to(ROOT)}; OSM base {src['osm_base_utc']}")
    for k in KIND_ORDER:
        print(f"  {k:13s} inside {src['counts'][k]:5d}   in bbox {src['counts_in_bbox'][k]:5d}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
