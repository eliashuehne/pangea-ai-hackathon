"""The register and the plan must stay consistent with the call log.

Runs the same checks the README asks for before a push:
`uv run python -m twin_api.register check` and
`uv run python -m twin_api.plan.check --require-receipts` (both from backend/).
A number without a receipt in data/calllog.jsonl, or a plan district without
its read_sites answer, fails the test.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]


def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", *args], cwd=BACKEND,
                          capture_output=True, text=True, timeout=600)


def test_register_check():
    r = _run("twin_api.register", "check")
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr[-4000:]
    assert " 0 errors" in r.stdout, r.stdout[-4000:]


def test_plan_check_requires_receipts():
    r = _run("twin_api.plan.check", "--require-receipts")
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr[-4000:]
