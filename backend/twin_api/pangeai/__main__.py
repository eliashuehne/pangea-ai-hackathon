"""PangeAI connection of the worker.

  python -m twin_api.pangeai login    one-time browser approval; stores the token
      --listen  take the browser's redirect on 127.0.0.1:8765 (machine with a browser)
      --open    also open the approval page in the default browser
  python -m twin_api.pangeai status   checks that the stored token works

On the oc server, run it inside the worker container so the token lands on the
worker's private volume (see docs/project-workflow.md).
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from .toolkit import MCP_URL, token_file


async def _connect(interactive: bool, listen: bool = False, open_browser: bool = False) -> list[str]:
    from mcp import ClientSession
    from mcp.client.streamable_http import streamablehttp_client

    from .auth import oauth_provider

    auth = oauth_provider(token_file(), interactive=interactive, listen=listen, open_browser=open_browser)
    async with streamablehttp_client(MCP_URL, auth=auth, timeout=60) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            return sorted(tool.name for tool in tools.tools)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=["login", "status"])
    parser.add_argument("--listen", action="store_true")
    parser.add_argument("--open", action="store_true", dest="open_browser")
    ns = parser.parse_args()
    try:
        names = asyncio.run(_connect(interactive=ns.command == "login", listen=ns.listen,
                                     open_browser=ns.open_browser))
    except Exception as exc:  # noqa: BLE001 - a CLI reports and exits
        print(f"PangeAI {ns.command} failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(f"Connected to {MCP_URL}. Token file: {token_file()}. Tools: {', '.join(names)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
