"""HTTP fetches of open-data sources with a receipt per request.

A receipt (one line of ``data/sourcelog.jsonl``)::

    {"call_id": "src_<16 hex>", "source": "osm-overpass", "tool": "overpass",
     "args": {"method": "POST", "url": "...", "params": {...}, "body": "..."},
     "status": "finished", "http_status": 200, "sha256": "...", "bytes": 1234,
     "license": "ODbL-1.0", "attribution": "(c) OpenStreetMap contributors",
     "summary": "...", "ts_utc": "2026-12-06T04:30:00Z",
     "files": [{"path": "data/sources/src_..._overpass.json", "sha256": "...", "bytes": 1234}]}

The call id is the first 16 hex digits of the SHA-256 of the canonical request and
the response's SHA-256, so the same answer to the same request has the same id and
anybody can re-run the request and compare the checksum.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..paths import REPO_ROOT

LOG = Path("data/sourcelog.jsonl")
LOCK = Path("data/.sourcelog.lock")
FILES = Path("data/sources")
USER_AGENT = "pangea-twin/0.1 (open-data import of a city digital twin)"
DEFAULT_TIMEOUT_S = 180.0


class FetchError(RuntimeError):
    """A request failed (network, HTTP error) or replay has no logged answer."""


@dataclass
class SourceReceipt:
    call_id: str
    source: str
    tool: str
    args: dict[str, Any]
    status: str
    http_status: int | None
    sha256: str
    bytes: int
    license: str
    attribution: str
    summary: str | None
    ts_utc: str
    files: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def canonical_request(method: str, url: str, params: dict[str, Any] | None, body: str | None,
                      headers: dict[str, str] | None = None) -> dict[str, Any]:
    """The request as recorded: only headers that change the answer (such as Range) belong in it."""
    out: dict[str, Any] = {"method": method.upper(), "url": url}
    if params:
        out["params"] = {k: params[k] for k in sorted(params)}
    if body is not None:
        out["body"] = body
    if headers:
        out["headers"] = {k: headers[k] for k in sorted(headers)}
    return out


def _request_key(source: str, request: dict[str, Any]) -> str:
    return source + " " + json.dumps(request, sort_keys=True, separators=(",", ":"))


def make_call_id(source: str, request: dict[str, Any], sha256: str) -> str:
    digest = hashlib.sha256((_request_key(source, request) + " " + sha256).encode()).hexdigest()
    return "src_" + digest[:16]


def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", name)[:60] or "body"


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Fetcher:
    """Fetches with receipts. mode: live, replay or auto (replay first, then live)."""

    def __init__(self, root: Path, mode: str = "auto", replay_root: Path | None = REPO_ROOT,
                 timeout_s: float = DEFAULT_TIMEOUT_S, min_interval_s: float = 1.0) -> None:
        if mode not in ("live", "replay", "auto"):
            raise ValueError("OPENDATA_MODE must be live, replay or auto")
        self.root = Path(root)
        self.mode = mode
        self.timeout_s = timeout_s
        self.min_interval_s = min_interval_s
        self._last: dict[str, float] = {}
        self._replay: dict[str, tuple[dict[str, Any], Path]] = {}
        roots = [r for r in {Path(root), Path(replay_root)} if r] if replay_root else [Path(root)]
        if mode != "live":
            for r in roots:
                self._load(r)
        self.receipts: list[SourceReceipt] = []

    def _load(self, root: Path) -> None:
        log = root / LOG
        if not log.is_file():
            return
        with open(log, encoding="utf-8") as fh:
            for line in fh:
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if entry.get("status") != "finished" or not entry.get("files"):
                    continue
                path = root / entry["files"][0]["path"]
                if path.is_file():
                    self._replay[_request_key(entry["source"], entry["args"])] = (entry, path)

    def fetch(self, source: str, tool: str, url: str, *, params: dict[str, Any] | None = None,
              body: str | None = None, method: str | None = None, license: str, attribution: str,
              name: str = "body", summary: str | None = None,
              headers: dict[str, str] | None = None) -> tuple[bytes, SourceReceipt]:
        """Return the response body and its receipt. Raises FetchError."""
        method = method or ("POST" if body is not None else "GET")
        request = canonical_request(method, url, params, body, headers)
        logged = self._replay.get(_request_key(source, request))
        if logged and self.mode in ("replay", "auto"):
            entry, path = logged
            receipt = SourceReceipt(**{k: entry.get(k) for k in SourceReceipt.__dataclass_fields__})
            self.receipts.append(receipt)
            return path.read_bytes(), receipt
        if self.mode == "replay":
            raise FetchError(f"{source}: no logged answer for this request in data/sourcelog.jsonl (replay mode)")

        data = self._http(source, method, url, params, body, headers or {})
        sha = hashlib.sha256(data).hexdigest()
        call_id = make_call_id(source, request, sha)
        rel = FILES / f"{call_id}_{_safe(name)}"
        target = self.root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        receipt = SourceReceipt(
            call_id=call_id, source=source, tool=tool, args=request, status="finished", http_status=200,
            sha256=sha, bytes=len(data), license=license, attribution=attribution, summary=summary,
            ts_utc=_now(), files=[{"path": str(rel), "sha256": sha, "bytes": len(data)}],
        )
        self._append(receipt)
        self._replay[_request_key(source, request)] = (receipt.as_dict(), target)
        self.receipts.append(receipt)
        return data, receipt

    def _http(self, source: str, method: str, url: str, params: dict[str, Any] | None,
              body: str | None, headers: dict[str, str]) -> bytes:
        wait = self._last.get(source, 0) + self.min_interval_s - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        full = url + ("?" + urllib.parse.urlencode(params, doseq=True) if params else "")
        data = body.encode() if body is not None else None
        req = urllib.request.Request(full, data=data, method=method,
                                     headers={"User-Agent": USER_AGENT, **headers})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                if resp.status not in (200, 206):
                    raise FetchError(f"{source}: HTTP {resp.status} from {url}")
                return resp.read()
        except urllib.error.HTTPError as exc:
            detail = exc.read()[:300].decode("utf-8", "replace")
            raise FetchError(f"{source}: HTTP {exc.code} from {url}: {detail}") from None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise FetchError(f"{source}: cannot reach {url}: {getattr(exc, 'reason', exc)}") from None
        finally:
            self._last[source] = time.monotonic()

    def _append(self, receipt: SourceReceipt) -> None:
        log = self.root / LOG
        log.parent.mkdir(parents=True, exist_ok=True)
        with open(self.root / LOCK, "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with open(log, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(receipt.as_dict(), separators=(",", ":"), ensure_ascii=False) + "\n")


def open_fetcher() -> Fetcher:
    """The worker's fetcher: receipts under CALLLOG_ROOT (or the repo), mode OPENDATA_MODE."""
    root = Path(os.environ.get("CALLLOG_ROOT") or REPO_ROOT)
    return Fetcher(root, mode=os.environ.get("OPENDATA_MODE", "auto"))
