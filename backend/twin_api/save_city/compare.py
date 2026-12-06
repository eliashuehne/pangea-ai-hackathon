"""Compare a bounded set of whole-city drafts on the same stored baseline."""

from __future__ import annotations

from math import isfinite
from typing import Any

BASE_VARIANT = "balanced"
VARIANTS = {
    "near_first": ("housing", "roads", "parks", "stress_test"),
    "short_crossing": ("roads", "parks", "stress_test"),
}
LABELS = {
    BASE_VARIANT: "Farthest origins first",
    "near_first": "Nearest origins first",
    "short_crossing": "Crossing with less flood exposure",
}
COMPARISON_VERSION = 1
METRICS = (
    ("unplaced_residents", "Fewer residents left unplaced", -1),
    ("unknown_residents", "Fewer residents with unknown hazard coverage", -1),
    ("residents_connected", "More residents connected in the modeled flood", 1),
    ("residents_with_flood_park_access", "More residents with modeled park access in the flood", 1),
    ("residents_with_park_access", "More residents with modeled access to the proposed park", 1),
    ("mean_move_m", "Shorter average moves", -1),
    ("crossing_exposed_m", "Less crossing length exposed to modeled flooding", -1),
)


def _metric(value: Any) -> float | None:
    if type(value) in (int, float) and isfinite(value):
        return round(value)
    return None


def index_steps(results: list[dict]) -> dict[str, dict]:
    return {result["key"]: result for result in results}


def draft_summary(variant: str, results: list[dict]) -> dict:
    steps = index_steps(results)
    housing = steps.get("housing", {}).get("outputs", {})
    roads = steps.get("roads", {}).get("outputs", {})
    parks = steps.get("parks", {}).get("outputs", {})
    stress = steps.get("stress_test", {}).get("outputs", {})
    exposure = stress.get("exposure", {})
    regressions = [
        hazard for hazard, result in exposure.items()
        if _metric(result.get("before")) is not None
        and _metric(result.get("after")) is not None
        and result["after"] > result["before"]
    ]
    proposal = any(step.get("changes") for step in results)
    unplaced = _metric(housing.get("unplaced_residents"))
    unknown = _metric(housing.get("unknown_residents"))
    return {
        "id": variant,
        "label": LABELS[variant],
        "status": "rejected" if not proposal or regressions else
                  "partial" if housing.get("fully_relocated") is not True or not exposure else "modeled",
        "reason": "No verified proposal changes." if not proposal else
                  "Modeled exposure increased in at least one hazard." if regressions else None,
        "metrics": {
            "unplaced_residents": unplaced,
            "unknown_residents": unknown,
            "residents_connected": _metric(roads.get("largest_component_with_crossing")),
            "residents_with_flood_park_access": _metric(parks.get("residents_with_modeled_flood_walk")),
            "residents_with_park_access": _metric(parks.get("residents_with_modeled_walk")),
            "mean_move_m": _metric(housing.get("mean_move_m")),
            "crossing_exposed_m": _metric(roads.get("crossing_exposed_m")),
        },
        "exposure_regressions": regressions,
        "receipt_ids": sorted({rid for result in results for rid in result.get("receipt_ids", [])}),
    }


def compare_drafts(drafts: list[tuple[str, list[dict]]]) -> dict:
    candidates = [draft_summary(variant, results) for variant, results in drafts]
    eligible = [candidate for candidate in candidates if candidate["status"] != "rejected"]
    shared = [
        (key, label, direction) for key, label, direction in METRICS
        if eligible and all(candidate["metrics"][key] is not None for candidate in eligible)
    ]

    def score(candidate):
        return (
            candidate["status"] == "modeled",
            *(direction * candidate["metrics"][key] for key, _, direction in shared),
        )

    # max returns the first tied entry, so an equivalent alternate keeps the original strategy.
    winner = max(eligible, key=score) if eligible else None
    decision = "The leading drafts tied on the measured results. The earlier tested draft was retained."
    if not winner:
        decision = "No draft passed the comparison checks."
    elif len(eligible) == 1:
        decision = "This was the only draft that passed the comparison checks."
    else:
        runner_up = max((candidate for candidate in eligible if candidate is not winner), key=score)
        if winner["status"] != runner_up["status"]:
            decision = "The selected draft placed all modeled moves without unresolved hazard coverage."
        else:
            for key, label, _ in shared:
                if winner["metrics"][key] != runner_up["metrics"][key]:
                    decision = f"The first difference in the ranking was {label.lower()}."
                    break
    return {
        "selected": winner["id"] if winner else None,
        "decision": decision,
        "priorities": [
            "Exclude drafts without verified changes or with a measured hazard exposure increase",
            "Prefer a draft with all modeled moves placed and covered",
            *(label for _, label, _ in shared),
        ],
        "candidates": candidates,
    }


def has_alternative(results: list[dict]) -> bool:
    steps = index_steps(results)
    return bool(steps.get("housing", {}).get("outputs", {}).get("moves")
                or steps.get("roads", {}).get("changes"))
