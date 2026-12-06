"""Turn a check_city answer into the project's check summary and register numbers.

Every number keeps the call_id of the check_city call it was read from and the path
of the value in its response, so a judge can re-run the call and find the value.
Standard library only.
"""

from __future__ import annotations

from typing import Any

HAZARD_TITLES = {
    "flood_river": "1-in-500-year river flood",
    "flood_coast": "worst-case coastal flood",
    "quake_pga": "earthquake shaking",
    "liquefaction": "liquefaction",
    "landslide": "landslide",
    "wildfire": "wildfire",
    "hot_days": "hot days",
}


def summarize(payload: dict[str, Any], call_id: str, data_version: str | None) -> dict[str, Any]:
    """What the city choice screen shows: residents, the two locks and each hazard."""
    population_check = payload.get("population_check") or {}
    hazard_check = payload.get("hazard_check") or {}
    return {
        "call_id": call_id,
        "data_version": data_version,
        "residents": payload.get("population_2025"),
        "population_passes": population_check.get("passes"),
        "population_minimum": population_check.get("minimum"),
        "hazards_passing": hazard_check.get("count"),
        "hazards_minimum": hazard_check.get("minimum"),
        "hazards_pass": hazard_check.get("passes"),
        "hazards": [
            {
                "layer": h.get("layer"),
                "title": HAZARD_TITLES.get(h.get("layer"), h.get("layer")),
                "modelled": h.get("modelled"),
                "meets_threshold": h.get("meets_threshold"),
                "city_wide": h.get("city_wide"),
                "residents_in_zone": h.get("residents_in_zone"),
                "zone_share": h.get("zone_share"),
                "reason": h.get("reason"),
            }
            for h in payload.get("hazards") or []
        ],
    }


def numbers(project_id: str, project_name: str, payload: dict[str, Any], call_id: str,
            data_version: str | None) -> list[dict[str, Any]]:
    """Register entries (twin_api.sources.NumberEntry) read from one check_city answer."""

    def entry(number_id: str, value: Any, unit: str, text: str, path: str, digits: int | None) -> dict[str, Any]:
        shown = round(value, digits) if isinstance(value, float) and digits is not None else value
        if isinstance(shown, float) and digits == 0:
            shown = int(shown)
        return {
            "id": f"{project_id}.{number_id}",
            "value": shown,
            "unit": unit,
            "text": text,
            "verified": True,
            "call_id": call_id,
            "data_version": data_version,
            "source": {"kind": "tool", "tool": "check_city", "path": path, "raw": value},
        }

    out = []
    residents = payload.get("population_2025")
    if residents is not None:
        out.append(entry("today.population.residents", residents, "residents",
                         f"Residents of {project_name} in 2025 (GHSL), from check_city.",
                         "payload.population_2025", 0))
    hazard_check = payload.get("hazard_check") or {}
    if hazard_check.get("count") is not None:
        out.append(entry("today.hazards.meeting_threshold.count", hazard_check["count"], "hazards",
                         f"Hazards that reach the toolkit's threshold in {project_name}.",
                         "payload.hazard_check.count", None))
    for h in payload.get("hazards") or []:
        layer = h.get("layer")
        if not layer or not h.get("modelled"):
            continue
        title = HAZARD_TITLES.get(layer, layer)
        path = f"payload.hazards[layer={layer}]"
        if h.get("residents_in_zone") is not None:
            out.append(entry(f"today.{layer}.residents_in_zone", h["residents_in_zone"], "residents",
                             f"Residents in the {title} zone today.", f"{path}.residents_in_zone", 0))
        if h.get("built_m2_in_zone") is not None:
            out.append(entry(f"today.{layer}.built_m2_in_zone", h["built_m2_in_zone"], "m2",
                             f"Built surface in the {title} zone today.", f"{path}.built_m2_in_zone", 0))
        if h.get("zone_share") is not None:
            out.append(entry(f"today.{layer}.zone_share", h["zone_share"], "share",
                             f"Share of the boundary's area in the {title} zone.", f"{path}.zone_share", 4))
    coastal = payload.get("coastal") or {}
    if coastal.get("modelled") and coastal.get("level_m") is not None:
        out.append(entry("limits.flood_coast.level_m", coastal["level_m"], "m",
                         "Worst-case coastal water level used for the coastal flood zone.",
                         "payload.coastal.level_m", 2))
    return out
