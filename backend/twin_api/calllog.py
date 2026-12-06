"""Read data/calllog.jsonl, the log of every PangeAI toolkit call.

scripts/calllog.py is the one writer of the log (the Claude Code hook and the
worker); this module only reads it, so the analysis modules, the register and
the jury parse it the same way. One JSON object per line; blank lines are
skipped. Standard library only.
"""
from __future__ import annotations

import json
from pathlib import Path

from .paths import REPO_ROOT

LOG = REPO_ROOT / "data" / "calllog.jsonl"


def iter_calls(path=None, *, skip_invalid: bool = False, missing_ok: bool = False):
    """Yield the log entries in file order.

    skip_invalid: drop lines that are not valid JSON instead of raising.
    missing_ok: yield nothing when the file does not exist.
    """
    path = LOG if path is None else Path(path)
    if missing_ok and not path.exists():
        return
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                if skip_invalid:
                    continue
                raise
            yield entry


def read_calls(path=None, **kw) -> list:
    """All log entries as a list (keywords as for iter_calls)."""
    return list(iter_calls(path, **kw))


def calls_by_id(path=None, *, keep: str = "first", **kw) -> dict:
    """call_id -> entry, for entries with a call_id. A call_id that occurs twice
    keeps its first entry, or its last with keep="last"."""
    assert keep in ("first", "last")
    calls: dict = {}
    for entry in iter_calls(path, **kw):
        cid = entry.get("call_id")
        if cid and (keep == "last" or cid not in calls):
            calls[cid] = entry
    return calls


def find_call(call_id: str, path=None, **kw):
    """The first entry with this call_id, None if there is none. Stops reading at the match."""
    for entry in iter_calls(path, **kw):
        if entry.get("call_id") == call_id:
            return entry
    return None


def call_ids(path=None, **kw) -> set:
    """Every call_id in the log (None too, when an entry has none)."""
    return {entry.get("call_id") for entry in iter_calls(path, **kw)}


def response(entry):
    """The entry's response, decoded when it was logged as a JSON string."""
    r = entry.get("response")
    return json.loads(r) if isinstance(r, str) else r
