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


def test_bonus_register_counts_only_submitted_finds():
    import json

    from twin_api.calllog import calls_by_id, response

    root = BACKEND.parent
    register = json.loads((root / "data/numbers.json").read_text())
    count = next(row for row in register["numbers"] if row["id"] == "valencia.bonus.finds.count")
    submitted = json.loads((root / "data/bonus/valencia/finds.geojson").read_text())["features"]
    calls = calls_by_id()
    checked = []
    for call_id in count["source"]["call_ids"]:
        sites = response(calls[call_id])["payload"]["sites"]
        assert all(site["outside_boundary"] is False for site in sites)
        checked.extend(site["id"] for site in sites)
    assert sorted(checked) == sorted(f["properties"]["id"] for f in submitted)
    assert count["value"] == len(checked)


def test_a_project_gets_only_its_own_city_numbers():
    from twin_api.register import city_of, for_project

    numbers = [{"id": "valencia.today.flood_river.residents_in_zone"}, {"id": "karachi.city.population.residents"},
               {"id": "san_francisco.city.population.residents"}, {"id": "osm.amenities.hospital.count"}]
    assert city_of("karachi.city.population.residents") == "karachi"
    assert city_of("osm.amenities.hospital.count") is None
    assert [n["id"] for n in for_project(numbers, "valencia")] == [
        "valencia.today.flood_river.residents_in_zone", "osm.amenities.hospital.count"]
    assert [n["id"] for n in for_project(numbers, "san-francisco")] == [
        "san_francisco.city.population.residents", "osm.amenities.hospital.count"]
