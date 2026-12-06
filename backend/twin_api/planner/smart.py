"""LLM-driven smart planner: strategy specs, deterministic solver runs, trade-off summary (Phase 8)."""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Callable
from typing import Any

import httpx
from pydantic import ValidationError
from sqlalchemy import update
from sqlalchemy.engine import Engine

from ..history import query as history_query
from ..history.commits import BASELINE, PROPOSAL_PREFIX, Author, commit_state
from ..save_city.nim import PROVIDERS, get_llm_settings
from .evaluate import evaluate_proposal
from .models import ObjectiveWeights, Scorecard, StrategySpec
from .quick import solve_quick_plan

log = logging.getLogger(__name__)
ProgressCallback = Callable[[int, int, str, list[str]], None]


def default_strategies() -> list[StrategySpec]:
    """Deterministic fallback strategies when NVIDIA NIM is unconfigured or unavailable."""
    return [
        StrategySpec(
            id="managed-retreat",
            name="Managed retreat & flood buffer",
            focus="Remove everyone from hazard zones and convert vacated land into flood storage.",
            weights=ObjectiveWeights(hazard_exposure=1500.0, flood_storage=600.0, habitat_carbon=350.0),
            allow_brownfield_growth=False,
            favoured_freed_use="flood_storage",
            density_cap_multiplier=1.0,
            max_crossings=2,
            max_shelters=5,
            max_plantings=15,
        ),
        StrategySpec(
            id="transit-densify",
            name="Transit-oriented densification",
            focus="Concentrate receiving districts near rail and bus corridors with compact moves.",
            weights=ObjectiveWeights(transit_access=900.0, service_access=500.0, move_distance=1.5),
            allow_brownfield_growth=True,
            prefer_transit_corridors=True,
            density_cap_multiplier=1.25,
            max_move_m=12_000.0,
            favoured_freed_use="park",
            max_crossings=3,
            max_shelters=4,
            max_plantings=20,
        ),
        StrategySpec(
            id="heat-shade-equity",
            name="Heat, shade & shelter resilience",
            focus="Prioritize cool shade corridors, walkable parks, and dry evacuation shelters.",
            weights=ObjectiveWeights(heat_shade=800.0, park_access=600.0, connectivity=400.0),
            allow_brownfield_growth=True,
            favoured_freed_use="park",
            max_crossings=3,
            max_shelters=8,
            max_plantings=30,
        ),
        StrategySpec(
            id="clean-energy-green",
            name="Clean energy & habitat restoration",
            focus="Site solar power on safe vacated parcels and restore connected ecological corridors.",
            weights=ObjectiveWeights(clean_power=700.0, habitat_carbon=650.0, flood_storage=350.0),
            allow_brownfield_growth=True,
            favoured_freed_use="clean_power",
            max_crossings=2,
            max_shelters=5,
            max_plantings=20,
        ),
    ]


def _ask_nim(system_prompt: str, user_payload: Any, *, max_tokens: int = 900,
             engine: Engine | None = None, client: httpx.Client | None = None) -> str | None:
    provider_id, model = get_llm_settings(engine)
    spec = PROVIDERS[provider_id]
    key = os.environ.get(spec.env_key, "").strip()
    if not key:
        other = PROVIDERS["nous" if provider_id == "nvidia" else "nvidia"]
        other_key = os.environ.get(other.env_key, "").strip()
        if not other_key:
            return None
        spec, model, key = other, os.environ.get(other.env_model, "").strip() or other.default_model, other_key
    body: dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": json.dumps(user_payload, separators=(",", ":"))},
        ],
        "temperature": 0.2,
        "max_tokens": max_tokens,
    }
    if spec.id == "nvidia" and model == spec.default_model:
        body["chat_template_kwargs"] = {"enable_thinking": False}
    post = client.post if client else httpx.post
    try:
        resp = post(spec.endpoint, headers={"Authorization": f"Bearer {key}"}, json=body,
                    timeout=httpx.Timeout(spec.timeout_s, connect=3.0), follow_redirects=False)
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"]
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as exc:
        log.warning("Smart planner LLM call (%s) failed: %s", spec.id, exc)
        return None


def generate_strategy_specs(
    profile: dict[str, Any],
    *,
    engine: Engine | None = None,
    client: httpx.Client | None = None,
) -> list[StrategySpec]:
    """Ask the LLM for 3 to 5 structured strategy specs, falling back deterministically."""
    raw = _ask_nim(
        "You are a city resilience strategist. Read the city profile and readiness summary, then return a JSON object "
        "{\"strategies\": [...]} with 3 to 5 distinct StrategySpec items. Fields per item: id (slug), name, focus, "
        "allow_brownfield_growth (bool), prefer_transit_corridors (bool), density_cap_multiplier (0.8..1.4), "
        "favoured_freed_use (balanced|flood_storage|habitat|park|clean_power), max_move_m (number or null), "
        "max_crossings (0..5), max_shelters (0..10), max_plantings (0..35). Never invent city statistics.",
        profile,
        max_tokens=1100,
        engine=engine,
        client=client,
    )
    if raw:
        try:
            text = raw.strip()
            if text.startswith("```"):
                text = text.strip("`").lstrip("json").strip()
            parsed = json.loads(text)
            items = parsed.get("strategies") if isinstance(parsed, dict) else parsed
            if isinstance(items, list):
                specs: list[StrategySpec] = []
                seen: set[str] = set()
                for item in items[:5]:
                    spec = StrategySpec.model_validate(item)
                    if spec.id not in seen:
                        seen.add(spec.id)
                        specs.append(spec)
                if len(specs) >= 3:
                    return specs
        except (ValueError, ValidationError, TypeError) as exc:
            log.warning("Could not parse NIM strategy specs, using deterministic defaults: %s", exc)
    return default_strategies()


def _deterministic_explanation(results: list[tuple[StrategySpec, str, Scorecard]]) -> str:
    if not results:
        return "No strategy drafts were produced."
    best = max(results, key=lambda item: (item[2].compliant, item[2].overall_score))
    lines = [
        f"Compared {len(results)} deterministic strategy runs. Highest overall score: "
        f"{best[0].name} ({best[1]}) at {best[2].overall_score}/100."
    ]
    for spec, ref, sc in results:
        m = sc.metrics
        lines.append(
            f"- {spec.name} ({ref}): score {sc.overall_score}/100, moved {m.residents_moved:,}, "
            f"unplaced {m.unplaced_residents:,}, exposed {m.residents_exposed_before:,} -> {m.residents_exposed_after:,}, "
            f"mean move {m.mean_move_m or 0:.0f} m, green delta {m.green_delta_ha:+.1f} ha, "
            f"clean power {m.clean_power_mwp:.1f} MWp, flood storage {m.flood_storage_m3:,.0f} m3."
        )
    return "\n".join(lines)


def explain_tradeoffs(
    results: list[tuple[StrategySpec, str, Scorecard]],
    *,
    engine: Engine | None = None,
    client: httpx.Client | None = None,
) -> str:
    """Summarize verified scorecard trade-offs in plain language without inventing numbers."""
    payload = [
        {
            "ref": ref,
            "strategy": spec.name,
            "focus": spec.focus,
            "overall_score": sc.overall_score,
            "compliant": sc.compliant,
            "metrics": sc.metrics.model_dump(),
            "receipt_ids": sc.receipt_ids[:10],
        }
        for spec, ref, sc in results
    ]
    raw = _ask_nim(
        "Compare these deterministic city plan scorecards in plain language (3 to 6 concise sentences). "
        "Cite only the exact metrics provided; never invent or adjust any numbers.",
        payload,
        max_tokens=450,
        engine=engine,
        client=client,
    )
    return raw.strip() if raw and len(raw.strip()) > 20 else _deterministic_explanation(results)


def run_smart_planner(
    engine: Engine,
    project_id: str,
    revision: int,
    run_id: str,
    *,
    readiness: dict[str, Any],
    select_if_unset: bool = True,
    on_progress: ProgressCallback | None = None,
    client: httpx.Client | None = None,
) -> tuple[list[str], str]:
    """Generate 3-5 strategy specs, solve each deterministically, score, and explain trade-offs."""
    def emit(idx: int, total: int, label: str, refs: list[str]) -> None:
        if on_progress:
            on_progress(idx, total, label, refs)

    emit(1, 7, "Step 1 of 7: Reading city profile & writing strategy specs", [])
    profile = {
        "project_id": project_id,
        "revision": revision,
        "objectives": readiness.get("objectives", {}),
        "coverage": readiness.get("coverage"),
    }
    specs = generate_strategy_specs(profile, engine=engine, client=client)
    total_steps = len(specs) + 2  # step 1: specs, steps 2..N+1: solve each, final: compare & explain

    solved: list[tuple[StrategySpec, str, Scorecard]] = []
    refs_out: list[str] = []
    short_run = run_id[:8]
    for i, spec in enumerate(specs, start=1):
        emit(i + 1, total_steps, f"Step {i + 1} of {total_steps}: {spec.name}", list(refs_out))
        branch = f"{PROPOSAL_PREFIX}smart-{short_run}-{i}"
        branch_name, _, sc = solve_quick_plan(
            engine,
            project_id,
            revision,
            branch=branch,
            spec=spec,
            select_if_unset=select_if_unset and i == 1,
        )
        refs_out.append(branch_name)
        solved.append((spec, branch_name, sc))

    emit(total_steps, total_steps, f"Step {total_steps} of {total_steps}: Explaining strategy trade-offs", list(refs_out))
    explanation = explain_tradeoffs(solved, engine=engine, client=client)
    ranked = sorted(enumerate(solved), key=lambda item: (item[1][2].overall_score, item[0]), reverse=True)
    return [branch for _, (_, branch, _) in ranked], explanation
