"""The PangeAI toolkit as the worker sees it.

Two implementations behind one ``Toolkit`` interface:

* ``LiveToolkit`` calls https://mcp.pangeai.com/mcp with the MCP Python SDK and the
  OAuth token from ``python -m twin_api.pangeai login``. Every call goes through
  ``scripts/calllog.py``, so the worker's receipts have the same format, real call
  ids and downloaded files as the calls Claude Code sessions log through the hook.
* ``ReplayToolkit`` answers from the repo's ``data/calllog.jsonl`` and ``data/raw/``:
  a call with the same tool and arguments as a logged, finished call returns that
  call. It needs no credentials and makes no network calls, for tests, local runs
  and cities the team has already fetched.

``PANGEAI_TOOLKIT`` picks ``live``, ``replay`` or ``auto`` (the default: live when a
token file exists, otherwise replay).
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import unicodedata
import uuid
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any, Protocol

from ..calllog import iter_calls
from ..paths import REPO_ROOT

MCP_URL = os.environ.get("PANGEAI_MCP_URL", "https://mcp.pangeai.com/mcp")
DEFAULT_TOKEN_FILE = "/app/auth/pangeai.json"


@dataclass
class ToolResult:
    """One answer of a toolkit call, read from its call-log entry."""

    tool: str
    args: dict[str, Any]
    status: str  # finished, call_again, refused, error, unknown
    call_id: str | None
    data_version: str | None
    summary: str | None
    payload: Any
    retry_after_s: float | None
    message: str | None
    files: list[Path] = field(default_factory=list)  # absolute paths of downloaded exports
    file_records: list[dict[str, Any]] = field(default_factory=list)  # as in the call log
    ts_utc: str | None = None
    extras: dict[str, Any] | None = None  # refusal extras, e.g. area_too_large children
    parts: list[ToolResult] = field(default_factory=list)  # leaf parts of a split export

    @property
    def finished(self) -> bool:
        return self.status == "finished" and self.call_id is not None

    @property
    def call_ids(self) -> list[str]:
        """The call ids of every part, or this call's own id. For receipts."""
        if self.parts:
            return [c for part in self.parts for c in part.call_ids]
        return [self.call_id] if self.call_id else []


def result_from_entry(entry: dict[str, Any], root: Path) -> ToolResult:
    response = entry.get("response")
    body = response if isinstance(response, dict) else {}
    message = None
    if body.get("code") or body.get("message"):
        message = " ".join(str(body[k]) for k in ("message", "hint") if body.get(k))
    elif isinstance(response, str):
        message = response[:2000]
    files = [root / f["path"] for f in entry.get("files", []) if f.get("path")]
    status = entry.get("status") or "unknown"
    if body.get("code") and not entry.get("call_id"):
        status = "refused"
    return ToolResult(
        tool=entry["tool"],
        args=entry.get("args") or {},
        status=status,
        call_id=entry.get("call_id"),
        data_version=entry.get("data_version"),
        summary=body.get("summary"),
        payload=body.get("payload"),
        retry_after_s=body.get("retry_after_s"),
        message=message,
        files=files,
        file_records=list(entry.get("files", [])),
        ts_utc=entry.get("ts_utc"),
        extras=body.get("extras") if isinstance(body.get("extras"), dict) else None,
    )


class Toolkit(Protocol):
    name: str

    async def call(self, tool: str, args: dict[str, Any], *, session: str) -> ToolResult: ...

    async def aclose(self) -> None: ...


class ToolkitUnavailable(RuntimeError):
    """The toolkit cannot be used (not logged in, server unreachable)."""


# ---------------------------------------------------------------------------
# Replay


def _fold(value: Any) -> Any:
    """Case- and accent-insensitive form of find_place names, so 'Valencia' finds 'València'."""
    if isinstance(value, str):
        return unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode().strip().lower()
    return value


def _key(tool: str, args: dict[str, Any]) -> str:
    if tool == "find_place":
        args = {k: _fold(v) for k, v in args.items()}
    return tool + " " + json.dumps(args, sort_keys=True, separators=(",", ":"))


class ReplayToolkit:
    name = "replay"

    def __init__(self, root: Path = REPO_ROOT) -> None:
        self.root = root
        self._calls: dict[str, dict[str, Any]] = {}
        log = root / "data/calllog.jsonl"
        if log.is_file():
            for entry in iter_calls(log, skip_invalid=True):
                if entry.get("status") != "finished" or not entry.get("call_id"):
                    continue
                files = entry.get("files", [])
                if any(not f.get("path") or not (root / f["path"]).is_file() for f in files):
                    continue
                # The last finished call with these arguments wins.
                self._calls[_key(entry["tool"], entry.get("args") or {})] = entry

    async def call(self, tool: str, args: dict[str, Any], *, session: str) -> ToolResult:
        entry = self._calls.get(_key(tool, args))
        if entry is None:
            return ToolResult(
                tool=tool, args=args, status="error", call_id=None, data_version=None,
                summary=None, payload=None, retry_after_s=None,
                message=(
                    "Replay mode: data/calllog.jsonl has no finished call with these arguments. "
                    "A live import (worker with a PangeAI login) fetches it."
                ),
            )
        return result_from_entry(entry, self.root)

    async def aclose(self) -> None:
        pass


# ---------------------------------------------------------------------------
# Live


def load_calllog() -> ModuleType:
    """scripts/calllog.py, the one writer of the call log.

    The worker sets CALLLOG_ROOT to a persistent volume, so its entries and downloads
    land in <root>/data/calllog.jsonl and <root>/data/raw/ with the repo's layout.
    """
    path = Path(os.environ.get("CALLLOG_SCRIPT") or REPO_ROOT / "scripts/calllog.py")
    spec = importlib.util.spec_from_file_location("calllog", path)
    if spec is None or spec.loader is None:
        raise ToolkitUnavailable(f"call log writer not found at {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def token_file() -> Path:
    return Path(os.environ.get("PANGEAI_TOKEN_FILE") or DEFAULT_TOKEN_FILE)


class LiveToolkit:
    name = "live"

    def __init__(self) -> None:
        self._stack = AsyncExitStack()
        self._session = None
        self._lock = asyncio.Lock()
        self.calllog = load_calllog()

    async def connect(self) -> None:
        from mcp import ClientSession
        from mcp.client.streamable_http import streamablehttp_client

        from .auth import oauth_provider

        auth = oauth_provider(token_file(), interactive=False)
        try:
            read, write, _ = await self._stack.enter_async_context(
                streamablehttp_client(MCP_URL, auth=auth, timeout=60, sse_read_timeout=300)
            )
            session = await self._stack.enter_async_context(ClientSession(read, write))
            await session.initialize()
        except BaseException:
            await self._stack.aclose()
            raise
        self._session = session

    async def call(self, tool: str, args: dict[str, Any], *, session: str) -> ToolResult:
        if self._session is None:
            raise ToolkitUnavailable("not connected")
        async with self._lock:
            result = await self._session.call_tool(tool, args)
        blocks = [block.model_dump(mode="json", exclude_none=True) for block in result.content]
        if not blocks and result.structuredContent is not None:
            blocks = [{"type": "text", "text": json.dumps(result.structuredContent)}]
        # record() downloads export files at once (links expire after about five minutes)
        # and appends the entry under the log's file lock.
        entry = await asyncio.to_thread(
            self.calllog.record,
            f"mcp__pangeai__{tool}",
            args,
            blocks,
            f"worker_{uuid.uuid4().hex}",
            source="worker",
            session=session,
            ts=None,
            is_error=bool(result.isError),
        )
        if entry is None:  # cannot happen with a fresh tool_use_id; keep the type honest
            raise ToolkitUnavailable("call log refused the entry")
        return result_from_entry(entry, Path(self.calllog.ROOT))

    async def aclose(self) -> None:
        await self._stack.aclose()


async def open_toolkit() -> Toolkit:
    choice = os.environ.get("PANGEAI_TOOLKIT", "auto")
    if choice == "auto":
        choice = "live" if token_file().is_file() else "replay"
    if choice == "replay":
        root = Path(os.environ.get("TWIN_FIXTURE_ROOT") or REPO_ROOT)
        return ReplayToolkit(root)
    if choice == "live":
        toolkit = LiveToolkit()
        try:
            await toolkit.connect()
        except Exception as exc:  # noqa: BLE001 - report why, never the token
            raise ToolkitUnavailable(f"cannot reach PangeAI: {type(exc).__name__}: {exc}") from None
        return toolkit
    raise RuntimeError("PANGEAI_TOOLKIT must be 'live', 'replay' or 'auto'")
