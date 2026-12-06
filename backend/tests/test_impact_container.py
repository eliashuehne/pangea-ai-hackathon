"""The impact engine in the container layout of compose.yaml and backend/Dockerfile.

In the image the package lives in /app/backend/twin_api, and /app holds no data; the repo is
mounted read-only at /app/repo and TWIN_FIXTURE_ROOT points there. Since main dcc709c
REPO_ROOT follows TWIN_FIXTURE_ROOT, so the test also checks that it is the mounted checkout.
The test copies the package into the same layout under a temporary folder and runs the
functions behind the impact endpoints (model, objects, evaluate, optimize) in a fresh
interpreter that sees only that copy. Before the fix the state read plan/cells.csv,
systems/config.json and the call log under REPO_ROOT and failed with FileNotFoundError,
so every impact endpoint answered 500.
"""
import json
import os
import shutil
import subprocess
import sys

from twin_api.paths import REPO_ROOT

SCRIPT = r'''
import json
import sys
from pathlib import Path

backend, repo = Path(sys.argv[1]).resolve(), Path(sys.argv[2])
sys.path.insert(0, str(backend))

from twin_api import paths
from twin_api.impact.engine import evaluate, model_doc, objects_doc
from twin_api.impact.optimize import optimize
from twin_api.impact.state import get_state

# the layout of the image: /app holds none of the repo's data, and REPO_ROOT follows
# TWIN_FIXTURE_ROOT (main dcc709c), so it is the mounted checkout /app/repo
for rel in ("plan", "data", "systems", "features"):
    assert not (backend.parent / rel).exists(), rel
assert paths.REPO_ROOT == repo, paths.REPO_ROOT

s = get_state("valencia")
model = model_doc(s)
objects = objects_doc(s)
cell = next(i for i in s.cells if s.plan["res"][i] > 100 and not s.any_zone[i] and not s.edge[i])
evaluation = evaluate(s, {"actions": [{"id": "p", "kind": "place", "object_type": "park",
                                       "to": s.cell_polygon(cell), "size": 1}]})
optimization = optimize(s, {"object_type": "shelter", "size": 500, "top_k": 2, "min_separation_m": 500})
validated = False
try:  # the response models of the endpoints, where pydantic is installed
    from twin_api.impact import models as M
except ModuleNotFoundError:
    pass
else:
    M.ImpactModel.model_validate(model)
    M.ImpactObjects.model_validate(objects)
    M.Evaluation.model_validate(evaluation)
    M.Optimization.model_validate(optimization)
    validated = True
print(json.dumps({
    "root": str(s.root),
    "cells": model["grid"]["cells"],
    "objects": len(objects["objects"]),
    "residents": next(k["scenario"] for k in evaluation["kpis"] if k["key"] == "residents.total"),
    "relocated": evaluation["relocations"]["residents"],
    "candidates": len(optimization["candidates"]),
    "extent": optimization["suitability"]["extent"],
    "validated": validated,
}))
'''


def test_impact_engine_reads_the_fixture_root_in_the_container_layout(tmp_path):
    app = tmp_path / "app"
    backend = app / "backend"
    # COPY backend/twin_api ./twin_api (WORKDIR /app/backend)
    shutil.copytree(REPO_ROOT / "backend/twin_api", backend / "twin_api",
                    ignore=shutil.ignore_patterns("__pycache__"))
    # COPY contracts/examples/project.json /app/contracts/examples/project.json
    (app / "contracts/examples").mkdir(parents=True)
    shutil.copy(REPO_ROOT / "contracts/examples/project.json", app / "contracts/examples/project.json")
    # volumes: ./:/app/repo:ro
    repo = app / "repo"
    repo.symlink_to(REPO_ROOT, target_is_directory=True)
    script = tmp_path / "run_impact.py"
    script.write_text(SCRIPT, encoding="utf-8")

    env = {k: v for k, v in os.environ.items() if k not in ("TWIN_FIXTURE_ROOT", "DATABASE_URL")}
    env["TWIN_FIXTURE_ROOT"] = str(repo)  # compose.yaml: TWIN_FIXTURE_ROOT: /app/repo
    # -I: no PYTHONPATH, no user site and no script folder on sys.path, so only the copy is imported
    r = subprocess.run([sys.executable, "-I", str(script), str(backend), str(repo)], cwd=tmp_path,
                       env=env, capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stderr[-3000:]
    out = json.loads(r.stdout.strip().splitlines()[-1])
    assert out["root"] == str(repo)
    assert out["cells"] == 19219 and out["objects"] > 0
    assert out["residents"] == 860025 and out["relocated"] > 0
    assert out["candidates"] >= 1
    assert out["extent"][0] < 0 < out["extent"][2]
