"""Inputs of the phase 2 parameters (docs/impact-model.md, section 3) from data/impact/.

``assumptions.json`` holds sourced values (key, value, unit, sentence, source, URL);
``services.geojson`` holds schools, health facilities, fire stations and police stations
from OpenStreetMap (data/impact/README.md). When a file is missing, the parameters that
need it are reported as unavailable.

- Schools: every point of kind ``school`` (amenity=school). It also holds secondary schools
  and vocational centres, so the share overstates access to a primary school.
- Primary care: points of kind ``health`` whose name marks a public primary care centre
  (Centre de Salut, Centro de Salud, Consultori). Hospitals and private clinics are left out,
  because the 600 m radius of the source is the one for a "centro de salud".
- Coverage: a cell counts when its centre lies within the radius of a point in a straight line.
"""
from __future__ import annotations

import json
import os
import re
from functools import lru_cache
from pathlib import Path

from ..paths import REPO_ROOT

ASSUMPTIONS_FILE = "data/impact/assumptions.json"
SERVICES_FILE = "data/impact/services.geojson"
PRIMARY_CARE = re.compile(r"centre de salut|centro de salud|consultori", re.IGNORECASE)
CO2_KEY = "embodied_co2_kg_per_m2_new_residential"


def data_root() -> Path:
    return Path(os.environ.get("TWIN_FIXTURE_ROOT") or REPO_ROOT)


@lru_cache(maxsize=4)
def _assumptions(root: str) -> dict:
    p = Path(root) / ASSUMPTIONS_FILE
    if not p.is_file():
        return {}
    d = json.loads(p.read_text(encoding="utf-8"))
    items = d.get("assumptions", d) if isinstance(d, dict) else d
    return {a["key"]: a for a in items}


def assumptions() -> dict:
    return _assumptions(str(data_root()))


def assumption(key: str):
    a = assumptions().get(key)
    return None if a is None else a["value"]


@lru_cache(maxsize=4)
def _services(root: str) -> list[dict] | None:
    p = Path(root) / SERVICES_FILE
    if not p.is_file():
        return None
    return json.loads(p.read_text(encoding="utf-8"))["features"]


def services() -> list[dict] | None:
    return _services(str(data_root()))


def points(kind: str) -> list[tuple[float, float, str | None]]:
    out = []
    for f in services() or []:
        pr = f["properties"]
        if kind == "primary_care":
            if pr["kind"] != "health" or not PRIMARY_CARE.search(pr.get("name") or ""):
                continue
        elif pr["kind"] != kind:
            continue
        lon, lat = f["geometry"]["coordinates"][:2]
        out.append((lon, lat, pr.get("name")))
    return out


def coverage(state, pts, radius_m: float) -> bytearray:
    cov = bytearray(state.n)
    for lon, lat, _ in pts:
        for i in state.cells_near_point(lon, lat, radius_m):
            cov[i] = 1
    return cov


def load(state) -> dict:
    """Phase 2 inputs per state, computed once: which parameters can be computed and their inputs."""
    if getattr(state, "_p2", None) is not None:
        return state._p2
    a = assumptions()
    have_services = services() is not None
    p2 = {"available": {}, "reason": {}}

    def need(key, files_ok, keys, missing_file):
        miss = [k for k in keys if k not in a]
        if not files_ok:
            p2["reason"][key] = f"{missing_file} is not built yet"
        elif miss:
            p2["reason"][key] = f"{', '.join(miss)} has no sourced value in {ASSUMPTIONS_FILE} yet"
        else:
            p2["available"][key] = True

    need("heat.residents_near_park_cooling", bool(a), ["park_cooling_distance_m", "park_cooling_min_area_ha"],
         ASSUMPTIONS_FILE)
    need("services.school_share", have_services and bool(a), ["school_walk_radius_m"],
         SERVICES_FILE if not have_services else ASSUMPTIONS_FILE)
    need("services.health_share", have_services and bool(a), ["health_walk_radius_m"],
         SERVICES_FILE if not have_services else ASSUMPTIONS_FILE)
    need("build.embodied_co2_t", bool(a), [CO2_KEY], ASSUMPTIONS_FILE)
    if "services.fire_share" not in p2["reason"]:
        p2["reason"]["services.fire_share"] = (
            "fire_response_radius_m has no source: no Spanish rule sets a response time in metres and no "
            "source gives the share of call handling or a road to straight-line factor (data/impact/README.md)")
    if p2["available"].get("heat.residents_near_park_cooling"):
        p2["cool_offsets"] = state.offsets_within(float(a["park_cooling_distance_m"]["value"]))
        p2["cool_min_ha"] = float(a["park_cooling_min_area_ha"]["value"])
    if p2["available"].get("services.school_share"):
        p2["schools"] = points("school")
        p2["school_cov"] = coverage(state, p2["schools"], float(a["school_walk_radius_m"]["value"]))
    if p2["available"].get("services.health_share"):
        p2["primary_care"] = points("primary_care")
        p2["health_cov"] = coverage(state, p2["primary_care"], float(a["health_walk_radius_m"]["value"]))
    if p2["available"].get("build.embodied_co2_t"):
        p2["co2_t_per_m2"] = float(a[CO2_KEY]["value"]) / 1000.0
    state._p2 = p2
    return p2


def assumption_docs() -> list[dict]:
    """The assumptions for GET model (contracts/examples/impact-model.json)."""
    out = []
    for key, a in sorted(assumptions().items()):
        out.append({"key": key, "value": a.get("value"), "unit": a.get("unit", ""),
                    "sentence": a.get("sentence", ""), "source": a.get("source", ""),
                    "url": a.get("url"), "accessed": a.get("accessed")})
    return out
