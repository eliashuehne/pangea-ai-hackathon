"""Command line of the impact model: named scenarios with fixed inputs, run through the
engine, written as results, register fragment and API examples.

    cd backend
    python3 -m twin_api.impact.cli list
    python3 -m twin_api.impact.cli evaluate --scenario wetland_sh_w_05_09_moved
    python3 -m twin_api.impact.cli optimize --scenario park_new_5ha
    python3 -m twin_api.impact.cli evaluate --request ../contracts/examples/impact-evaluate-request.json
    python3 -m twin_api.impact.cli run      # writes the three outputs below
    python3 -m twin_api.impact.cli check    # runs again, exit code 1 if an output differs
    python3 -m twin_api.register build && python3 -m twin_api.register check

Inputs: ``data/impact/scenarios.json`` (the scenarios, each one request to the engine) and
the repo files the engine reads, which ``run`` records while the engine runs and lists in
the results. Outputs:

* ``data/impact/scenario_results.json``: per scenario the exact request and the engine's
  answer, without the measured run time, with the changed cells and the suitability grid
  replaced by their count and sha256;
* ``data/numbers.d/impact.json``: one register entry per number of a scenario (source kind
  ``script``; ``register build`` reads each value back from the results);
* ``contracts/examples/impact-*.json``: the API examples, each the answer of one engine call,
  with the command and the scenario in the key ``_generated``.

The engine draws no random numbers, so it needs no seed: the same inputs give the same
results. ``check`` runs every scenario again and compares all three outputs, except the
measured run time (``elapsed_ms``).

Actions in a scenario are what the twin's planner sends (web/src/twin/planner/store.ts),
written in two short forms that this module expands the same way the planner does:

* ``{"move": "<object id>", "shift_cells": {"east": 3, "north": -2}}``: a drag of a plan
  object by whole cells (``withMove``: ``from`` the object's polygon, ``to`` the polygon
  shifted, ``fill_origin`` swap);
* ``{"apply_candidate": {"scenario": "<optimize scenario>", "rank": 1}}``: a click on an
  optimizer candidate (``applyCandidate``): a move of the object the optimizer placed, or a
  new object of the optimized type and size.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import os
import sys
from pathlib import Path

from ..paths import REPO_ROOT

SCENARIOS = "data/impact/scenarios.json"
RESULTS = "data/impact/scenario_results.json"
FRAGMENT = "data/numbers.d/impact.json"
EXAMPLES = "contracts/examples"
SCRIPT = "backend/twin_api/impact/cli.py"
RUN = "cd backend && python3 -m twin_api.impact.cli run"
AREA = "impact"
CITY = "valencia"

# Receipt of the population grid; register entries without a parameter of their own show it.
C_GRID = "6b9539797ece4388"

EXAMPLE_FILES = {
    "model": "impact-model.json",
    "objects": "impact-objects.json",
    "evaluate_request": "impact-evaluate-request.json",
    "evaluation": "impact-evaluation.json",
    "optimize_request": "impact-optimize-request.json",
    "optimization": "impact-optimization.json",
}


class ScenarioError(ValueError):
    """A scenario that cannot be built (unknown name, object or candidate)."""


# ---------------------------------------------------------------- reads of the engine

_RECORD = {"on": False, "paths": set()}
_HOOKED = [False]


def _hook(event: str, args: tuple) -> None:
    if event != "open" or not _RECORD["on"] or not args:
        return
    path, mode = args[0], args[1] if len(args) > 1 else None
    flags = args[2] if len(args) > 2 else 0
    if isinstance(mode, str) and any(c in mode for c in "wax+"):
        return
    if isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR):
        return
    if isinstance(path, int):
        return
    try:
        full = Path(os.fsdecode(os.fspath(path))).resolve()
        rel = full.relative_to(REPO_ROOT).as_posix()
    except (TypeError, ValueError, OSError):
        return
    if rel.endswith((".py", ".pyc")) or "__pycache__" in rel or rel.startswith(".git"):
        return
    _RECORD["paths"].add(rel)


class reads:
    """Context in which every repo file the process opens for reading is recorded
    (``sys.addaudithook``, event ``open``)."""

    def __enter__(self):
        if not _HOOKED[0]:
            sys.addaudithook(_hook)
            _HOOKED[0] = True
        _RECORD["on"] = True
        return _RECORD["paths"]

    def __exit__(self, *exc):
        _RECORD["on"] = False
        return False


# ---------------------------------------------------------------- scenarios

def load_scenarios(path: str | Path = SCENARIOS) -> dict:
    doc = json.loads((REPO_ROOT / path).read_text(encoding="utf-8"))
    names = [s["name"] for s in doc["scenarios"]]
    if len(set(names)) != len(names):
        raise ScenarioError(f"{path}: a scenario name appears twice")
    for s in doc["scenarios"]:
        if s.get("kind") not in ("evaluate", "optimize"):
            raise ScenarioError(f"scenario {s.get('name')}: kind must be evaluate or optimize")
        if not _NAME_OK(s["name"]):
            raise ScenarioError(f"scenario {s['name']}: name must be lower-case letters, digits and _")
    return doc


def _NAME_OK(name: str) -> bool:
    return bool(name) and all(c.islower() or c.isdigit() or c == "_" for c in name) and name[0].isalpha()


def default_weights() -> dict:
    """The planner's weights when the player moves no slider: 1 for every weighted group."""
    from .kpis import WEIGHTED
    return {g: 1.0 for g in WEIGHTED}


def js_round7(v: float) -> float:
    """``Math.round(v * 1e7) / 1e7`` as the planner rounds coordinates (half up)."""
    return math.floor(v * 1e7 + 0.5) / 1e7


def shift_geometry(geom: dict, dlon: float, dlat: float) -> dict:
    """The planner's ``translate`` (web/src/twin/planner/geometry.ts)."""
    def ring(r):
        return [[js_round7(lon + dlon), js_round7(lat + dlat)] for lon, lat in r]
    if geom["type"] == "Polygon":
        return {"type": "Polygon", "coordinates": [ring(r) for r in geom["coordinates"]]}
    if geom["type"] == "MultiPolygon":
        return {"type": "MultiPolygon", "coordinates": [[ring(r) for r in p] for p in geom["coordinates"]]}
    raise ScenarioError(f"cannot shift a {geom['type']}")


def build_request(state, scenario: dict, results: dict) -> dict:
    """The request body the planner would send for this scenario. ``results`` holds the
    answers of the scenarios run before (for ``apply_candidate``)."""
    from .engine import BASELINE
    req = copy.deepcopy(scenario.get("request") or {})
    req.setdefault("baseline", BASELINE["key"])  # the planner sends model.baseline.key
    req.setdefault("weights", default_weights())
    if scenario["kind"] == "optimize":
        for key, value in (("move_object_id", None), ("top_k", 5), ("min_separation_m", 500), ("exclude", None)):
            req.setdefault(key, value)
        if req.get("move_object_id") and req["move_object_id"] not in state.objects:
            raise ScenarioError(f"scenario {scenario['name']}: unknown object {req['move_object_id']}")
        order = ["baseline", "object_type", "size", "move_object_id", "weights", "top_k",
                 "min_separation_m", "exclude"]
        return {k: req[k] for k in order if k in req} | {k: v for k, v in req.items() if k not in order}
    actions = []
    for short in req.get("actions") or []:
        actions.append(expand_action(state, scenario["name"], short, actions, results))
    req["actions"] = actions
    req.setdefault("include_cells", True)
    order = ["baseline", "actions", "weights", "include_cells"]
    return {k: req[k] for k in order if k in req} | {k: v for k, v in req.items() if k not in order}


def _next_id(actions: list) -> str:
    n = 0
    for a in actions:
        digits = "".join(c for c in str(a.get("id") or "") if c.isdigit())
        n = max(n, int(digits) if digits else 0)
    return f"a{n + 1}"


def _move(obj_id: str, obj: dict, to: dict, actions: list) -> dict:
    return {"id": _next_id(actions), "kind": "move", "object_type": obj["type"], "object_id": obj_id,
            "from": obj["geometry"], "to": to, "fill_origin": "swap", "size": None}


def expand_action(state, name: str, short: dict, actions: list, results: dict) -> dict:
    if "move" in short:
        oid = short["move"]
        if oid not in state.objects:
            raise ScenarioError(f"scenario {name}: unknown object {oid}")
        shift = short.get("shift_cells") or {}
        east, north = int(shift.get("east", 0)), int(shift.get("north", 0))
        obj = state.objects[oid]
        to = shift_geometry(obj["geometry"], east * state.px, north * state.px)
        return _move(oid, obj, to, actions)
    if "apply_candidate" in short:
        ref = short["apply_candidate"]
        src = results.get(ref["scenario"])
        if src is None or src["kind"] != "optimize":
            raise ScenarioError(f"scenario {name}: optimize scenario {ref['scenario']} must run first")
        rank = int(ref.get("rank", 1))
        cand = next((c for c in src["answer"]["candidates"] if c["rank"] == rank), None)
        if cand is None:
            raise ScenarioError(f"scenario {name}: {ref['scenario']} has no candidate of rank {rank}")
        oreq = src["request"]
        if oreq.get("move_object_id"):
            oid = oreq["move_object_id"]
            return _move(oid, state.objects[oid], cand["geometry"], actions)
        return {"id": _next_id(actions), "kind": "place", "object_type": oreq["object_type"], "object_id": None,
                "from": None, "to": cand["geometry"], "fill_origin": None, "size": oreq["size"]}
    if "kind" in short:
        return dict(short, id=short.get("id") or _next_id(actions))
    raise ScenarioError(f"scenario {name}: unknown action {sorted(short)}")


# ---------------------------------------------------------------- engine calls

def get_engine_state(project_id: str = CITY):
    from . import kpis as K
    from .state import get_state
    root = os.environ.get("TWIN_FIXTURE_ROOT")
    if root and Path(root).resolve() != REPO_ROOT:
        # the outputs are the repo's register and examples, so the engine must read the repo's files
        raise ScenarioError(f"TWIN_FIXTURE_ROOT points to {root}, not to this repo ({REPO_ROOT}); unset it")
    state = get_state(project_id)
    if state is None:
        raise ScenarioError(f"project {project_id} has no plan cells")
    K.prepare(state)
    return state


def call_engine(state, kind: str, request: dict) -> dict:
    if kind == "evaluate":
        from .engine import evaluate
        return evaluate(state, copy.deepcopy(request))
    from .optimize import optimize
    return optimize(state, copy.deepcopy(request))


def run_scenarios(state, doc: dict, only: list[str] | None = None) -> dict:
    """Run the scenarios in file order. Returns name -> {kind, request, answer}."""
    results = {}
    wanted = set(only or [])
    needed = set(wanted)
    if wanted:  # an apply_candidate needs its optimize scenario
        for s in doc["scenarios"]:
            if s["name"] in wanted:
                for a in (s.get("request") or {}).get("actions") or []:
                    if "apply_candidate" in a:
                        needed.add(a["apply_candidate"]["scenario"])
    for s in doc["scenarios"]:
        if needed and s["name"] not in needed:
            continue
        req = build_request(state, s, results)
        results[s["name"]] = {"kind": s["kind"], "request": req, "answer": call_engine(state, s["kind"], req)}
    unknown = wanted - set(results)
    if unknown:
        raise ScenarioError(f"unknown scenario {', '.join(sorted(unknown))}")
    return results


def digest(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def stored_answer(kind: str, answer: dict) -> dict:
    """The answer as the results file keeps it: no run time; changed cells and the
    suitability grid as count and sha256."""
    out = copy.deepcopy(answer)
    if kind == "evaluate":
        out.pop("elapsed_ms", None)
        cells = out.pop("changed_cells", None)
        out["changed_cells_count"] = len(cells["features"]) if cells else None
        out["changed_cells_sha256"] = digest(cells) if cells else None
    else:
        out["method"].pop("elapsed_ms", None)
        data = out["suitability"].pop("data")
        out["suitability"]["data_sha256"] = hashlib.sha256(data.encode("ascii")).hexdigest()
    return out


# ---------------------------------------------------------------- results file

def results_doc(doc: dict, runs: dict, inputs: list[str]) -> dict:
    by_name = {s["name"]: s for s in doc["scenarios"]}
    receipts = sorted({c for r in runs.values() for c in r["answer"]["receipt_ids"]})
    return {
        "schema": 1,
        "project_id": doc.get("project_id", CITY),
        "command": RUN,
        "script": SCRIPT,
        "scenarios_file": SCENARIOS,
        "inputs": inputs,
        "call_ids": receipts,
        "note": ("Written by the command from real engine calls. The engine draws no random numbers, so the same "
                 "inputs give the same answers; 'cli check' runs every scenario again and compares. Not kept: the "
                 "measured run time (elapsed_ms); the changed cells and the suitability grid are kept as count "
                 "and sha256."),
        "scenarios": [
            {"name": name, "kind": r["kind"], "title": by_name[name].get("title", ""),
             "used_in": by_name[name].get("used_in", []), "request": r["request"],
             "answer": stored_answer(r["kind"], r["answer"])}
            for name, r in runs.items()
        ],
    }


# ---------------------------------------------------------------- register fragment

def _seg(key: str) -> str:
    return key.replace(".", "_").replace("-", "_").lower()


def _round_for(spec: dict | None, unit: str | None = None) -> int:
    if spec is not None:
        return int(spec["decimals"])
    return 4 if unit == "share" else 0


def fragment(state, results: dict, model: dict) -> dict:
    """Register entries for the numbers of every scenario in the results file."""
    from .locks import plan_name
    plan = plan_name(state)  # "plan v0e", from plan/plan_meta.json, so the texts follow the plan in plan/
    specs = {k["key"]: k for k in model["kpis"]}
    decimals = {sp["key"]: sp["decimals"] for sp in state._specs}
    labels = {g["key"]: g["label"] for g in model["groups"]}
    inputs = results["inputs"]
    # toolkit downloads the engine reads carry their call id in the file name
    raw_calls = sorted({Path(f).name.split("_", 1)[0] for f in inputs
                        if f.startswith("data/raw/") and len(Path(f).name.split("_", 1)[0]) == 16})
    entries = []

    def source(path, call_ids, step, nd):
        ids = list(dict.fromkeys(call_ids))  # order kept, duplicates dropped
        return {"kind": "script", "script": SCRIPT, "command": RUN, "inputs": inputs, "call_ids": ids,
                "step": step, "output": RESULTS, "path": path, "round": nd}

    def add(rid, value, unit, text, src, used_in, note=None):
        e = {"id": rid, "value": value, "unit": unit, "text": text, "source": src}
        if used_in:
            e["used_in"] = list(used_in)
        if note:
            e["note"] = note
        entries.append(e)

    def assumption_note(key):
        keys = specs.get(key, {}).get("assumption_keys") or []
        if not keys:
            return None
        return (f"Rests on the impact model's assumption{'s' if len(keys) > 1 else ''} {', '.join(keys)} "
                "(data/impact/assumptions.json; register area impact_assumptions).")

    def kpi_calls(key, scenario_receipts):
        own = specs.get(key, {}).get("receipt_ids") or []
        return list(own) + sorted((set(scenario_receipts) | set(raw_calls)) - set(own))

    def all_calls(scenario_receipts):
        return [C_GRID] + sorted((set(scenario_receipts) | set(raw_calls)) - {C_GRID})

    eval_step = ("engine.evaluate on the scenario's request (data/impact/scenarios.json, expanded as the planner "
                 "sends it): the actions change the plan's 100 m cells, displaced residents move by the plan's "
                 "rule, every parameter follows its module's rule.")
    opt_step = ("optimize.optimize on the scenario's request (data/impact/scenarios.json): suitability scan, "
                "footprint growth and swap search; each candidate is evaluated in full and dropped if it breaks "
                "a lock.")

    for sc in results["scenarios"]:
        name, kind, ans, used = sc["name"], sc["kind"], sc["answer"], sc.get("used_in") or []
        base = f"scenarios[name={name}].answer"
        what = sc.get("title") or name
        receipts = ans["receipt_ids"]
        if kind == "evaluate":
            unchanged = not sc["request"]["actions"]
            for k in ans["kpis"]:
                if k["effect"] == "unavailable":
                    continue
                key, sp = k["key"], specs[k["key"]]
                nd = decimals[key]
                label = sp["label"][0].lower() + sp["label"][1:]
                unit = sp["unit"]
                calls = kpi_calls(key, receipts)
                kp = f"{base}.kpis[key={key}]"
                if unchanged:
                    if k["today"] is not None:
                        add(f"{CITY}.{AREA}.baseline.{_seg(key)}.today", k["today"], unit,
                            f"{sp['label']} today, as the impact model reports it next to {plan}.",
                            source(f"{kp}.today", calls, eval_step + " Today's value.", nd), used,
                            assumption_note(key))
                    add(f"{CITY}.{AREA}.baseline.{_seg(key)}.plan", k["plan"], unit,
                        f"{sp['label']} in {plan}, the impact model's baseline.",
                        source(f"{kp}.plan", calls, eval_step + " The plan's value.", nd), used,
                        assumption_note(key))
                    continue
                if k["scenario"] == k["plan"] and not k["delta"]:
                    continue  # unchanged: the value is the baseline's plan value, the change 0
                add(f"{CITY}.{AREA}.{name}.{_seg(key)}.scenario", k["scenario"], unit,
                    f"{sp['label']} in the scenario: {what}.",
                    source(f"{kp}.scenario", calls, eval_step + " The scenario's value.", nd), used,
                    assumption_note(key))
                add(f"{CITY}.{AREA}.{name}.{_seg(key)}.delta", k["delta"], unit,
                    f"Change of {label} against {plan} in the scenario: {what}.",
                    source(f"{kp}.delta", calls, eval_step + " Scenario minus plan.", nd), used,
                    assumption_note(key))
                if k["delta_pct"] is not None and k["delta_pct"] != 0:
                    add(f"{CITY}.{AREA}.{name}.{_seg(key)}.delta_pct", k["delta_pct"], "%",
                        f"Change of {label} against {plan} in percent of the plan's value, in the scenario: {what}.",
                        source(f"{kp}.delta_pct", calls, eval_step + " 100 x (scenario - plan) / plan.", 2), used,
                        assumption_note(key))
            if unchanged:
                continue
            calls = all_calls(receipts)
            add(f"{CITY}.{AREA}.{name}.score.total", ans["score"]["total"], "points",
                f"Weighted score of the scenario against {plan}, one point per 1 % of the city: {what}.",
                source(f"{base}.score.total", calls, eval_step + " Score of docs/impact-model.md section 5 with "
                       "the scenario's weights.", 4), used)
            for g, v in ans["score"]["by_group"].items():
                if v is None:
                    continue
                add(f"{CITY}.{AREA}.{name}.score.{g}", v, "points",
                    f"Score of the group {labels.get(g, g).lower()} against {plan} in the scenario: {what}.",
                    source(f'{base}.score.by_group.{g}', calls, eval_step + " Mean of the group's scored "
                           "parameters, docs/impact-model.md section 5.", 4), used)
            rel = ans["relocations"]
            for field, unit, text in (
                    ("residents", "residents", "Residents the scenario makes move"),
                    ("mean_distance_m", "m", "Mean move distance of the residents the scenario makes move"),
                    ("max_distance_m", "m", "Longest move of a resident the scenario makes move")):
                add(f"{CITY}.{AREA}.{name}.relocations.{field}", rel[field], unit,
                    f"{text}, in the scenario: {what}.",
                    source(f"{base}.relocations.{field}", calls, eval_step + " Moves summed over the scenario.", 0),
                    used)
        else:
            calls = all_calls(receipts)
            add(f"{CITY}.{AREA}.{name}.candidates.count", len(ans["candidates"]), "candidates",
                f"Candidates the optimizer proposes, each keeping every lock, in the scenario: {what}.",
                source(f"{base}.candidates|len", calls, opt_step, 0), used)
            add(f"{CITY}.{AREA}.{name}.method.anchors_evaluated", ans["method"]["anchors_evaluated"], "cells",
                f"Anchor cells the optimizer scored for the suitability surface in the scenario: {what}.",
                source(f"{base}.method.anchors_evaluated", calls, opt_step, 0), used)
            for field in ("score_min", "score_max"):
                add(f"{CITY}.{AREA}.{name}.suitability.{field}", ans["suitability"]["encoding"][field], "points",
                    ("Lowest" if field == "score_min" else "Highest")
                    + f" score on the suitability surface (score_min is the 5th percentile), in the scenario: {what}.",
                    source(f"{base}.suitability.encoding.{field}", calls, opt_step, 4), used)
            for c in ans["candidates"]:
                r = c["rank"]
                cp = f"{base}.candidates[rank={r}]"
                add(f"{CITY}.{AREA}.{name}.rank{r}.score", c["score"], "points",
                    f"Weighted score against {plan} of the optimizer's candidate of rank {r} in the scenario: {what}.",
                    source(f"{cp}.score", calls, opt_step + " Score of docs/impact-model.md section 5.", 4), used)
                for d in c["kpi_deltas"]:
                    key = d["key"]
                    sp = specs[key]
                    label = sp["label"][0].lower() + sp["label"][1:]
                    add(f"{CITY}.{AREA}.{name}.rank{r}.{_seg(key)}_delta", d["delta"], sp["unit"],
                        f"Change of {label} against {plan} with the optimizer's candidate of rank {r}, in the "
                        f"scenario: {what}.",
                        source(f"{cp}.kpi_deltas[key={key}].delta", kpi_calls(key, receipts),
                               opt_step + " Scenario minus plan for the candidate.", decimals[key]), used,
                        assumption_note(key))
    return {"area": AREA, "numbers": entries}


# ---------------------------------------------------------------- API examples

def examples(state, runs: dict, doc: dict) -> dict:
    """name -> example document. Each comes from one engine call; ``_generated`` says which."""
    from .engine import model_doc, objects_doc
    ex = doc.get("examples") or {}
    ev, op = ex.get("evaluate"), ex.get("optimize")
    if ev not in runs or runs[ev]["kind"] != "evaluate":
        raise ScenarioError(f"{SCENARIOS}: examples.evaluate must name an evaluate scenario")
    if op not in runs or runs[op]["kind"] != "optimize":
        raise ScenarioError(f"{SCENARIOS}: examples.optimize must name an optimize scenario")

    def gen(call, scenario=None, extra=None):
        g = {"command": RUN, "engine_call": call}
        if scenario:
            g["scenario"] = scenario
            g["scenarios_file"] = SCENARIOS
        g["note"] = ("Written by the command from a real engine call; every value is the engine's answer. "
                     "elapsed_ms is the measured run time of that call and differs between runs.")
        if extra:
            g.update(extra)
        return g

    objs = objects_doc(state)
    seen, few = set(), []
    for o in objs["objects"]:
        if o["type"] not in seen:
            seen.add(o["type"])
            few.append(o)
    out = {
        "model": {"_generated": gen("engine.model_doc(state)")} | model_doc(state),
        "objects": {"_generated": gen("engine.objects_doc(state)", extra={
            "trimmed": f"objects: the first object of each type, {len(few)} of the {len(objs['objects'])} the "
                       "engine returns"})} | dict(objs, objects=few),
        "evaluate_request": {"_generated": gen("request of the scenario", ev)} | runs[ev]["request"],
        "evaluation": {"_generated": gen("engine.evaluate(state, request)", ev)} | runs[ev]["answer"],
        "optimize_request": {"_generated": gen("request of the scenario", op)} | runs[op]["request"],
        "optimization": {"_generated": gen("optimize.optimize(state, request)", op)} | runs[op]["answer"],
    }
    return out


def comparable(name: str, doc: dict) -> dict:
    """An example without the measured run time, for check."""
    d = copy.deepcopy(doc)
    if name == "evaluation":
        d.pop("elapsed_ms", None)
    if name == "optimization":
        d.get("method", {}).pop("elapsed_ms", None)
    return d


# ---------------------------------------------------------------- outputs

def dumps(obj, indent: int = 2) -> str:
    return json.dumps(obj, indent=indent, ensure_ascii=False) + "\n"


def text_of(rel: str, obj) -> str:
    """Fragments use one space of indentation, like the other files in data/numbers.d."""
    return dumps(obj, 1 if rel == FRAGMENT else 2)


def build_all(only_existing_state=None):
    """Run every scenario. Returns (results document, fragment, examples)."""
    from .engine import model_doc
    doc = load_scenarios()
    with reads() as seen:
        state = only_existing_state or get_engine_state(doc.get("project_id", CITY))
        runs = run_scenarios(state, doc)
        model = model_doc(state)
        ex = examples(state, runs, doc)
    inputs = sorted(set(seen) | {SCENARIOS})
    res = results_doc(doc, runs, inputs)
    frag = fragment(state, res, model)
    return res, frag, ex


def write_outputs(res: dict, frag: dict, ex: dict) -> list[str]:
    written = []
    kinds = {f"{EXAMPLES}/{EXAMPLE_FILES[k]}": k for k in ex}
    for rel, obj in [(RESULTS, res), (FRAGMENT, frag)] + [
            (f"{EXAMPLES}/{EXAMPLE_FILES[k]}", v) for k, v in ex.items()]:
        path = REPO_ROOT / rel
        text = text_of(rel, obj)
        if rel in kinds and path.exists():
            old = json.loads(path.read_text(encoding="utf-8"))
            if comparable(kinds[rel], old) == comparable(kinds[rel], obj):
                continue  # only the measured run time differs: keep the file
        if not path.exists() or path.read_text(encoding="utf-8") != text:
            path.write_text(text, encoding="utf-8")
            written.append(rel)
    return written


def compare_outputs(res: dict, frag: dict, ex: dict) -> list[str]:
    errors = []
    for rel, obj in ((RESULTS, res), (FRAGMENT, frag)):
        path = REPO_ROOT / rel
        if not path.exists():
            errors.append(f"{rel} is missing")
        elif path.read_text(encoding="utf-8") != text_of(rel, obj):
            errors.append(f"{rel} differs from a new run")
    for k, v in ex.items():
        rel = f"{EXAMPLES}/{EXAMPLE_FILES[k]}"
        path = REPO_ROOT / rel
        if not path.exists():
            errors.append(f"{rel} is missing")
            continue
        old = json.loads(path.read_text(encoding="utf-8"))
        if comparable(k, old) != comparable(k, v):
            errors.append(f"{rel} differs from a new run (elapsed_ms not compared)")
    return errors


# ---------------------------------------------------------------- printing

def _fmt(v, nd=0):
    if v is None:
        return "n/a"
    if isinstance(v, float) and nd:
        return f"{v:,.{nd}f}"
    return f"{v:,}" if isinstance(v, int) else f"{v:,.4g}"


def summary(kind: str, answer: dict) -> str:
    lines = []
    if kind == "evaluate":
        sc = answer["score"]
        lines.append(f"score {sc['total']} (" + ", ".join(f"{g} {v}" for g, v in sc["by_group"].items()
                                                           if v is not None) + ")")
        rel = answer["relocations"]
        lines.append(f"relocations: {rel['residents']:,} residents, mean {rel['mean_distance_m']:,} m, "
                     f"longest {rel['max_distance_m']:,} m")
        for k in answer["kpis"]:
            if k["effect"] in ("same", "unavailable"):
                continue
            lines.append(f"  {k['key']}: plan {k['plan']} -> scenario {k['scenario']} (delta {k['delta']}, "
                         f"{k['effect']})")
        for lk in answer["locks"]:
            lines.append(f"  lock {lk['key']}: {'ok' if lk['ok'] else 'BROKEN'}: {lk['detail']}")
    else:
        m = answer["method"]
        lines.append(f"{m['name']}: {m['anchors_evaluated']:,} anchors")
        for c in answer["candidates"]:
            deltas = ", ".join(f"{d['key']} {d['delta']}" for d in c["kpi_deltas"][:5])
            lines.append(f"  rank {c['rank']}: score {c['score']}; {deltas}")
        for n in answer.get("notes") or []:
            lines.append(f"  note: {n}")
    return "\n".join(lines)


# ---------------------------------------------------------------- main

def cmd_list(_ns) -> int:
    doc = load_scenarios()
    for s in doc["scenarios"]:
        print(f"{s['name']:32} {s['kind']:9} {','.join(s.get('used_in', [])):12} {s.get('title', '')}")
    return 0


def cmd_single(ns) -> int:
    kind = ns.cmd
    doc = load_scenarios()
    state = get_engine_state(doc.get("project_id", CITY))
    if ns.request:
        req = json.loads(Path(ns.request).read_text(encoding="utf-8"))
        req.pop("_generated", None)
        answer = call_engine(state, kind, req)
    else:
        if not ns.scenario:
            print("give --scenario <name> or --request <file>", file=sys.stderr)
            return 2
        runs = run_scenarios(state, doc, [ns.scenario])
        run = runs[ns.scenario]
        if run["kind"] != kind:
            print(f"scenario {ns.scenario} is an {run['kind']} scenario", file=sys.stderr)
            return 2
        req, answer = run["request"], run["answer"]
    if ns.json:
        print(dumps({"request": req, "answer": answer}), end="")
    else:
        print(summary(kind, answer))
    return 0


def cmd_run(_ns) -> int:
    res, frag, ex = build_all()
    written = write_outputs(res, frag, ex)
    print(f"{len(res['scenarios'])} scenarios, {len(frag['numbers'])} register entries; "
          + (f"written: {', '.join(written)}" if written else "all outputs were up to date"))
    if written:
        print("next: cd backend && python3 -m twin_api.register build && python3 -m twin_api.register check")
    return 0


def cmd_check(_ns) -> int:
    res, frag, ex = build_all()
    errors = compare_outputs(res, frag, ex)
    for e in errors:
        print("error:", e)
    print(f"{len(res['scenarios'])} scenarios run again; {len(errors)} differences")
    return 1 if errors else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m twin_api.impact.cli",
                                 description="Impact model scenarios: evaluate, optimize, write results and register")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="list the scenarios of data/impact/scenarios.json")
    for kind in ("evaluate", "optimize"):
        p = sub.add_parser(kind, help=f"{kind} one scenario (or a request file) and print the answer")
        p.add_argument("--scenario", help="scenario name in data/impact/scenarios.json")
        p.add_argument("--request", help="request body as a JSON file instead of a scenario")
        p.add_argument("--json", action="store_true", help="print request and full answer as JSON")
    sub.add_parser("run", help="run all scenarios; write results, register fragment and API examples")
    sub.add_parser("check", help="run all scenarios again and compare with the written outputs")
    ns = ap.parse_args(argv)
    try:
        return {"list": cmd_list, "evaluate": cmd_single, "optimize": cmd_single, "run": cmd_run,
                "check": cmd_check}[ns.cmd](ns)
    except ScenarioError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
