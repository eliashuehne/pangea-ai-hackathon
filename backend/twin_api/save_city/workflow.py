"""Run registered city analyses in dependency order, checkpointing their results."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, ValidationError
from sqlalchemy.engine import Engine

from .compare import (
    BASE_VARIANT, COMPARISON_VERSION, VARIANTS, compare_drafts, has_alternative, index_steps,
)
from .evaluate import evaluate_step
from .models import Scene, SceneFeatures
from .nim import NIMUnavailable, choose_step, using_engine
from .readiness import inspect_city
from .snapshot import RevisionSource
from .store import SupersededAttempt, claim_attempt, fail_attempt, publish, save_checkpoint, validate_changes

log = logging.getLogger(__name__)
MAX_MODEL_DECISIONS = 3
PROPOSAL_ACTIONS = frozenset({"receive", "bridge_candidate", "harden_line", "park_candidate"})


class State(TypedDict):
    checkpoint: dict[str, Any]
    next_step: dict[str, Any] | None


def _step_result(engine: Engine, step: dict[str, Any], raw: dict[str, Any]) -> dict[str, Any]:
    key = step["key"]
    if raw["status"] not in {"completed", "limited", "skipped"}:
        raise ValueError(f"Unexpected result for {key}")
    result = {
        "key": key, "status": raw["status"], "reason": raw.get("reason"),
        "receipt_ids": sorted(set(raw.get("receipt_ids", []))), "outputs": raw.get("outputs", {}),
    }
    if raw.get("scene") and raw["status"] != "skipped":
        try:
            scene = Scene.model_validate(raw["scene"])
            if not scene.receipt_ids or not set(scene.receipt_ids).issubset(result["receipt_ids"]):
                raise ValueError("Scene evidence is missing from the result")
            changes = raw.get("changes")
            if changes is None and scene.mode == "plan":
                features = [feature for feature in scene.features.features
                            if feature.properties.get("action") in PROPOSAL_ACTIONS]
                changes = SceneFeatures(type="FeatureCollection", features=features)
            if changes is not None:
                collection = SceneFeatures.model_validate(changes)
                if collection.features:
                    result["changes"] = validate_changes(engine, collection).model_dump(mode="json")
        except (ValidationError, ValueError):
            log.warning("Rejected scene from Save the city evaluator %s", key)
            result.update(status="limited", reason="The scene failed geometry or evidence validation.", outputs={})
        else:
            result["scene"] = scene.model_dump(mode="json")
    return result


def make_graph(source: RevisionSource, project_id: str, revision: int,
               save: Callable[[dict[str, Any]], None]):
    """A bounded graph of readiness inspection, stage selection and deterministic evaluation."""

    def inspect(state: State) -> dict:
        checkpoint = state["checkpoint"]
        if "readiness" not in checkpoint:
            report = inspect_city(source, project_id, revision=revision)
            if report is None:
                raise ValueError("Pinned city revision is unavailable")
            if isinstance(report, BaseModel):
                report = report.model_dump(mode="json")
            checkpoint = {"readiness": report, "results": [], "model_decisions": 0}
            save(checkpoint)
        return {"checkpoint": checkpoint}

    def select_step(state: State) -> dict:
        checkpoint = state["checkpoint"]
        done = {result["key"] for result in checkpoint["results"]}
        pending = [step for step in checkpoint["readiness"]["steps"] if step["key"] not in done]
        skipped = [step for step in pending if step["status"] not in {"ready", "limited"}]
        if skipped:
            for step in skipped:
                checkpoint["results"].append(_step_result(source.engine, step, {
                    "status": "skipped", "reason": step["reason"], "receipt_ids": step.get("receipt_ids", []),
                }))
            done.update(step["key"] for step in skipped)
            pending = [step for step in pending if step["key"] not in done]
            save(checkpoint)
        if not pending:
            return {"checkpoint": checkpoint, "next_step": None}
        eligible = [step for step in pending if set(step["dependencies"]).issubset(done)]
        if not eligible:
            raise ValueError("Save the city steps contain unresolved dependencies")
        keyed = {step["key"]: step for step in eligible}
        active = checkpoint.get("active")
        if active not in keyed:
            active = eligible[0]["key"]
            if len(eligible) > 1 and checkpoint["model_decisions"] < MAX_MODEL_DECISIONS:
                with using_engine(source.engine):
                    active = choose_step(eligible)
                checkpoint["model_decisions"] += 1
        checkpoint["active"] = active
        save(checkpoint)
        return {"checkpoint": checkpoint, "next_step": keyed[active]}

    def evaluate(state: State) -> dict:
        checkpoint = state["checkpoint"]
        step = state["next_step"]
        assert step is not None
        prior = {result["key"]: result for result in checkpoint["results"]}
        raw = evaluate_step(source, project_id, revision, step["key"], prior=prior)
        checkpoint["results"].append(_step_result(source.engine, step, raw))
        checkpoint.pop("active", None)
        save(checkpoint)
        return {"checkpoint": checkpoint}

    def compare(state: State) -> dict:
        checkpoint = state["checkpoint"]
        if checkpoint.get("comparison_version") == COMPARISON_VERSION:
            return {"checkpoint": checkpoint}
        results = checkpoint["results"]
        if not has_alternative(results):
            checkpoint["comparison_version"] = COMPARISON_VERSION
            save(checkpoint)
            return {"checkpoint": checkpoint}
        baseline = index_steps(results)
        alternatives = checkpoint.setdefault("alternative_results", {})
        steps = index_steps(checkpoint["readiness"]["steps"])
        tested = {BASE_VARIANT: results}
        for variant, recompute in VARIANTS.items():
            if variant == "near_first" and not baseline.get("housing", {}).get("outputs", {}).get("moves"):
                continue
            if variant == "short_crossing" and not baseline.get("roads", {}).get("changes"):
                continue
            draft = alternatives.setdefault(variant, {})
            independent = {key: result for key, result in baseline.items() if key not in recompute}
            for key in recompute:
                if key not in baseline or steps[key]["status"] not in {"ready", "limited"}:
                    continue
                if key not in draft:
                    checkpoint["active"] = "compare-drafts"
                    save(checkpoint)
                    raw = evaluate_step(source, project_id, revision, key, prior={**independent, **draft}, variant=variant)
                    draft[key] = _step_result(source.engine, steps[key], raw)
                    save(checkpoint)
                if key == "housing" and draft[key]["outputs"].get("moves") == baseline[key]["outputs"].get("moves"):
                    break
                if key == "roads" and variant == "short_crossing" and draft[key].get("changes") == baseline[key].get("changes"):
                    break
            tested[variant] = [draft.get(result["key"], result) for result in results]
        comparison = compare_drafts(list(tested.items()))
        checkpoint["comparison"] = comparison
        checkpoint["comparison_version"] = COMPARISON_VERSION
        if comparison["selected"]:
            checkpoint["results"] = tested[comparison["selected"]]
        checkpoint.pop("alternative_results", None)
        checkpoint.pop("active", None)
        save(checkpoint)
        return {"checkpoint": checkpoint}

    graph = StateGraph(State)
    graph.add_node("inspect", inspect)
    graph.add_node("select", select_step)
    graph.add_node("evaluate", evaluate)
    graph.add_node("compare", compare)
    graph.add_edge(START, "inspect")
    graph.add_edge("inspect", "select")
    graph.add_conditional_edges("select", lambda state: "evaluate" if state["next_step"] else "compare",
                                {"evaluate": "evaluate", "compare": "compare"})
    graph.add_edge("evaluate", "select")
    graph.add_edge("compare", END)
    return graph.compile()


def run(engine: Engine, project_id: str, job_id: str, queue_id: int) -> None:
    attempt = claim_attempt(engine, project_id, job_id, queue_id)
    if not attempt:
        log.warning("Save the city attempt ignored: project=%s job=%s queue_id=%s did not claim queued row",
                    project_id, job_id, queue_id)
        return
    try:
        source = RevisionSource(engine, project_id, attempt.revision)
        graph = make_graph(source, project_id, attempt.revision,
                           lambda checkpoint: save_checkpoint(engine, job_id, queue_id, checkpoint))
        state = graph.invoke({"checkpoint": attempt.checkpoint, "next_step": None},
                             config={"recursion_limit": 60})
        checkpoint = state["checkpoint"]
        publish(engine, project_id, job_id, queue_id, bytes(attempt.baseline_commit),
                checkpoint["results"], comparison=checkpoint.get("comparison"))
    except SupersededAttempt:
        log.info("Ignoring superseded Save the city attempt %s", queue_id)
    except NIMUnavailable as exc:
        fail_attempt(engine, job_id, queue_id, str(exc))
        raise
    except Exception:
        fail_attempt(engine, job_id, queue_id, "The run stopped before publication. Retry to resume from its last checkpoint.")
        raise
