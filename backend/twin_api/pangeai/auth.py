"""OAuth for the worker's PangeAI connection.

The token lives in one JSON file (``PANGEAI_TOKEN_FILE``, mode 600) on a private
Docker volume of the deployment. It is created once with
``python -m twin_api.pangeai login`` and refreshed by the MCP SDK afterwards.
It never goes into the repo, an image or GitHub.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from mcp.client.auth import OAuthClientProvider
from mcp.shared.auth import OAuthClientInformationFull, OAuthClientMetadata, OAuthToken

# Two ways to receive the code. On a machine with a browser, ``listen=True`` serves
# this address on 127.0.0.1 and takes the code from the browser's redirect. On a
# headless server nothing listens: the browser shows a failed page whose address
# carries the code, and the person pastes that address into the terminal.
CALLBACK_PORT = 8765
# PangeAI accepts http redirects only on a loopback IP, not the name localhost.
REDIRECT_URI = f"http://127.0.0.1:{CALLBACK_PORT}/callback"


class FileTokenStorage:
    def __init__(self, path: Path) -> None:
        self.path = path

    def _read(self) -> dict:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}

    def _write(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.replace(tmp, self.path)

    async def get_tokens(self) -> OAuthToken | None:
        raw = self._read().get("tokens")
        return OAuthToken.model_validate(raw) if raw else None

    async def set_tokens(self, tokens: OAuthToken) -> None:
        data = self._read()
        data["tokens"] = tokens.model_dump(mode="json", exclude_none=True)
        self._write(data)

    async def get_client_info(self) -> OAuthClientInformationFull | None:
        raw = self._read().get("client")
        return OAuthClientInformationFull.model_validate(raw) if raw else None

    async def set_client_info(self, client_info: OAuthClientInformationFull) -> None:
        data = self._read()
        data["client"] = client_info.model_dump(mode="json", exclude_none=True)
        self._write(data)


class NativeClientMetadata(OAuthClientMetadata):
    """Registers as a native (RFC 8252) client. PangeAI refuses http loopback
    redirects for the default "web" application type."""

    application_type: str = "native"


class LoginRequired(RuntimeError):
    pass


def parse_callback(address: str) -> tuple[str, str | None]:
    query = parse_qs(urlsplit(address).query)
    if "code" not in query:
        raise LoginRequired("the callback address has no code parameter: " + query.get("error", ["?"])[0])
    return query["code"][0], query.get("state", [None])[0]


class CallbackServer:
    """Receives the one OAuth redirect on 127.0.0.1:CALLBACK_PORT."""

    def __init__(self) -> None:
        self.result: tuple[str, str | None] | Exception | None = None
        self.done = threading.Event()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802 - http.server API
                if not self.path.startswith("/callback"):
                    self.send_error(404)
                    return
                try:
                    outer.result = parse_callback(self.path)
                    body = b"PangeAI login received. You can close this tab."
                    self.send_response(200)
                except LoginRequired as exc:
                    outer.result = exc
                    body = str(exc).encode()
                    self.send_response(400)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.end_headers()
                self.wfile.write(body)
                outer.done.set()

            def log_message(self, *args):
                pass

        self.server = HTTPServer(("127.0.0.1", CALLBACK_PORT), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    async def wait(self, timeout: float = 600) -> tuple[str, str | None]:
        ok = await asyncio.to_thread(self.done.wait, timeout)
        self.server.shutdown()
        if not ok:
            raise LoginRequired("no browser approval within 10 minutes")
        if isinstance(self.result, Exception):
            raise self.result
        assert self.result is not None
        return self.result


def oauth_provider(path: Path, *, interactive: bool, server_url: str | None = None,
                   listen: bool = False, open_browser: bool = False) -> OAuthClientProvider:
    from .toolkit import MCP_URL

    server = CallbackServer() if interactive and listen else None

    async def redirect(url: str) -> None:
        if not interactive:
            raise LoginRequired("PangeAI login missing or expired: run python -m twin_api.pangeai login")
        if server is not None:
            print("\nApprove the PangeAI access in the browser:\n", file=sys.stderr)
            print(url, file=sys.stderr, flush=True)
            if open_browser:
                webbrowser.open(url)
            return
        print("\n1. Open this address in a browser where you can sign in to PangeAI:\n", file=sys.stderr)
        print(url, file=sys.stderr)
        print(
            "\n2. Approve. The browser then tries to open 127.0.0.1:8765 and shows an error page."
            "\n3. Copy that page's full address from the address bar and paste it here.\n",
            file=sys.stderr,
        )

    async def callback() -> tuple[str, str | None]:
        if server is not None:
            return await server.wait()
        return parse_callback(input("Address: ").strip())

    metadata = NativeClientMetadata(
        client_name="Pangea digital twin worker",
        redirect_uris=[REDIRECT_URI],
        grant_types=["authorization_code", "refresh_token"],
        response_types=["code"],
        token_endpoint_auth_method="none",
    )
    return OAuthClientProvider(
        server_url=server_url or MCP_URL,
        client_metadata=metadata,
        storage=FileTokenStorage(path),
        redirect_handler=redirect,
        callback_handler=callback,
    )
