"""Bring the worker's PangeAI receipts into the repository's call log.

The worker writes its calls to its own log root (CALLLOG_ROOT, a Docker volume):
<root>/data/calllog.jsonl and the downloads in <root>/data/raw/. Judges re-run every
number from data/calllog.jsonl in the repo, so these calls have to be merged into it
before a number of a server-side project is published.

Usage, from backend/:

    uv run python -m twin_api.receipts export [--from <calllog root>] [--into <repo root>]

--from defaults to the environment variable CALLLOG_ROOT, --into to the repository
(twin_api.paths.REPO_ROOT). --into may be any directory: data/ and data/raw/ are
created under it.

The command appends every line of <from>/data/calllog.jsonl whose tool_use_id is not
yet in <into>/data/calllog.jsonl, in ts_utc order, unchanged, while holding the lock
file data/.calllog.lock that scripts/calllog.py uses. It then copies each file the
log's entries reference (files[].path, such as data/raw/<name>.geojson) that is
missing under <into>. Existing lines and files are never changed.

On the server the repo is mounted read-only into the worker, so export into an empty
directory of the container (which then holds all of the worker's calls), copy it out
and merge it into a local checkout:

    docker compose [-f <compose file>] exec worker python -m twin_api.receipts export --into /tmp/out
    docker compose [-f <compose file>] cp worker:/tmp/out /tmp/server-receipts
    cd backend && uv run python -m twin_api.receipts export --from /tmp/server-receipts

The last step skips the calls the checkout already has. Commit data/calllog.jsonl and
the new files in data/raw/ afterwards.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

from .paths import REPO_ROOT

LOG = Path("data/calllog.jsonl")
LOCK = Path("data/.calllog.lock")
RAW = Path("data/raw")


@dataclass
class ExportResult:
    appended: list[str] = field(default_factory=list)  # tool_use_ids
    copied: list[str] = field(default_factory=list)  # paths relative to the root
    missing: list[str] = field(default_factory=list)  # referenced, not in the source


def _read_lines(path: Path) -> list[tuple[dict, str]]:
    entries = []
    if not path.exists():
        return entries
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.rstrip("\n")
            if not line.strip():
                continue
            try:
                entries.append((json.loads(line), line))
            except ValueError:
                continue
    return entries


def _referenced_files(entry: dict) -> list[str]:
    paths = []
    for record in entry.get("files") or []:
        path = record.get("path") if isinstance(record, dict) else None
        if path:
            paths.append(path)
    return paths


def _safe_relative(path: str) -> Path | None:
    relative = Path(path)
    if relative.is_absolute() or ".." in relative.parts or relative.parts[:2] != RAW.parts:
        return None
    return relative


def export(source: Path, target: Path) -> ExportResult:
    """Merge source's call log and raw files into target. See the module docstring."""
    source, target = Path(source).resolve(), Path(target).resolve()
    if not (source / LOG).is_file():
        raise FileNotFoundError(f"no call log at {source / LOG}")
    (target / RAW).mkdir(parents=True, exist_ok=True)
    result = ExportResult()
    incoming = _read_lines(source / LOG)
    with open(target / LOCK, "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        known = {entry.get("tool_use_id") for entry, _ in _read_lines(target / LOG)}
        new = []
        for entry, line in incoming:
            key = entry.get("tool_use_id")
            if key and key not in known:
                known.add(key)
                new.append((entry, line))
        new.sort(key=lambda item: str(item[0].get("ts_utc") or ""))
        if new:
            log = target / LOG
            prefix = ""
            if log.exists() and log.stat().st_size:
                with open(log, "rb") as fh:
                    fh.seek(-1, os.SEEK_END)
                    prefix = "" if fh.read(1) == b"\n" else "\n"
            with open(log, "a", encoding="utf-8") as fh:
                fh.write(prefix + "".join(line + "\n" for _, line in new))
            result.appended = [entry["tool_use_id"] for entry, _ in new]

        for entry, _ in incoming:
            for path in _referenced_files(entry):
                relative = _safe_relative(path)
                if relative is None or (target / relative).exists():
                    continue
                if not (source / relative).is_file():
                    result.missing.append(path)
                    continue
                (target / relative).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source / relative, target / relative)
                result.copied.append(str(relative))
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m twin_api.receipts", description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("export", help="merge the worker's call log into a repo's data/calllog.jsonl")
    run.add_argument("--from", dest="source", default=os.environ.get("CALLLOG_ROOT"),
                     help="log root that contains data/calllog.jsonl (default: $CALLLOG_ROOT)")
    run.add_argument("--into", dest="target", default=str(REPO_ROOT),
                     help="repo root or any directory to write data/ into (default: the repo)")
    args = parser.parse_args(argv)
    if not args.source:
        parser.error("--from is required when CALLLOG_ROOT is not set")
    try:
        result = export(Path(args.source), Path(args.target))
    except FileNotFoundError as exc:
        print(exc, file=sys.stderr)
        return 1
    print(f"appended {len(result.appended)} call(s), copied {len(result.copied)} file(s) "
          f"into {Path(args.target).resolve() / LOG.parent}")
    for path in result.missing:
        print(f"missing in source: {path}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
