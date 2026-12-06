#!/usr/bin/env python3
"""Write scripts/bonus/VERIFY.md: one row per counted find with what it takes to
check the find by eye and to repeat the toolkit's zone check.

Each row has the evidence point, the evidence card (Sentinel-2 before, after
and zone views), the aerial photo from aerial_crops.py with a link to the
unmodified image at the IGN service, a map link to the point, the read_sites
receipt with the answer it gave, and the read_sites call that repeats the
check for this one point. Everything is read from finds.geojson,
aerial/sources.json and the call log; nothing is typed in by hand.

Run after select_finds.py attach and aerial_crops.py.
Usage: write_verify.py [--city X]
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import config

OUT = Path(__file__).resolve().parent / "VERIFY.md"
MAP = "https://www.google.com/maps/search/?api=1&query={lat},{lon}"
LABEL = {"building": "Building", "park": "Park", "building_site": "Building site",
         "liveable_area": "Liveable area"}


def logged_call(call_id: str) -> dict:
    with open(config.LOG, encoding="utf-8") as fh:
        for line in fh:
            entry = json.loads(line)
            if entry.get("call_id") == call_id:
                return entry
    raise SystemExit(f"call {call_id} is not in {config.LOG}")


def rel(path: Path) -> str:
    return os.path.relpath(path, OUT.parent)


def answer_text(site: dict) -> str:
    """The receipt's answer for one point, in words."""
    zones = [z for z in config.COUNTED if (site["exposure"].get(z) or {}).get("zone_share")]
    parts = []
    for z in zones:
        if z == "flood_river":
            parts.append(f"flood_river {site['values']['flood_river']['value']:.2f} m deep")
        else:
            parts.append(z)
    text = "in zone: " + (", ".join(parts) or "none")
    shares = (site["values"].get("wildfire") or {}).get("shares") or {}
    if shares:
        text += "; wildfire class " + ", ".join(shares)
    text += "; outside boundary: " + ("yes" if site["outside_boundary"] else "no")
    return text


def main() -> None:
    ns = config.city_arg(argparse.ArgumentParser()).parse_args()
    city = config.load(ns.city)
    finds = [f["properties"] for f in json.loads((city.out / "finds.geojson").read_text())["features"]]
    jury = [p for p in finds if p.get("counted", p.get("jury", True))]
    sources = json.loads((city.out / "aerial" / "sources.json").read_text())
    photos = {e["id"]: e for e in sources["finds"]}
    rows, versions, months = [], set(), set()
    for p in jury:
        receipt = p["read_sites_call_id"]
        call = logged_call(receipt)
        site = next(s for s in call["response"]["payload"]["sites"] if s["id"] == p["id"])
        logged_point = next(s["geometry"]["coordinates"] for s in call["args"]["sites"] if s["id"] == p["id"])
        if [round(v, 6) for v in logged_point] != [round(v, 6) for v in p["point"]]:
            raise SystemExit(f"{p['id']}: point {p['point']} differs from the receipt's {logged_point}")
        versions.add(call["data_version"])
        repeat = json.dumps({"sites": [{"id": p["id"], "geometry": {"type": "Point", "coordinates": p["point"]}}],
                             "layers": call["args"]["layers"], "boundary_ref": call["args"]["boundary_ref"]},
                            separators=(",", ":"))
        lon, lat = p["point"]
        photo = photos.get(p["id"])
        if photo is None:
            raise SystemExit(f"{p['id']}: no aerial photo in sources.json; run aerial_crops.py first")
        months.update(photo["flight_months"])
        card = city.out / "finds" / f"{p['id']}_{p['cls']}.png"
        rows.append(
            f"| {p['id']} | {LABEL[p['cls']]} | {lat:.6f}, {lon:.6f} | [card]({rel(card)}) "
            f"| [photo {', '.join(photo['flight_months'])}]({rel(config.ROOT / photo['file'])}), "
            f"[IGN original]({photo['getmap']}) | [map]({MAP.format(lat=lat, lon=lon)}) "
            f"| `{receipt}`: {answer_text(site)} | `read_sites {repeat}` |")

    month_text = ", ".join(sorted(months))
    attribution = sorted({photos[p["id"]]["attribution"] for p in jury})
    text = f"""# Check the bonus finds by eye: {city.name.capitalize()}

Every counted find of the bonus model in one row (PangeAI draws ten of them at random): where it is, its evidence card, an aerial photo of the same place, a map link, and the toolkit call that confirms its hazard zone. The model itself reads only the 10 m Sentinel-2 image (`README.md` in this folder); the aerial photos, at 25 cm, are for checking its finds and are not a model input.

Written by `write_verify.py` from `data/bonus/{city.name}/finds.geojson`, `data/bonus/{city.name}/aerial/sources.json` and the call log `data/calllog.jsonl`.

| Find | Class | Point (lat, lon) | Evidence card | Aerial photo | Map | read_sites receipt and its answer | read_sites call to repeat the zone check |
|---|---|---|---|---|---|---|---|
""" + "\n".join(rows) + f"""

## What each column shows

- Evidence card: three views of the same window from Sentinel-2, 10 m pixels: the earlier scene, the model's scene with the find's outline (yellow), and the model's scene with the toolkit's hazard zone tinted and the evidence point marked.
- Aerial photo: the bounding box of the find's outline plus 250 m on every side, at least 640 m wide, 1024 px, with the outline (yellow), the evidence point (white cross), a 100 m scale bar and the flight date. "IGN original" opens the same window unmodified at the IGN service.
- Map: Google Maps with a pin on the evidence point.
- read_sites: the receipt in the call log (data version {", ".join(sorted(versions))}) and what it answered for this point. The call to repeat sends only this point with the same layers and city boundary; with the same data version it gives the same answer.

## Aerial photos: source, date and licence

- Source: PNOA orthophotos (Plan Nacional de Ortofotografía Aérea) of Spain's Instituto Geográfico Nacional (IGN), WMS `{sources['service']}`, layer `{sources['layer']}`. Flight month and pixel size come from the service's layer `{sources['mosaic_layer']}`: {month_text} for all photos here.
- Licence: CC BY 4.0 under Orden FOM/2807/2015, terms at {sources['licence_terms']}. The photos are cropped and carry drawings, so each one carries the attribution the licence asks for derived works at its foot: {", ".join(f'"{a}"' for a in attribution)}.
- Every request (window, size, flight dates) is in `data/bonus/{city.name}/aerial/sources.json`; `aerial_crops.py` fetches the photos again.

## Limits

- The aerial photos are from {month_text}; the model's scene is from {city.scene('main')['date']} and the earlier scene from {city.scene('before')['date']}. A building site is new since the earlier scene, so its aerial photo shows the plot before the change; for a building site the before and after views on the evidence card are the check.
- The outline comes from 10 m pixels and Sentinel-2 geolocation and can sit a few metres off the aerial photo.
- Google Maps does not show the date of its satellite image, and the image can be older than the earlier Sentinel-2 scene.
"""
    OUT.write_text(text, encoding="utf-8")
    print(f"wrote {OUT.relative_to(config.ROOT)} with {len(rows)} finds")


if __name__ == "__main__":
    main()
