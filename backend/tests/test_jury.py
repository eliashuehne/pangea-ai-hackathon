"""Jury dry run: a matching entry, a mismatch and a "cannot check" case for
every source kind, the script re-run in a sandbox, and the jury-style draw."""
import json
import sys

import pytest

from twin_api import jury

CALL = "aaaaaaaaaaaaaaaa"
CALL_NO_ARGS = "bbbbbbbbbbbbbbbb"
RAW_CALL = "cccccccccccccccc"

# Writes out/result.json next to its own repo copy: total = 2 + 3.
SCRIPT = """\
import json
from pathlib import Path
root = Path(__file__).resolve().parents[1]
(root / "out").mkdir(exist_ok=True)
(root / "out" / "result.json").write_text(json.dumps({"total": 2 + 3, "count": 2}))
"""


def call(cid, **extra):
    entry = {"call_id": cid, "tool": "check_city", "status": "finished",
             "data_version": "2026-12-02b", "args": {"ref": "x"},
             "response": {"ok": True, "payload": {"residents": 12.34, "sites": [{"n": 2}, {"n": 3}]}}}
    entry.update(extra)
    return entry


def toolkit(eid, value, path="payload.residents", cid=CALL, **src):
    return {"id": eid, "value": value, "unit": "residents", "text": "t.",
            "source": {"kind": "toolkit", "tool": "check_city", "call_id": cid, "path": path, **src}}


def script(eid, value, path, command="python3 -I scripts/make.py"):
    return {"id": eid, "value": value, "unit": "count", "text": "t.",
            "source": {"kind": "script", "script": "scripts/make.py", "command": command,
                       "inputs": [f"data/raw/{RAW_CALL}_grid.tif"], "call_ids": [RAW_CALL],
                       "step": "2 + 3.", "output": "out/result.json", "path": path}}


@pytest.fixture(autouse=True)
def private_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    (root / "data" / "raw").mkdir(parents=True)
    (root / "scripts").mkdir()
    (root / "out").mkdir()
    (root / "data" / "raw" / f"{RAW_CALL}_grid.tif").write_bytes(b"grid")
    (root / "scripts" / "make.py").write_text(SCRIPT)
    # the committed output was edited by hand: 6 instead of the 5 the script writes
    (root / "out" / "result.json").write_text(json.dumps({"total": 6, "count": 2}))
    (root / "README.md").write_text("About 12 residents.\n")
    log = [call(CALL), call(CALL_NO_ARGS, args=None), call(RAW_CALL, tool="export_grid")]
    (root / "data" / "calllog.jsonl").write_text("".join(json.dumps(c) + "\n" for c in log))
    return jury.Repo(root)


def write_register(repo, entries):
    repo.register.write_text(json.dumps({"numbers": entries}))
    return entries


def check(repo, entries, tmp_path, run_scripts=True):
    write_register(repo, entries)
    results, _runs = jury.check_entries(entries, entries, repo, run_scripts=run_scripts, jobs=2,
                                        python=sys.executable, sandbox_base=tmp_path,
                                        log=lambda _msg: None)
    return results


def test_toolkit_value_that_follows_from_the_logged_answer_is_ok(repo, tmp_path):
    entries = [toolkit("valencia.today.people.residents", 12.3, round=1),
               toolkit("valencia.today.sites.n_sum", 5, path="payload.sites|sum:n")]
    res = check(repo, entries, tmp_path)
    assert {r.status for r in res.values()} == {jury.OK}
    assert res["valencia.today.people.residents"].recomputed == 12.3


def test_toolkit_value_that_differs_is_a_mismatch(repo, tmp_path):
    res = check(repo, [toolkit("valencia.today.people.residents", 13, round=0)], tmp_path)
    r = res["valencia.today.people.residents"]
    assert (r.status, r.code) == (jury.MISMATCH, "value_differs")
    assert "re-computed 12" in r.reason


def test_receipt_missing_from_the_log_is_a_mismatch(repo, tmp_path):
    res = check(repo, [toolkit("valencia.today.people.residents", 12, cid="dddddddddddddddd")], tmp_path)
    assert res["valencia.today.people.residents"].code == "not_in_log"
    assert res["valencia.today.people.residents"].status == jury.MISMATCH


def test_call_without_logged_arguments_cannot_be_checked(repo, tmp_path):
    res = check(repo, [toolkit("valencia.today.people.residents", 12, cid=CALL_NO_ARGS)], tmp_path)
    r = res["valencia.today.people.residents"]
    assert (r.status, r.code) == (jury.CANNOT, "no_args")


def test_command_that_is_not_a_python_call_cannot_be_checked(repo, tmp_path):
    entry = script("valencia.bonus.model.precision_pct", 5, "total", command="see scripts/README.md")
    r = check(repo, [entry], tmp_path)["valencia.bonus.model.precision_pct"]
    assert (r.status, r.code) == (jury.CANNOT, "not_runnable")


def test_script_is_re_run_and_a_stale_output_file_is_a_mismatch(repo, tmp_path):
    entries = [script("valencia.plan.result.total", 6, "total"),   # matches only the edited file
               script("valencia.plan.result.count", 2, "count")]
    before = (repo.root / "out" / "result.json").read_text()
    res = check(repo, entries, tmp_path)
    total, count = res["valencia.plan.result.total"], res["valencia.plan.result.count"]
    assert (total.status, total.code) == (jury.MISMATCH, "value_differs")
    assert "re-computed 5" in total.reason
    assert count.status == jury.OK and "re-ran" in count.how
    # the working tree is untouched and no sandbox is left behind
    assert (repo.root / "out" / "result.json").read_text() == before
    assert not list(tmp_path.glob("jury-*"))


def test_script_not_re_run_cannot_be_checked(repo, tmp_path):
    res = check(repo, [script("valencia.plan.result.count", 2, "count")], tmp_path, run_scripts=False)
    assert res["valencia.plan.result.count"].code == "not_run"


def test_raw_input_without_logged_call_is_a_mismatch(repo, tmp_path):
    entry = script("valencia.plan.result.count", 2, "count")
    entry["source"]["inputs"] = ["data/raw/eeeeeeeeeeeeeeee_grid.tif"]
    (repo.root / "data" / "raw" / "eeeeeeeeeeeeeeee_grid.tif").write_bytes(b"grid")
    r = check(repo, [entry], tmp_path)["valencia.plan.result.count"]
    assert (r.status, r.code) == (jury.MISMATCH, "not_in_log")


def test_calc_is_re_derived_and_inherits_a_failing_input(repo, tmp_path):
    good = toolkit("valencia.today.people.residents", 12.3, round=1)
    bad = toolkit("valencia.today.people.other", 99, round=0)
    calc_ok = {"id": "valencia.today.people.double", "value": 24.6, "unit": "residents", "text": "t.",
               "source": {"kind": "calc", "expr": "2 * a", "inputs": {"a": good["id"]}, "round": 1}}
    calc_bad = {"id": "valencia.today.people.sum", "value": 111.3, "unit": "residents", "text": "t.",
                "source": {"kind": "calc", "expr": "a + b", "inputs": {"a": good["id"], "b": bad["id"]}}}
    res = check(repo, [good, bad, calc_ok, calc_bad], tmp_path)
    assert res[calc_ok["id"]].status == jury.OK
    assert (res[calc_bad["id"]].status, res[calc_bad["id"]].code) == (jury.MISMATCH, "input_mismatch")


def test_external_needs_a_url(repo, tmp_path):
    ext = {"id": "valencia.energy.grid.peak_mw", "value": 38272, "unit": "MW", "text": "t.",
           "source": {"kind": "external", "url": "https://example.org/report.pdf", "title": "Report"}}
    no_url = {"id": "valencia.energy.grid.demand_gwh", "value": 1, "unit": "GWh", "text": "t.",
              "source": {"kind": "external", "title": "Somewhere"}}
    res = check(repo, [ext, no_url], tmp_path)
    assert res[ext["id"]].status == jury.OK
    assert res[no_url["id"]].status == jury.MISMATCH


def test_parse_command_understands_the_fragment_forms():
    assert jury.parse_command("uv run python -m twin_api.plan.check (from backend/) --write-limits") \
        == ("backend", ("-m", "twin_api.plan.check", "--write-limits"))
    assert jury.parse_command("uv run python -m twin_api.plan.check --write-limits (from backend/)") \
        == ("backend", ("-m", "twin_api.plan.check", "--write-limits"))
    assert jury.parse_command("cd backend && python3 -m twin_api.systems.energy") \
        == ("backend", ("-m", "twin_api.systems.energy"))
    assert jury.parse_command("python3 -I scripts/grid_stats.py a.tif --json b.json") \
        == (".", ("-I", "scripts/grid_stats.py", "a.tif", "--json", "b.json"))
    for bad in ("see scripts/bonus/README.md", "python3 x.py > out.json", "python -m os"):
        with pytest.raises(jury.R.Problem):
            jury.parse_command(bad)


def test_draw_is_stratified_and_repeatable():
    entries = [{"id": f"valencia.{area}.x.n{i}", "source": {"kind": "external"}}
               for area in ("today", "shade", "green", "venue") for i in range(4)]
    readme = {"valencia.venue.x.n0"}
    picks = jury.draw(entries, 2, seed=7, in_readme=readme)
    assert picks == jury.draw(entries, 2, seed=7, in_readme=readme)
    by = {}
    for stratum, eid in picks:
        by.setdefault(stratum, []).append(eid.split(".")[1])
    assert by == {"hazard_proof": ["today"] * 2, "smart": ["shade"] * 2,
                  "sustainable": ["green"] * 2, "readme": ["venue"]}
    cats = lambda eid: jury.categories_of({"id": eid}, set())
    assert cats("valencia.plan_phases.x.n") == ["hazard_proof"]
    assert cats("valencia.green_access.x.n") == ["sustainable"]
    assert cats("valencia.energy.x.n") == ["smart", "sustainable"]
    assert cats("valencia.venue.x.n") == ["other"]


def test_main_exits_1_on_a_mismatch_and_writes_the_report(repo, tmp_path, capsys):
    write_register(repo, [toolkit("valencia.today.people.residents", 12, round=0),
                          toolkit("valencia.today.people.wrong", 13, round=0)])
    out = tmp_path / "report.json"
    rc = jury.main(["--all", "--json", str(out), "--sandbox-dir", str(tmp_path)], repo=repo)
    report = json.loads(out.read_text())
    assert rc == 1
    assert report["counts"] == {jury.OK: 1, jury.MISMATCH: 1, jury.CANNOT: 0}
    assert "Mismatch (1)" in capsys.readouterr().out
    write_register(repo, [toolkit("valencia.today.people.residents", 12, round=0)])
    assert jury.main(["--all", "--sandbox-dir", str(tmp_path)], repo=repo) == 0


def test_sandbox_without_copy_on_write_links_raw_and_copies_the_rest(repo, tmp_path, monkeypatch):
    monkeypatch.setattr(jury, "cow_supported", lambda _root, _base: False)
    res = check(repo, [script("valencia.plan.result.count", 2, "count")], tmp_path)
    assert res["valencia.plan.result.count"].status == jury.OK
    box = jury.make_sandbox(repo.root, tmp_path, cow=False)
    assert (box / "data" / "raw").is_symlink() and not (box / "scripts").is_symlink()
    assert (box / "data" / "calllog.jsonl").read_text() == repo.log.read_text()


def test_calc_note_uses_scaled_unrounded_inputs(repo, tmp_path):
    # register raw is the source value before scale: 12.34 residents -> 0.01234 thousand
    area = toolkit("valencia.today.people.thousands", 0.012, round=3, scale=0.001)
    area["raw"] = 12.34
    exact = {"id": "valencia.today.people.back", "value": 12, "unit": "residents", "text": "t.",
             "source": {"kind": "calc", "expr": "a * 1000", "inputs": {"a": area["id"]}, "round": 0}}
    res = check(repo, [area, exact], tmp_path)
    assert res[area["id"]].status == jury.OK and res[exact["id"]].status == jury.OK
    assert res[exact["id"]].notes == []
    exact["source"]["round"] = 1
    exact["value"] = 12.0
    res = check(repo, [area, exact], tmp_path)
    assert res[exact["id"]].notes == ["from the unrounded inputs the value is 12.3"]


def test_a_re_run_is_cached_until_an_input_changes(repo, tmp_path):
    entries = write_register(repo, [script("valencia.plan.result.total", 6, "total")])

    def run():
        res, runs = jury.check_entries(entries, entries, repo, python=sys.executable,
                                       sandbox_base=tmp_path, log=lambda _msg: None)
        return res["valencia.plan.result.total"], runs[0].cached

    first, cached = run()
    assert first.status == jury.MISMATCH and not cached
    second, cached = run()
    assert cached and second.reason == first.reason and "cached run" in second.how
    (repo.root / "scripts" / "make.py").write_text(SCRIPT.replace("2 + 3", "2 + 4"))
    third, cached = run()
    assert not cached and third.status == jury.OK
