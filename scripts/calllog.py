#!/usr/bin/env python3
"""Tool-call log for the PangeAI toolkit.

Every PangeAI call (find_place, save_shapes, check_city, read_sites,
export_grid, export_features, find_scenes, list_layers) is appended to
data/calllog.jsonl with its arguments, receipt (call_id), data version and
full response. Download links in export responses expire after about five
minutes, so they are fetched immediately into data/raw/.

Two ways in:
  hook   PostToolUse hook (see .claude/settings.json): reads the hook JSON
         from stdin. Used by every Claude Code session started in this repo.
  sync   Reads a Claude Code session transcript (.jsonl) and logs every
         PangeAI call not yet in the log. Used when the hook is not active.

Standard library only. Run with: python3 -I scripts/calllog.py <mode> ...
"""
from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import hashlib
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

# CALLLOG_ROOT points the backend worker at its own log root (a persistent
# volume) with the same layout: <root>/data/calllog.jsonl and <root>/data/raw/.
ROOT = Path(os.environ.get("CALLLOG_ROOT") or Path(__file__).resolve().parent.parent)
LOG = ROOT / "data" / "calllog.jsonl"
LOCK = ROOT / "data" / ".calllog.lock"
RAW = ROOT / "data" / "raw"

# Only the eight tools of the hackathon brief. Judges re-run random numbers
# from this log, so the connector's other platform tools (check_viability,
# start_analysis, search_datasets, ...) stay out of it.
TOOLS = (
    "find_place", "save_shapes", "check_city", "read_sites",
    "export_grid", "export_features", "find_scenes", "list_layers",
)
# Two ways a session reaches the toolkit: the server "pangeai" from this
# repo's .mcp.json, or a claude.ai custom connector, whose server name is a
# UUID that differs from account to account.
SERVER_RE = r"(?:pangeai|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})"
TOOL_RE = re.compile(r"^mcp__" + SERVER_RE + r"__(" + "|".join(TOOLS) + r")$")
# Only these tools return short-lived download links worth fetching at once.
DOWNLOAD_TOOLS = {"export_grid", "export_features"}
URL_RE = re.compile(r"https?://[^\s\"'<>)\]\\]+")
CALL_ID_RES = (
    re.compile(r'"call_id"\s*:\s*"([^"]+)"'),
    re.compile(r"\bcall_id\b\s*[:=]\s*`?([A-Za-z0-9_.:-]{6,})"),
    re.compile(r"\breceipt\b[^A-Za-z0-9]{1,6}([A-Za-z0-9_.:-]{8,})", re.I),
)
VERSION_RE = re.compile(
    r"data[_ ]?version[\"'`]?\s*[:=]?\s*[\"'`]?(\d{4}-\d{2}-\d{2}[a-z]?)", re.I
)
USER_AGENT = "hackathon-calllog/0.2"


def utcnow() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def short_tool(name: str) -> str:
    m = TOOL_RE.match(name or "")
    return m.group(1) if m else (name or "")


def to_text(content) -> str:
    """Flatten an MCP/tool result (string, list of blocks, dict) to text."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict):
                if block.get("type") == "text":
                    parts.append(block.get("text", ""))
                elif "text" in block:
                    parts.append(str(block["text"]))
                else:
                    parts.append(json.dumps(block, ensure_ascii=False))
            else:
                parts.append(str(block))
        return "\n".join(parts)
    if isinstance(content, dict):
        if "content" in content:
            return to_text(content["content"])
        return json.dumps(content, ensure_ascii=False)
    return str(content)


def parse_json(text: str):
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return None


def find_call_id(text: str, parsed) -> str | None:
    if isinstance(parsed, dict):
        for key in ("call_id", "receipt", "callId"):
            val = parsed.get(key)
            if isinstance(val, str) and val:
                return val
            if isinstance(val, dict) and isinstance(val.get("call_id"), str):
                return val["call_id"]
    for rx in CALL_ID_RES:
        m = rx.search(text)
        if m:
            return m.group(1)
    return None


def find_version(text: str) -> str | None:
    m = VERSION_RE.search(text)
    return m.group(1) if m else None


def redact(url: str) -> str:
    """Drop the query string: signed links carry tokens and expire anyway."""
    parts = urllib.parse.urlsplit(url)
    if parts.query:
        return urllib.parse.urlunsplit(parts._replace(query="redacted"))
    return url


def slug(text: str, limit: int = 40) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-").lower()
    return s[:limit] or "file"


def args_slug(tool: str, args: dict) -> str:
    if not isinstance(args, dict):
        return tool
    for key in ("layers", "layer", "feature", "features", "kind", "type", "name", "query"):
        if key in args:
            val = args[key]
            if isinstance(val, list):
                val = "-".join(str(v) for v in val)
            return slug(f"{tool}-{val}")
    return tool


def guess_ext(url: str, content_type: str | None, disposition: str | None) -> str:
    if disposition:
        m = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)', disposition)
        if m and "." in m.group(1):
            return "." + m.group(1).rsplit(".", 1)[1].lower()
    path = urllib.parse.urlsplit(url).path.lower()
    for ext in (".tif", ".tiff", ".geojson", ".json", ".zip", ".png", ".jpg", ".csv", ".gz"):
        if path.endswith(ext):
            return ext
    ct = (content_type or "").lower()
    if "tiff" in ct:
        return ".tif"
    if "geo+json" in ct or "geojson" in ct:
        return ".geojson"
    if "json" in ct:
        return ".json"
    if "zip" in ct:
        return ".zip"
    return ".bin"


def download(url: str, stem: str) -> dict:
    RAW.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=170) as resp:
            ext = guess_ext(url, resp.headers.get("Content-Type"),
                            resp.headers.get("Content-Disposition"))
            target = RAW / f"{stem}{ext}"
            n = 1
            while target.exists():
                n += 1
                target = RAW / f"{stem}-{n}{ext}"
            sha = hashlib.sha256()
            size = 0
            with open(target, "wb") as fh:
                while True:
                    chunk = resp.read(1 << 20)
                    if not chunk:
                        break
                    fh.write(chunk)
                    sha.update(chunk)
                    size += len(chunk)
        return {"path": str(target.relative_to(ROOT)), "bytes": size,
                "sha256": sha.hexdigest(), "url": redact(url)}
    except Exception as exc:  # noqa: BLE001 - log and carry on
        return {"error": f"{type(exc).__name__}: {exc}", "url": redact(url)}


def status_of(text: str, call_id: str | None, is_error: bool) -> str:
    low = text.lower()
    if is_error:
        return "error"
    if "call again" in low and not call_id:
        return "call_again"
    if call_id:
        return "finished"
    if "error" in low or "too large" in low or "not found" in low:
        return "refused"
    return "unknown"


def existing_ids() -> set[str]:
    ids = set()
    if LOG.exists():
        with open(LOG, encoding="utf-8") as fh:
            for line in fh:
                try:
                    ids.add(json.loads(line).get("tool_use_id"))
                except ValueError:
                    continue
    return ids


def record(tool_full: str, args, response, tool_use_id: str, **kw) -> dict | None:
    """Log one call. The hook and a transcript sync can run at the same time,
    so the whole check-download-append runs under one lock, and a call that is
    already in the log is neither downloaded nor written again."""
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(LOCK, "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if tool_use_id in existing_ids():
            return None
        entry = _build_entry(tool_full, args, response, tool_use_id, **kw)
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def _build_entry(tool_full: str, args, response, tool_use_id: str, *, source: str,
                 session: str | None, ts: str | None, is_error: bool = False,
                 do_download: bool = True) -> dict:
    tool = short_tool(tool_full)
    text = to_text(response)
    parsed = parse_json(text)
    call_id = find_call_id(text, parsed)
    urls = list(dict.fromkeys(URL_RE.findall(text)))
    entry = {
        "ts_utc": ts or utcnow(),
        "logged_utc": utcnow(),
        "tool": tool,
        "tool_full": tool_full,
        "tool_use_id": tool_use_id,
        "args": args,
        "call_id": call_id,
        "data_version": find_version(text),
        "status": status_of(text, call_id, is_error),
        "files": [],
        "urls": [redact(u) for u in urls],
        "source": source,
        "session": session,
    }
    if do_download and tool in DOWNLOAD_TOOLS and entry["status"] != "error":
        stem_id = slug(call_id or tool_use_id[-12:], 32)
        for i, url in enumerate(urls):
            stem = f"{stem_id}_{args_slug(tool, args)}" + (f"_{i+1}" if len(urls) > 1 else "")
            entry["files"].append(download(url, stem))
    # Store the response with signed-link tokens removed.
    clean = URL_RE.sub(lambda m: redact(m.group(0)), text)
    entry["response"] = parse_json(clean) if parsed is not None else clean
    return entry


def summary(entry: dict) -> str:
    files = ", ".join(f.get("path") or ("FAILED " + f.get("error", "")) for f in entry["files"])
    return (f"{entry['ts_utc']} {entry['tool']:<15} {entry['status']:<10} "
            f"call_id={entry['call_id']} version={entry['data_version']}"
            + (f" files=[{files}]" if files else ""))


def iter_transcript(path: Path):
    """Yield (tool_use_id, name, input, result_content, is_error, ts) pairs."""
    uses: dict[str, tuple[str, dict]] = {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            msg = obj.get("message") or {}
            content = msg.get("content")
            if not isinstance(content, list):
                continue
            for block in content:
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "tool_use" and TOOL_RE.match(block.get("name", "")):
                    uses[block["id"]] = (block["name"], block.get("input") or {})
                elif block.get("type") == "tool_result" and block.get("tool_use_id") in uses:
                    name, inp = uses.pop(block["tool_use_id"])
                    yield (block["tool_use_id"], name, inp, block.get("content"),
                           bool(block.get("is_error")), obj.get("timestamp"),
                           obj.get("sessionId"))


def cmd_sync(ns) -> int:
    path = Path(ns.transcript).expanduser()
    seen = existing_ids()
    n = 0
    for tuid, name, inp, content, is_err, ts, sess in iter_transcript(path):
        if tuid in seen:
            continue
        entry = record(name, inp, content, tuid, source="transcript", session=sess,
                       ts=ts, is_error=is_err, do_download=not ns.no_download)
        if entry:
            n += 1
            print(summary(entry))
    print(f"logged {n} new call(s) -> {LOG.relative_to(ROOT)}")
    return 0


def cmd_hook(_ns) -> int:
    try:
        data = json.load(sys.stdin)
        name = data.get("tool_name", "")
        if not TOOL_RE.match(name):
            return 0
        tuid = data.get("tool_use_id") or hashlib.sha1(
            json.dumps([data.get("session_id"), name, data.get("tool_input"), utcnow()],
                       sort_keys=True, default=str).encode()).hexdigest()
        resp = data.get("tool_response")
        is_err = isinstance(resp, dict) and bool(resp.get("is_error"))
        entry = record(name, data.get("tool_input"), resp, tuid, source="hook",
                       session=data.get("session_id"), ts=None, is_error=is_err)
        if entry:
            print(summary(entry), file=sys.stderr)
    except Exception as exc:  # noqa: BLE001 - a logging hook must never block a tool
        print(f"calllog hook error: {exc}", file=sys.stderr)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="mode", required=True)
    s = sub.add_parser("sync", help="log PangeAI calls from a session transcript")
    s.add_argument("--transcript", required=True)
    s.add_argument("--no-download", action="store_true")
    sub.add_parser("hook", help="PostToolUse hook entry point (reads stdin)")
    ns = ap.parse_args()
    return cmd_sync(ns) if ns.mode == "sync" else cmd_hook(ns)


if __name__ == "__main__":
    sys.exit(main())
