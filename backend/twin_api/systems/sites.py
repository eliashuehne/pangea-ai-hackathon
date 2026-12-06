"""Merge the city-system sites into systems/sites.geojson for the twin (package 7).

Each system script writes its own GeoJSON FeatureCollection to systems/:

  energy.geojson         system "energy"    twin_api.systems.energy
  demand_points.geojson  system "transit"   twin_api.systems.transit
  crossings.geojson      system "transit"   twin_api.systems.transit
  shade.geojson          system "shade"     twin_api.systems.shade
  shelters.geojson       system "shelters"  twin_api.systems.shelters
  cool_refuges.geojson   system "shelters"  twin_api.systems.cool_refuges

This script checks every feature against the contract in systems/README.md
(id, system, kind, geometry, WGS84 coordinates), rejects duplicate ids and a
system that does not match its file, and writes all features into one file.
A missing input file is skipped and reported in the output's "inputs" member,
so the twin can show which systems are still missing.

Usage (from backend/): uv run python -m twin_api.systems.sites [--check]
  --check  validate only, do not write systems/sites.geojson
Output: systems/sites.geojson. Exit code 1 if any feature breaks the contract.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from ..paths import REPO_ROOT as ROOT
SYSTEMS_DIR = ROOT / "systems"
OUTPUT = SYSTEMS_DIR / "sites.geojson"

# Input file -> the system its features must declare.
INPUTS = [
    ("energy.geojson", "energy"),
    ("demand_points.geojson", "transit"),
    ("crossings.geojson", "transit"),
    ("shade.geojson", "shade"),
    ("shelters.geojson", "shelters"),
    ("cool_refuges.geojson", "shelters"),
]

GEOMETRY_TYPES = {
    "Point", "MultiPoint", "LineString", "MultiLineString", "Polygon", "MultiPolygon",
}


def iter_positions(coords):
    """Yield every [lon, lat, ...] position of a GeoJSON coordinates array."""
    if isinstance(coords, (list, tuple)) and coords and isinstance(coords[0], (int, float)):
        yield coords
        return
    for part in coords or []:
        yield from iter_positions(part)


def check_feature(feature, file_name, system, seen_ids):
    """Return a list of contract violations for one feature."""
    errors = []
    where = f"{file_name}"
    props = feature.get("properties") or {}
    fid = props.get("id", feature.get("id"))
    if isinstance(fid, str) and fid:
        where = f"{file_name} id={fid}"
        if fid in seen_ids:
            errors.append(f"{where}: duplicate id (also in {seen_ids[fid]})")
        else:
            seen_ids[fid] = file_name
    else:
        errors.append(f"{where}: feature without a string id")
    if props.get("system") not in (None, system):
        errors.append(f"{where}: system is {props.get('system')!r}, expected {system!r}")
    if not isinstance(props.get("kind"), str) or not props.get("kind"):
        errors.append(f"{where}: missing kind")
    if "verified" in props and not isinstance(props["verified"], bool):
        errors.append(f"{where}: verified must be true or false")
    if "call_ids" in props and not isinstance(props["call_ids"], list):
        errors.append(f"{where}: call_ids must be a list")
    geometry = feature.get("geometry") or {}
    if geometry.get("type") not in GEOMETRY_TYPES:
        errors.append(f"{where}: geometry type {geometry.get('type')!r} not allowed")
        return errors
    positions = list(iter_positions(geometry.get("coordinates")))
    if not positions:
        errors.append(f"{where}: empty geometry")
    for pos in positions:
        lon, lat = pos[0], pos[1]
        if not (-180 <= lon <= 180 and -90 <= lat <= 90):
            errors.append(f"{where}: coordinate {lon}, {lat} is not WGS84 lon/lat")
            break
    return errors


def main(argv):
    check_only = "--check" in argv
    features, inputs, errors = [], [], []
    seen_ids = {}
    for file_name, system in INPUTS:
        path = SYSTEMS_DIR / file_name
        if not path.exists():
            inputs.append({"file": f"systems/{file_name}", "system": system, "present": False, "features": 0})
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("type") != "FeatureCollection":
            errors.append(f"{file_name}: not a FeatureCollection")
            continue
        file_features = data.get("features") or []
        for feature in file_features:
            errors.extend(check_feature(feature, file_name, system, seen_ids))
            props = dict(feature.get("properties") or {})
            props.setdefault("id", feature.get("id"))
            if props.get("system") is None:
                props["system"] = system  # taken from the file it came from
            props.setdefault("verified", False)
            props["source_file"] = f"systems/{file_name}"
            features.append({"type": "Feature", "geometry": feature.get("geometry"), "properties": props})
        inputs.append({"file": f"systems/{file_name}", "system": system, "present": True,
                       "features": len(file_features)})

    for line in errors:
        print(f"contract: {line}", file=sys.stderr)
    for entry in inputs:
        state = f"{entry['features']} features" if entry["present"] else "missing"
        print(f"{entry['file']}: {state}")

    if errors:
        print(f"{len(errors)} contract violations, {OUTPUT.relative_to(ROOT)} not written", file=sys.stderr)
        return 1
    if check_only:
        print(f"check passed, {len(features)} features")
        return 0

    features.sort(key=lambda f: (f["properties"]["system"], f["properties"]["id"]))
    out = {
        "type": "FeatureCollection",
        "name": "systems_sites",
        "inputs": inputs,
        "features": features,
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"wrote {OUTPUT.relative_to(ROOT)} with {len(features)} features")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
