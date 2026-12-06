"""REPO_ROOT follows TWIN_FIXTURE_ROOT, so the containers read the mounted checkout."""

import os
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]


def _repo_root(env: dict[str, str]) -> str:
    out = subprocess.run(
        [sys.executable, "-c", "from twin_api.paths import REPO_ROOT; print(REPO_ROOT)"],
        cwd=BACKEND, env={**os.environ, **env, "PYTHONPATH": str(BACKEND)},
        capture_output=True, text=True, check=True,
    )
    return out.stdout.strip()


def test_repo_root_defaults_to_the_checkout():
    env = {k: v for k, v in os.environ.items() if k != "TWIN_FIXTURE_ROOT"}
    out = subprocess.run(
        [sys.executable, "-c", "from twin_api.paths import REPO_ROOT; print(REPO_ROOT)"],
        cwd=BACKEND, env={**env, "PYTHONPATH": str(BACKEND)}, capture_output=True, text=True, check=True,
    )
    assert out.stdout.strip() == str(BACKEND.parent)


def test_repo_root_follows_twin_fixture_root(tmp_path):
    assert _repo_root({"TWIN_FIXTURE_ROOT": str(tmp_path)}) == str(tmp_path)
