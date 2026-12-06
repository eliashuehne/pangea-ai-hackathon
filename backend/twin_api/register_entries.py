"""Turn a module's number entries into the register schema of twin_api.register.

Modules that predate the register write entries as
``{"id": "<area>.<subject>.<measure>", "source": {"script", "inputs", "step"}}``
or ``{"source": {"call_id", "path"}}``. ``to_register`` gives them a
``<city>.<area>.<subject>.<measure>`` id and a typed source, and finds the
output file and path that hold each script value so the register can re-read
it. Standard library only.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

from .paths import REPO_ROOT

CALL_ID = re.compile(r"^[0-9a-f]{16}$")


def slug(part: str) -> str:
    s = re.sub(r"[^a-z0-9_]+", "_", part.lower()).strip("_")
    return s if s and s[0].isalnum() else f"x{s}"


def new_id(old: str, city: str, area: str) -> str:
    parts = old.split(".")
    if parts[0] == area:
        parts = parts[1:]
    parts = [slug(p) for p in parts]
    if len(parts) == 1:
        parts = ["total"] + parts
    return ".".join([city, area] + parts)


def call_tools(calllog: Path = REPO_ROOT / "data/calllog.jsonl") -> dict[str, str]:
    tools = {}
    for line in calllog.read_text(encoding="utf-8").splitlines():
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if rec.get("call_id"):
            tools[rec["call_id"]] = rec.get("tool", "")
    return tools


def _same(a, b) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return math.isclose(a, b, rel_tol=0, abs_tol=1e-9) or a == b
    return a == b


def _paths(obj, prefix=""):
    """(path, leaf key, value) for every scalar, with [id=..] selectors for features."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            key = f'["{k}"]' if re.search(r"[.\[\]|= ]", k) else (f".{k}" if prefix else k)
            yield from _paths(v, prefix + key) if isinstance(v, (dict, list)) else [(prefix + key, k, v)]
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            sel = f"[id={v['id']}]" if isinstance(v, dict) and isinstance(v.get("id"), str) else f"[{i}]"
            if isinstance(v, (dict, list)):
                yield from _paths(v, prefix + sel)


class Locator:
    """Finds where a value sits in a module's output files."""

    def __init__(self, outputs: list[str]):
        self.files = []
        for rel in outputs:
            data = json.loads((REPO_ROOT / rel).read_text(encoding="utf-8"))
            self.files.append((rel, list(_paths(data))))

    def find(self, measure: str, value, hint: str | None):
        hits = []
        for rel, paths in self.files:
            for path, leaf, v in paths:
                if leaf == measure and _same(v, value):
                    hits.append((rel, path))
        if hint:
            narrowed = [h for h in hits if f"[id={hint}]" in h[1]]
            hits = narrowed or hits
        return hits[0] if hits else (None, None)


def _resolvable(calls: dict, call_id: str, path: str) -> bool:
    from .register import Problem, resolve

    call = calls.get(call_id)
    if call is None:
        return False
    try:
        resolve(call.get("response"), path)
        return True
    except (Problem, TypeError, ValueError):
        return False


def to_register(entries, *, city, area, script, command, outputs, fallback=None, tools=None):
    """Return (entries in the register schema, {old id: new id}, fallback values).

    A script value that no output file holds under its measure name is read from
    ``fallback`` = (output file, key): the caller writes the returned
    ``{measure id: value}`` dict under that key into that file.
    """
    from .register import load_log

    calls = load_log()
    tools = tools if tools is not None else {k: v.get("tool", "") for k, v in calls.items()}
    loc = Locator(outputs)
    out, mapping, extra = [], {}, {}
    for e in entries:
        nid = new_id(e["id"], city, area)
        mapping[e["id"]] = nid
        src = e["source"]
        path, _, note = str(src.get("path", "")).partition(" (")
        path = path.strip()
        if "call_id" in src and _resolvable(calls, src["call_id"], path):
            ns = {"kind": "toolkit", "tool": tools.get(src["call_id"], ""), "call_id": src["call_id"],
                  "path": path}
            if note:
                ns["step"] = "(" + note
        else:
            if "call_id" in src:
                # The value is derived from the call but not readable at one path of its
                # response (a maximum over hazards, a class missing from the answer): the
                # module's output holds it, and the call stays its receipt.
                step = f"from {src['path']}"
                src = {"inputs": [src["call_id"]], "step": step}
            inputs = src.get("inputs", [])
            parts = e["id"].split(".")
            hint = parts[1] if len(parts) == 3 else None
            output, path = loc.find(parts[-1], e["value"], hint)
            if output is None:
                if fallback is None:
                    raise ValueError(f"no output holds {e['id']} = {e['value']!r}")
                output, key = fallback
                path = f'{key}["{nid}"]'
                extra[nid] = e["value"]
            ns = {"kind": "script", "script": script, "command": command,
                  "inputs": [x for x in inputs if not CALL_ID.match(str(x))],
                  "call_ids": [x for x in inputs if CALL_ID.match(str(x))],
                  "step": src.get("step", ""), "output": output, "path": path}
        out.append({**e, "id": nid, "source": ns})
    return out, mapping, extra
