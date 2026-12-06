"""Jury dry run: re-compute register numbers the way the jury will.

The jury draws five numbers per category from the call log and re-computes
them; one invented or wrong number sets the category to zero (Hazard-proof 30,
Smart 15, Sustainable 15). `twin_api.register check` reads every value at its
source path. This check goes one step further and re-derives the value:

  toolkit   the receipt call is in data/calllog.jsonl, finished, with tool and
            arguments logged (so the jury can replay it); the value at the path
            of the logged answer, after scale and round, equals the register
            value. Several calls: every call is read and combined.
  script    the command is re-run in a copy-on-write sandbox of the working
            tree, so a stale or hand-edited output file shows up; the value at
            the path of the fresh output must equal the register value. Input
            files in data/raw/ named by a call id need that call in the log.
  calc      re-derived from the register values of its inputs, each of which
            is checked in turn.
  external  a source URL and title are present; the figure itself is read by a
            person, not by code.

Every entry ends as "ok", "mismatch" (the jury would find a different number
or no receipt) or "cannot check" (with the reason, for example a command that
is not a Python call). Exit code 1 on any mismatch; --strict also on "cannot
check".

Usage (from backend/):
  uv run python -m twin_api.jury --all [--json report.json]
  uv run python -m twin_api.jury --sample 5 --seed 20261206
  uv run python -m twin_api.jury valencia.today.flood_river   (ids or prefixes)
Options: --no-run (skip script re-runs), --fresh (ignore the cache of earlier
re-runs), --jobs N, --timeout S, --strict, --sandbox-dir DIR.

A finished re-run is cached in ~/.cache/twin_api_jury (or $XDG_CACHE_HOME)
under a digest of every input file, the command and the interpreter, so a
second check of an unchanged tree takes seconds.

Reads data/numbers.json (what the jury sees), data/calllog.jsonl and README.md;
never writes into the working tree. Standard library only.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import csv
import hashlib
import json
import os
import random
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import register as R
from .paths import REPO_ROOT

OK, MISMATCH, CANNOT = "ok", "mismatch", "cannot check"

# Which register areas each scoring category draws from (PANGEAI_CHALLENGE.md,
# scoring table). Energy counts for both Smart (one of the four systems) and
# Sustainable (clean energy placed by the solar and wind atlas). An area
# <name>_<part> (plan_phases, green_access) counts like <name>.
CATEGORIES = {
    "hazard_proof": ("today", "plan", "city", "limits", "network", "features"),
    "smart": ("energy", "transit", "shade", "shelters", "cool_refuges"),
    "sustainable": ("energy", "green"),
}
STRATA = ("hazard_proof", "smart", "sustainable", "readme")

RAW_INPUT = re.compile(r"^data/raw/([0-9a-f]{16})_")
LAUNCHER = {"uv", "run", "python", "python3", "--locked"}
SHELL_CHARS = {"|", ">", ">>", "<", ";", "&&", "||", "&"}
# Left out of a sandbox: version control, local environments and the frontend.
SKIP_COPY = {".git", ".claude", "node_modules", ".venv", "dist", "__pycache__",
             ".pytest_cache", "pangeai-video", "web"}


# ---------------------------------------------------------------- inputs

@dataclass
class Repo:
    root: Path = REPO_ROOT

    @property
    def log(self) -> Path:
        return self.root / "data" / "calllog.jsonl"

    @property
    def register(self) -> Path:
        return self.root / "data" / "numbers.json"

    @property
    def readme(self) -> Path:
        return self.root / "README.md"


def load_calls(path: Path) -> dict:
    """call_id -> first logged entry with that id."""
    calls: dict = {}
    if not path.exists():
        return calls
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        entry = json.loads(line)
        cid = entry.get("call_id")
        if cid and cid not in calls:
            calls[cid] = entry
    return calls


def load_output(path: Path):
    """JSON, GeoJSON, or CSV as a list of rows (as register.load_output)."""
    if path.suffix == ".csv":
        with open(path, encoding="utf-8", newline="") as fh:
            return [{k: R.as_number(v) for k, v in row.items()} for row in csv.DictReader(fh)]
    return json.loads(path.read_text(encoding="utf-8"))


def area_of(entry: dict) -> str:
    parts = str(entry.get("id", "")).split(".")
    return parts[1] if len(parts) > 1 else ""


def fragment_of(entry: dict) -> str:
    return f"data/numbers.d/{area_of(entry)}.json"


def readme_ids(entries: list, readme_text: str) -> set:
    """Entries the README shows: used_in readme, or the only register entry
    whose value equals a number in the README prose at its precision."""
    ids = {e["id"] for e in entries if "readme" in (e.get("used_in") or [])}
    numeric = [e for e in entries if R.is_number(e.get("value"))]
    for _tok, val, dec, _line in R.readme_numbers(readme_text):
        hits = [e["id"] for e in numeric if R.matches(val, dec, e["value"])]
        if len(hits) == 1:
            ids.add(hits[0])
    return ids


def categories_of(entry: dict, in_readme: set) -> list:
    area = area_of(entry)
    cats = [c for c, areas in CATEGORIES.items()
            if any(area == a or area.startswith(a + "_") for a in areas)]
    if entry["id"] in in_readme:
        cats.append("readme")
    return cats or ["other"]


# ---------------------------------------------------------------- results

@dataclass
class Result:
    id: str
    status: str
    code: str
    how: str = ""
    reason: str = ""
    recomputed: object = None
    notes: list = field(default_factory=list)

    def as_dict(self, entry: dict, cats: list) -> dict:
        src = entry.get("source") or {}
        cids = src.get("call_ids") or ([src["call_id"]] if src.get("call_id") else [])
        return {
            "id": self.id, "area": area_of(entry), "file": fragment_of(entry),
            "categories": cats, "kind": src.get("kind"),
            "value": entry.get("value"), "unit": entry.get("unit"),
            "status": self.status, "code": self.code, "how": self.how,
            "reason": self.reason, "recomputed": self.recomputed,
            "call_ids": cids, "receipt": entry.get("call_id"), "notes": self.notes,
        }


def compare(entry: dict, raw, src: dict, how: str, notes: list | None = None) -> Result:
    """Shape the re-computed raw value like the register and compare."""
    value = entry.get("value")
    notes = list(notes or [])
    if value is None:
        return Result(entry["id"], MISMATCH, "no_value", how,
                      "the register entry has no value", raw, notes)
    got, _nd = R.shaped(raw, src, value)
    if R.same(value, got):
        return Result(entry["id"], OK, "ok", how, "", got, notes)
    detail = f" (raw {raw!r})" if R.is_number(raw) and raw != got else ""
    return Result(entry["id"], MISMATCH, "value_differs", how,
                  f"register {R.fmt(value)}, re-computed {R.fmt(got)}{detail}", got, notes)


# ---------------------------------------------------------------- toolkit

def logged_answer(call: dict):
    resp = call.get("response")
    if isinstance(resp, str):
        try:
            resp = json.loads(resp)
        except ValueError:
            return None
    return resp


def check_toolkit(entry: dict, calls: dict) -> Result:
    eid, src = entry["id"], entry["source"]
    cids = src.get("call_ids") or ([src["call_id"]] if src.get("call_id") else [])
    path = src.get("path")
    if not cids or not path:
        return Result(eid, CANNOT, "no_path", reason="the toolkit source names no call_id or no path")
    notes, vals = [], []
    for cid in cids:
        call = calls.get(cid)
        if call is None:
            return Result(eid, MISMATCH, "not_in_log",
                          reason=f"call {cid} is not in data/calllog.jsonl: the jury finds no receipt")
        if src.get("tool") and call.get("tool") != src["tool"]:
            return Result(eid, MISMATCH, "tool_differs",
                          reason=f"call {cid} is a {call.get('tool')} call, the register says {src['tool']}")
        if call.get("status") not in (None, "finished"):
            return Result(eid, CANNOT, "call_status", reason=f"call {cid} has status {call.get('status')}")
        resp = logged_answer(call)
        if not isinstance(resp, dict):
            return Result(eid, CANNOT, "no_answer", reason=f"call {cid} has no logged answer")
        if resp.get("pending"):
            return Result(eid, CANNOT, "pending", reason=f"call {cid} still has pending parts")
        if not isinstance(call.get("args"), dict):
            return Result(eid, CANNOT, "no_args",
                          reason=f"call {cid} has no logged arguments: the jury cannot replay it")
        if entry.get("data_version") and call.get("data_version") not in (None, entry["data_version"]):
            notes.append(f"call {cid} has data version {call.get('data_version')}, "
                         f"the entry {entry['data_version']}")
        root, sub = (call["args"], path[5:]) if path.startswith("args.") else (resp, path)
        try:
            vals.append(R.resolve(root, sub))
        except R.Problem as exc:
            return Result(eid, MISMATCH, "no_value_at_path", reason=f"call {cid}: {exc}")
    if path.startswith("args."):
        notes.append("the value is read from the call's own arguments, not from its answer")
    if len(vals) == 1:
        raw = vals[0]
        how = f"{src.get('tool')} call {cids[0]}, answer at {path}"
    else:
        across = src.get("across", "sum")
        if across not in ("sum", "max", "min") or not all(R.is_number(v) for v in vals):
            return Result(eid, CANNOT, "combine",
                          reason="several calls need numbers and across = sum, max or min")
        raw = {"sum": sum, "max": max, "min": min}[across](vals)
        how = f"{across} of {path} over {len(cids)} {src.get('tool')} calls"
    return compare(entry, raw, src, how, notes)


# ---------------------------------------------------------------- external

def check_external(entry: dict) -> Result:
    eid, src = entry["id"], entry["source"]
    url = str(src.get("url") or "")
    if not url.startswith(("https://", "http://")):
        return Result(eid, MISMATCH, "no_url",
                      reason="the external source has no URL: the jury cannot find the figure")
    if entry.get("value") is None:
        return Result(eid, MISMATCH, "no_value", reason="the external entry has no value")
    notes = [] if src.get("title") else ["the external source has no title"]
    return Result(eid, OK, "url_present", how=f"source URL present: {url}",
                  recomputed=entry.get("value"), notes=notes)


# ---------------------------------------------------------------- calc

def check_calc(entry: dict, by_id: dict, check) -> Result:
    eid, src = entry["id"], entry["source"]
    env, env_raw = {}, {}
    for name, ref in (src.get("inputs") or {}).items():
        dep = by_id.get(ref)
        if dep is None:
            return Result(eid, MISMATCH, "input_missing", reason=f"input {ref} is not in the register")
        res = check(dep)
        if res.status == MISMATCH:
            return Result(eid, MISMATCH, "input_mismatch", reason=f"input {ref}: {res.reason}")
        if res.status == CANNOT:
            return Result(eid, CANNOT, "input_cannot", reason=f"input {ref} cannot be checked: {res.reason}")
        env[name] = dep.get("value")
        raw = dep.get("raw")  # the source value before scale and round
        env_raw[name] = (raw * (dep.get("source") or {}).get("scale", 1)
                         if R.is_number(raw) else dep.get("value"))
    try:
        raw = R.calc(src.get("expr", ""), env)
        raw_unrounded = R.calc(src.get("expr", ""), env_raw)
    except (R.Problem, ZeroDivisionError, TypeError) as exc:
        return Result(eid, CANNOT, "calc_error", reason=str(exc))
    notes = []
    alt, _ = R.shaped(raw_unrounded, src, entry.get("value"))
    if entry.get("value") is not None and not R.same(alt, entry["value"]):
        notes.append(f"from the unrounded inputs the value is {R.fmt(alt)}")
    how = f"{src.get('expr')} with " + ", ".join(f"{k} = {R.fmt(v)}" for k, v in env.items())
    return compare(entry, raw, src, how, notes)


# ---------------------------------------------------------------- scripts

def parse_command(command: str) -> tuple[str, tuple]:
    """(cwd, argv after the interpreter) of a Python call; cwd is "backend" or ".".

    Understands the forms the fragments use: "uv run python -m twin_api.x
    (from backend/) --flag", "cd backend && python3 -m twin_api.x" and
    "python3 -I scripts/x.py args". Anything else raises register.Problem.
    """
    text = command or ""
    from_backend = "(from backend/)" in text
    text = text.replace("(from backend/)", " ")
    m = re.match(r"^\s*cd\s+backend\s*&&", text)
    if m:
        from_backend, text = True, text[m.end():]
    try:
        tokens = shlex.split(text)
    except ValueError as exc:
        raise R.Problem(f"cannot read the command: {exc}") from None
    if SHELL_CHARS & set(tokens):
        raise R.Problem("the command uses shell operators")
    if "-m" in tokens:
        i = tokens.index("-m")
        if i + 1 >= len(tokens) or any(t not in LAUNCHER for t in tokens[:i]):
            raise R.Problem("the command is not a plain python -m call")
        module = tokens[i + 1]
        if not module.startswith("twin_api."):
            raise R.Problem(f"module {module} is not in backend/twin_api")
        return "backend", tuple(["-m", module] + tokens[i + 2:])
    for i, tok in enumerate(tokens):
        if tok.endswith(".py"):
            head = [t for t in tokens[:i] if t not in LAUNCHER]
            if any(t != "-I" for t in head):
                raise R.Problem("the command is not a plain python call")
            return ("backend" if from_backend else "."), tuple(head + tokens[i:])
    raise R.Problem("the command is not a Python module or file")


def _cow_copy(srcs: list, dst: Path) -> bool:
    """Clone files and folders with copy-on-write; False when unsupported."""
    if not srcs:
        return True
    if sys.platform == "darwin":
        cmd = ["cp", "-c", "-R"]
    elif sys.platform.startswith("linux"):
        cmd = ["cp", "-R", "--reflink=always"]
    else:
        return False
    proc = subprocess.run(cmd + [str(s) for s in srcs] + [str(dst) + "/"],
                          capture_output=True, text=True)
    return proc.returncode == 0


def make_sandbox(root: Path, base: Path, cow: bool) -> Path:
    """A private copy of the working tree in which a command may write freely.

    With copy-on-write the copy takes no disk space. Without it, data/raw (the
    large toolkit downloads, never written) is linked and the rest copied.
    """
    sandbox = Path(tempfile.mkdtemp(prefix="jury-", dir=base))

    def fill(src: Path, dst: Path):
        batch = []
        for child in sorted(src.iterdir()):
            if child.name in SKIP_COPY:
                continue
            nested = child.is_dir() and not child.is_symlink() and (
                any((child / s).exists() for s in SKIP_COPY)
                or (not cow and child == root / "data"))
            if nested:
                (dst / child.name).mkdir()
                fill(child, dst / child.name)
            elif not cow and child == root / "data" / "raw":
                (dst / "raw").symlink_to(child, target_is_directory=True)
            else:
                batch.append(child)
        if cow:
            if not _cow_copy(batch, dst):
                raise OSError("copy-on-write copy failed")
        else:
            for child in batch:
                if child.is_dir():
                    shutil.copytree(child, dst / child.name, symlinks=True,
                                    ignore=shutil.ignore_patterns(*SKIP_COPY))
                else:
                    shutil.copy2(child, dst / child.name)

    fill(root, sandbox)
    return sandbox


def cow_supported(root: Path, base: Path) -> bool:
    files = [p for p in sorted(root.iterdir()) if p.is_file() and not p.is_symlink()]
    if not files:
        return False
    probe = Path(tempfile.mkdtemp(prefix="jury-probe-", dir=base))
    try:
        return _cow_copy(files[:1], probe)
    finally:
        shutil.rmtree(probe, ignore_errors=True)


@dataclass
class Run:
    cwd: str
    argv: tuple
    paths: dict = field(default_factory=dict)    # output name -> set of paths to read
    seconds: float = 0.0
    error: str = ""
    cached: bool = False
    values: dict = field(default_factory=dict)   # output -> path -> ["value", raw] | ["problem", text]
    missing: dict = field(default_factory=dict)  # output name -> reason

    @property
    def outputs(self) -> list:
        return sorted(self.paths)

    @property
    def label(self) -> str:
        where = "backend/" if self.cwd == "backend" else "repo root"
        return f"python {' '.join(self.argv)} (from {where})"


def execute(run: Run, root: Path, base: Path, cow: bool, python: str, timeout: float) -> Run:
    start = time.monotonic()
    sandbox = None
    try:
        sandbox = make_sandbox(root, base, cow)
        cwd = sandbox / "backend" if run.cwd == "backend" else sandbox
        env = dict(os.environ)
        env["PYTHONPATH"] = str(sandbox / "backend")
        env.pop("PYTHONHOME", None)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        proc = subprocess.run([python, *run.argv], cwd=cwd, env=env, capture_output=True,
                              text=True, timeout=timeout)
        if proc.returncode != 0:
            tail = (proc.stderr or proc.stdout).strip().splitlines()[-1:] or [""]
            run.error = f"the command failed with exit code {proc.returncode}: {tail[0][:200]}"
        else:
            for name, paths in sorted(run.paths.items()):
                path = sandbox / name
                if not path.exists():
                    run.missing[name] = f"the command did not write {name}"
                    continue
                try:
                    data = load_output(path)
                except (ValueError, OSError) as exc:
                    run.missing[name] = f"cannot read the fresh {name}: {exc}"
                    continue
                run.values[name] = {}
                for at in sorted(paths):
                    try:
                        run.values[name][at] = ["value", R.resolve(data, at)]
                    except R.Problem as exc:
                        run.values[name][at] = ["problem", str(exc)]
    except subprocess.TimeoutExpired:
        run.error = f"the command ran longer than {timeout:.0f} s"
    except OSError as exc:
        run.error = f"cannot run the command: {exc}"
    finally:
        if sandbox is not None:
            shutil.rmtree(sandbox, ignore_errors=True)
        run.seconds = time.monotonic() - start
    return run


def plan_runs(entries: list) -> tuple[dict, dict]:
    """(runs by key, parse problem by entry id) for the script entries."""
    runs, problems = {}, {}
    for e in entries:
        src = e["source"]
        if src.get("kind") != "script":
            continue
        try:
            key = parse_command(src.get("command", ""))
        except R.Problem as exc:
            problems[e["id"]] = str(exc)
            continue
        run = runs.setdefault(key, Run(key[0], key[1]))
        if src.get("output") and src.get("path"):
            run.paths.setdefault(src["output"], set()).add(src["path"])
    return runs, problems


# A finished re-run is cached under a digest of every file a sandbox would
# hold, the command and the interpreter: the same inputs give the same output,
# so a second check of an unchanged tree takes seconds. --fresh ignores it.

def cache_dir() -> Path:
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "twin_api_jury"


def tree_digest(root: Path) -> str:
    h = hashlib.sha256()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_COPY)
        for name in sorted(filenames):
            path = Path(dirpath) / name
            if path.is_symlink() or not path.is_file():
                continue
            h.update(str(path.relative_to(root)).encode() + b"\0")
            with open(path, "rb") as fh:
                h.update(hashlib.file_digest(fh, "sha256").digest())
    return h.hexdigest()


def run_key(digest: str, run: Run, python: str) -> str:
    text = json.dumps([digest, run.cwd, list(run.argv), python, sys.version])
    return hashlib.sha256(text.encode()).hexdigest()[:32]


def from_cache(run: Run, key: str) -> bool:
    try:
        saved = json.loads((cache_dir() / "runs" / f"{key}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    for name, paths in run.paths.items():
        if name not in saved["missing"] and not paths <= set(saved["values"].get(name, {})):
            return False
    run.values = {k: v for k, v in saved["values"].items() if k in run.paths}
    run.missing = {k: v for k, v in saved["missing"].items() if k in run.paths}
    run.cached, run.seconds = True, 0.0
    return True


def to_cache(run: Run, key: str, keep: int = 300) -> None:
    folder = cache_dir() / "runs"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{key}.json").write_text(json.dumps(
            {"label": run.label, "values": run.values, "missing": run.missing}), encoding="utf-8")
        for old in sorted(folder.glob("*.json"), key=lambda p: p.stat().st_mtime)[:-keep]:
            old.unlink(missing_ok=True)
    except OSError:
        pass


def durations(update: dict | None = None) -> dict:
    """Seconds of the last re-run per command, to start the slowest first."""
    path = cache_dir() / "durations.json"
    try:
        known = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        known = {}
    if update:
        known.update(update)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(known, indent=1), encoding="utf-8")
        except OSError:
            pass
    return known


def run_all(runs: dict, root: Path, jobs: int, timeout: float, python: str,
            base: Path | None = None, log=print, use_cache: bool = True) -> None:
    if not runs:
        return
    digest = tree_digest(root)
    keys = {id(run): run_key(digest, run, python) for run in runs.values()}
    todo = [run for run in runs.values() if not (use_cache and from_cache(run, keys[id(run)]))]
    if len(todo) < len(runs):
        log(f"{len(runs) - len(todo)} of {len(runs)} commands from the cache "
            f"(same inputs as an earlier run; --fresh re-runs them)")
    if not todo:
        return
    known = durations()
    todo.sort(key=lambda r: -known.get(r.label, 1e9))
    base = Path(base or tempfile.gettempdir())
    cow = cow_supported(root, base)
    log(f"re-running {len(todo)} commands in sandboxes "
        f"({'copy-on-write' if cow else 'copies, data/raw linked'}), {jobs} at a time")
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        futures = [pool.submit(execute, run, root, base, cow, python, timeout) for run in todo]
        for fut in concurrent.futures.as_completed(futures):
            run = fut.result()
            log(f"  {run.seconds:5.1f} s  {run.label}" + (f"  ({run.error})" if run.error else ""))
            if not run.error:
                to_cache(run, keys[id(run)])
    durations({r.label: round(r.seconds, 1) for r in todo if not r.error})


def check_script(entry: dict, calls: dict, root: Path, run: Run | None,
                 parse_problem: str | None, ran: bool) -> Result:
    eid, src = entry["id"], entry["source"]
    notes = []
    for cid in src.get("call_ids") or []:
        if cid not in calls:
            return Result(eid, MISMATCH, "not_in_log",
                          reason=f"input call {cid} is not in data/calllog.jsonl")
    for name in src.get("inputs") or []:
        if not (root / name).exists():
            return Result(eid, CANNOT, "input_file_missing", reason=f"input file {name} does not exist")
        m = RAW_INPUT.match(name)
        if m and m.group(1) not in calls:
            return Result(eid, MISMATCH, "not_in_log",
                          reason=f"input {name} names call {m.group(1)}, which is not in the call log")
        if m and m.group(1) not in (src.get("call_ids") or []):
            notes.append(f"call {m.group(1)} of input {name} is not listed in call_ids")
    if not src.get("step"):
        notes.append("the source names no step")
    if not (src.get("output") and src.get("path")):
        return Result(eid, CANNOT, "no_output", reason="the source names no output file and path")
    if parse_problem:
        return Result(eid, CANNOT, "not_runnable",
                      reason=f"{parse_problem}: {str(src.get('command'))[:80]}", notes=notes)
    if not ran or run is None:
        return Result(eid, CANNOT, "not_run", reason="scripts were not re-run (--no-run)", notes=notes)
    if run.error:
        return Result(eid, CANNOT, "run_failed", reason=run.error, notes=notes)
    name = src["output"]
    got = run.values.get(name, {}).get(src["path"])
    if got is None:
        return Result(eid, CANNOT, "no_fresh_output", reason=run.missing.get(name, f"no fresh {name}"),
                      notes=notes)
    how = (f"re-ran {run.label}" + (" (cached run, same inputs)" if run.cached else "")
           + f"; {name} at {src['path']}")
    if got[0] == "problem":
        return Result(eid, MISMATCH, "no_value_at_path", how,
                      f"the re-run {name} has no value there: {got[1]}", notes=notes)
    return compare(entry, got[1], src, how, notes)


# ---------------------------------------------------------------- the check

def needed_entries(selected: list, by_id: dict) -> list:
    """The selected entries plus the inputs of their calc entries, transitively."""
    out, seen, todo = [], set(), list(selected)
    while todo:
        e = todo.pop()
        if e["id"] in seen:
            continue
        seen.add(e["id"])
        out.append(e)
        if e["source"].get("kind") == "calc":
            todo += [by_id[r] for r in (e["source"].get("inputs") or {}).values() if r in by_id]
    return out


def check_entries(selected: list, entries: list, repo: Repo, run_scripts: bool = True,
                  jobs: int | None = None, timeout: float = 300.0, python: str | None = None,
                  sandbox_base: Path | None = None, log=print,
                  use_cache: bool = True) -> tuple[dict, list]:
    """Check the selected entries. Returns (results by id, runs)."""
    calls = load_calls(repo.log)
    by_id = {e["id"]: e for e in entries}
    todo = needed_entries(selected, by_id)
    runs, problems = plan_runs(todo)
    # read every register path of a command, so a cached run serves --all too
    every, _ = plan_runs(entries)
    for key, run in runs.items():
        run.paths = every[key].paths
    if run_scripts:
        run_all(runs, repo.root, jobs or os.cpu_count() or 4, timeout,
                python or sys.executable, sandbox_base, log, use_cache)
    results: dict = {}
    visiting: set = set()

    def check(e: dict) -> Result:
        eid = e["id"]
        if eid in results:
            return results[eid]
        if eid in visiting:
            return Result(eid, CANNOT, "cycle", reason="calc inputs form a cycle")
        visiting.add(eid)
        kind = (e.get("source") or {}).get("kind")
        if kind == "toolkit":
            res = check_toolkit(e, calls)
        elif kind == "script":
            key = None
            if eid not in problems:
                key = parse_command(e["source"].get("command", ""))
            res = check_script(e, calls, repo.root, runs.get(key), problems.get(eid), run_scripts)
        elif kind == "calc":
            res = check_calc(e, by_id, check)
        elif kind == "external":
            res = check_external(e)
        else:
            res = Result(eid, CANNOT, "unknown_kind", reason=f"unknown source kind {kind!r}")
        visiting.discard(eid)
        results[eid] = res
        return res

    for e in selected:
        check(e)
    return results, list(runs.values())


def readme_findings(entries: list, results: dict, readme_text: str) -> list:
    """README numbers whose register candidates all fail (needs every entry checked)."""
    numeric = [e for e in entries if R.is_number(e.get("value"))]
    found = []
    for tok, val, dec, line in R.readme_numbers(readme_text):
        cands = [e["id"] for e in numeric if R.matches(val, dec, e["value"])]
        statuses = {c: results[c].status for c in cands if c in results}
        if not cands:
            found.append({"line": line, "number": tok, "status": MISMATCH,
                          "reason": "no register entry has this value"})
        elif OK not in statuses.values():
            worst = MISMATCH if MISMATCH in statuses.values() else CANNOT
            found.append({"line": line, "number": tok, "status": worst,
                          "reason": "no matching entry passes", "candidates": statuses})
    return found


def draw(entries: list, n: int, seed: int, in_readme: set) -> list:
    """(stratum, id) pairs: n entries per stratum without replacement."""
    rng = random.Random(seed)
    picks = []
    for stratum in STRATA:
        pool = sorted(e["id"] for e in entries if stratum in categories_of(e, in_readme))
        picks += [(stratum, eid) for eid in rng.sample(pool, min(n, len(pool)))]
    return picks


# ---------------------------------------------------------------- report

def git_rev(root: Path) -> str:
    try:
        out = subprocess.run(["git", "-C", str(root), "rev-parse", "--short", "HEAD"],
                             capture_output=True, text=True, timeout=10)
        rev = out.stdout.strip()
        dirty = subprocess.run(["git", "-C", str(root), "status", "--porcelain", "--untracked-files=no"],
                               capture_output=True, text=True, timeout=30).stdout.strip()
        return rev + ("+changes" if dirty else "") if rev else "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def table(rows: list, header: list) -> str:
    widths = [max(len(str(x)) for x in col) for col in zip(header, *rows)]
    line = lambda r: "  ".join(str(x).ljust(w) for x, w in zip(r, widths)).rstrip()
    return "\n".join([line(header), line(["-" * w for w in widths])] + [line(r) for r in rows])


def short(v, width: int = 14) -> str:
    text = R.fmt(v) if v is not None else "-"
    return text if len(text) <= width else text[: width - 1] + "~"


def summarise(report: dict) -> str:
    res = report["results"]
    out = [f"Jury dry run on {report['git']}: {len(res)} entries, mode {report['mode']}"
           + (f", seed {report['seed']}" if report.get("seed") is not None else "")
           + f", {report['seconds']:.0f} s"]
    if report["mode"] == "sample":
        rows = []
        by_id = {r["id"]: r for r in res}
        for stratum, eid in report["sample"]:
            r = by_id[eid]
            rows.append([stratum, eid, short(r["value"]), r["status"], (r["reason"] or r["how"])[:70]])
        out += ["", table(rows, ["category", "id", "value", "status", "how / why"])]
    else:
        areas: dict = {}
        for r in res:
            a = areas.setdefault(r["area"], {"file": r["file"], OK: 0, MISMATCH: 0, CANNOT: 0, "ext": 0})
            a[r["status"]] += 1
            a["ext"] += r["code"] == "url_present"
        rows = [[k, v["file"], v[OK] + v[MISMATCH] + v[CANNOT], v[OK], v["ext"], v[MISMATCH], v[CANNOT]]
                for k, v in sorted(areas.items())]
        tot = [sum(r[i] for r in rows) for i in range(2, 7)]
        rows.append(["total", "", *tot])
        out += ["", table(rows, ["area", "fragment", "entries", "ok", "of which URL only",
                                  "mismatch", "cannot check"])]
    for status in (MISMATCH, CANNOT):
        bad = [r for r in res if r["status"] == status]
        if not bad:
            continue
        groups: dict = {}
        for r in bad:
            groups.setdefault((r["area"], r["code"], generic(r["reason"])), []).append(r)
        out += ["", f"{status.capitalize()} ({len(bad)}):"]
        for (area, _code, _g), rs in sorted(groups.items()):
            if len(rs) <= 3:
                out += [f"  {r['id']} [{r['file']}]: {r['reason']}" for r in rs]
            else:
                ids = ", ".join(r["id"] for r in rs[:3])
                out.append(f"  {len(rs)} entries in {rs[0]['file']}: {rs[0]['reason']} (e.g. {ids})")
    if report.get("readme"):
        out += ["", f"README numbers without a passing entry ({len(report['readme'])}):"]
        out += [f"  line {f['line']}: {f['number']}: {f['reason']}" for f in report["readme"][:20]]
    if report.get("warnings"):
        out += [""] + [f"warning: {w}" for w in report["warnings"]]
    c = report["counts"]
    out += ["", f"{c[OK]} ok, {c[MISMATCH]} mismatch, {c[CANNOT]} cannot check"]
    return "\n".join(out)


def generic(reason: str) -> str:
    """The reason without its numbers and ids, to group similar entries."""
    return re.sub(r"[0-9a-f]{16}|[\d,.]+", "#", reason or "")


def snapshot(paths: list) -> dict:
    out = {}
    for p in paths:
        try:
            st = p.stat()
            out[str(p)] = (st.st_mtime_ns, st.st_size)
        except OSError:
            out[str(p)] = None
    return out


def build_report(args, repo: Repo, log=print) -> dict:
    start = time.monotonic()
    register = json.loads(repo.register.read_text(encoding="utf-8"))
    entries = register["numbers"]
    readme_text = repo.readme.read_text(encoding="utf-8") if repo.readme.exists() else ""
    in_readme = readme_ids(entries, readme_text)
    by_id = {e["id"]: e for e in entries}

    sample, seed = None, None
    if args.all:
        mode, selected = "all", entries
    elif args.sample:
        mode = "sample"
        seed = args.seed if args.seed is not None else random.SystemRandom().randrange(10**8)
        sample = draw(entries, args.sample, seed, in_readme)
        selected = [by_id[i] for i in dict.fromkeys(eid for _s, eid in sample)]
    else:
        mode = "ids"
        selected = [e for e in entries if any(e["id"] == w or e["id"].startswith(w) for w in args.ids)]
        if not selected:
            raise SystemExit(f"no register entry matches {' '.join(args.ids)}")

    guarded = [repo.root / e["source"]["output"] for e in selected
               if e["source"].get("kind") == "script" and e["source"].get("output")]
    guarded += sorted((repo.root / "data" / "numbers.d").glob("*.json")) + [repo.register]
    before = snapshot(guarded)
    results, runs = check_entries(selected, entries, repo, run_scripts=not args.no_run,
                                  jobs=args.jobs, timeout=args.timeout,
                                  sandbox_base=args.sandbox_dir, log=log,
                                  use_cache=not args.fresh)
    warnings = [f"{p} changed in the working tree during the run"
                for p, v in snapshot(guarded).items() if before.get(p) != v]

    rows = [results[e["id"]].as_dict(e, categories_of(e, in_readme)) for e in selected]
    counts = {s: sum(1 for r in rows if r["status"] == s) for s in (OK, MISMATCH, CANNOT)}
    return {
        "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "git": git_rev(repo.root),
        "mode": mode,
        "seed": seed,
        "sample": sample,
        "register_count": len(entries),
        "counts": counts,
        "seconds": time.monotonic() - start,
        "runs": [{"command": r.label, "seconds": round(r.seconds, 1), "cached": r.cached,
                  "error": r.error, "outputs": r.outputs, "missing": r.missing}
                 for r in runs] if not args.no_run else [],
        "readme": readme_findings(entries, results, readme_text) if mode == "all" else [],
        "warnings": warnings,
        "results": rows,
    }


def main(argv: list | None = None, repo: Repo | None = None) -> int:
    ap = argparse.ArgumentParser(description="Jury dry run: re-compute register numbers")
    ap.add_argument("ids", nargs="*", help="ids or id prefixes to check")
    ap.add_argument("--all", action="store_true", help="check every register entry")
    ap.add_argument("--sample", type=int, metavar="N", help="draw N entries per category, like the jury")
    ap.add_argument("--seed", type=int, help="seed for --sample (printed when left out)")
    ap.add_argument("--json", metavar="PATH", help="write the full report as JSON")
    ap.add_argument("--no-run", action="store_true", help="do not re-run scripts")
    ap.add_argument("--fresh", action="store_true", help="re-run every script, ignore the cache")
    ap.add_argument("--jobs", type=int, help="commands re-run at the same time (default: CPU count)")
    ap.add_argument("--timeout", type=float, default=300.0, help="seconds per command (default 300)")
    ap.add_argument("--strict", action="store_true", help="exit code 1 on 'cannot check' too")
    ap.add_argument("--sandbox-dir", type=Path, help="where sandboxes go (default: the temp folder)")
    args = ap.parse_args(argv)
    if sum(bool(x) for x in (args.all, args.sample, args.ids)) != 1:
        ap.error("give exactly one of --all, --sample N or ids")
    report = build_report(args, repo or Repo(), log=lambda msg: print(msg, file=sys.stderr))
    print(summarise(report))
    if args.json:
        Path(args.json).write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"report: {args.json}")
    failed = report["counts"][MISMATCH] or any(f["status"] == MISMATCH for f in report["readme"])
    if args.strict:
        failed = failed or report["counts"][CANNOT]
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
