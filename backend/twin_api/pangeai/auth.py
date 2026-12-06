"""OAuth for the worker's PangeAI connection.

The token lives in one JSON file (``PANGEAI_TOKEN_FILE``, mode 600) on a private
Docker volume of the deployment. It is created once with
``python -m twin_api.pangeai login`` and refreshed by the MCP SDK afterwards.
It never goes into the repo, an image or GitHub.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from mcp.client.auth import OAuthClientProvider
from mcp.shared.auth import OAuthClientInformationFull, OAuthClientMetadata, OAuthToken

# Nothing listens here. After the browser approval, the browser shows a failed page
# whose address carries the code; the person pastes that address into the terminal.
# This works on a headless server without port forwarding.
REDIRECT_URI = "http://localhost:8765/callback"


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


class LoginRequired(RuntimeError):
    pass


def oauth_provider(path: Path, *, interactive: bool, server_url: str | None = None) -> OAuthClientProvider:
    from .toolkit import MCP_URL

    async def redirect(url: str) -> None:
        if not interactive:
            raise LoginRequired("PangeAI login missing or expired: run python -m twin_api.pangeai login")
        print("\n1. Open this address in a browser where you can sign in to PangeAI:\n", file=sys.stderr)
        print(url, file=sys.stderr)
        print(
            "\n2. Approve. The browser then tries to open localhost:8765 and shows an error page."
            "\n3. Copy that page's full address from the address bar and paste it here.\n",
            file=sys.stderr,
        )

    async def callback() -> tuple[str, str | None]:
        pasted = input("Address: ").strip()
        query = parse_qs(urlsplit(pasted).query)
        if "code" not in query:
            raise LoginRequired("the pasted address has no code parameter")
        return query["code"][0], query.get("state", [None])[0]

    metadata = OAuthClientMetadata(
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
