"""City settings for the bonus model.

Each city has a file scripts/bonus/cities/<city>.json that names the toolkit
calls (receipts) its inputs come from. Paths are resolved through the call
log: every downloaded file sits in data/raw/ under its call_id, and every
find_scenes answer is in data/calllog.jsonl. Nothing is typed in by hand.

City file fields:
  boundary_ref       find_place ref of the city boundary
  grid100_call       export_grid, 100 m: population, built_surface and every
                     hazard with its in_zone band (as the data head start made)
  grid50_call        export_grid, 50 m: flood_coast, flood_river, elevation
                     (optional; sharper river and coastal zones)
  buildings_call     export_features buildings (one call, or a list)
  landcover20_calls  export_grid, 20 m: land_cover and wildfire, one call per
                     tile (plan_exports.py prints the tiles)
  scene_call         find_scenes: the scene the model learns from and reads
  before_call        find_scenes: an earlier scene for the building-site rule
  series_calls       find_scenes calls of a time series, oldest first, for the
                     "new in the zone" finds (new_in_zone.py); may repeat the
                     two scenes above
  clip_to            "grid" (default): the whole 100 m grid; "populated": only
                     the bbox of cells with residents, for boundaries that reach
                     far out over water or empty land (San Francisco includes
                     the Farallon Islands, about 40 km offshore)
"""
from __future__ import annotations

import argparse
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOG = ROOT / "data" / "calllog.jsonl"
RAW = ROOT / "data" / "raw"
CITIES = Path(__file__).resolve().parent / "cities"

# Counted hazards of the today-versus-plan comparison (list_layers, call
# e4ed8844b6adfe00). Heat and quake shaking are not counted.
COUNTED = ("flood_river", "flood_coast", "liquefaction", "landslide", "wildfire")


def raw_file(call_id: str) -> Path:
    hits = sorted(RAW.glob(f"{call_id}_*"))
    if not hits:
        raise SystemExit(f"no file for call {call_id} in {RAW}; log the call with calllog.py first")
    return hits[0]


def logged_answer(call_id: str) -> dict:
    with open(LOG, encoding="utf-8") as fh:
        for line in fh:
            entry = json.loads(line)
            if entry.get("call_id") == call_id:
                return entry["response"]
    raise SystemExit(f"call {call_id} is not in {LOG}")


@dataclass
class City:
    name: str
    boundary_ref: str
    grid100: Path
    grid50: Path | None
    buildings: list[Path]
    landcover20: list[Path]
    scene_call: str
    before_call: str | None
    clip_to: str = "grid"
    series_calls: list = field(default_factory=list)
    out: Path = field(init=False)

    def __post_init__(self):
        self.out = ROOT / "data" / "bonus" / self.name
        (self.out / "cache").mkdir(parents=True, exist_ok=True)

    @property
    def cache(self) -> Path:
        return self.out / "cache"

    def scene(self, which: str = "main") -> dict:
        call = self.scene_call if which == "main" else self.before_call
        if not call:
            raise SystemExit(f"{self.name}: no {which} scene call in the city file")
        sc = logged_answer(call)["payload"]["scene"]
        return {**sc, "call_id": call}

    def series(self) -> list[dict]:
        out = []
        for call in self.series_calls:
            sc = logged_answer(call)["payload"]["scene"]
            out.append({**sc, "call_id": call,
                        "tci": self.cache / "series" / f"s2_{sc['date'].replace('-', '')}_tci.tif",
                        "clouds": self.cache / "series" / f"s2_{sc['date'].replace('-', '')}_clouds.tif"})
        return out

    def scene_path(self, which: str = "main") -> Path:
        sc = self.scene(which)
        return self.out / f"s2_{sc['date'].replace('-', '')}_tci.tif"


def load(name: str | None = None) -> City:
    name = name or os.environ.get("BONUS_CITY") or "valencia"
    cfg = json.loads((CITIES / f"{name}.json").read_text())
    calls = cfg["buildings_call"]
    calls = calls if isinstance(calls, list) else [calls]
    return City(
        name=name,
        boundary_ref=cfg["boundary_ref"],
        grid100=raw_file(cfg["grid100_call"]),
        grid50=raw_file(cfg["grid50_call"]) if cfg.get("grid50_call") else None,
        buildings=[raw_file(c) for c in calls],
        landcover20=[raw_file(c) for c in cfg["landcover20_calls"]],
        scene_call=cfg["scene_call"],
        before_call=cfg.get("before_call"),
        clip_to=cfg.get("clip_to", "grid"),
        series_calls=cfg.get("series_calls", []),
    )


def city_arg(ap: argparse.ArgumentParser) -> argparse.ArgumentParser:
    ap.add_argument("--city", default=None,
                    help="city file in scripts/bonus/cities (default: $BONUS_CITY or valencia)")
    return ap
