"""Who may use the admin routes.

The app is reachable two ways (docs/DEPLOY.md): the team listener, served on the
tailnet, and the judge listener behind Tailscale Funnel. nginx refuses
``/api/v1/admin/`` on the judge listener. As a second line, the API refuses every
request that Tailscale marks as Funnel traffic: Tailscale serve sets
``Tailscale-Funnel-Request: ?1`` on requests from the public internet and strips
the header from anything a client sends, so it cannot be forged or removed. This
also holds while Funnel still points at the team listener.
"""

from __future__ import annotations

from fastapi import HTTPException, Request

FUNNEL_HEADER = "tailscale-funnel-request"
LOGIN_HEADER = "tailscale-user-login"


def is_public(request: Request) -> bool:
    """True when the request came in from the internet through Tailscale Funnel."""
    return FUNNEL_HEADER in request.headers


def require_admin(request: Request) -> str | None:
    """FastAPI dependency: refuses Funnel traffic with 403. Returns the tailnet login, if any."""
    if is_public(request):
        raise HTTPException(status_code=403, detail="Admin actions are available only on the team tailnet")
    return request.headers.get(LOGIN_HEADER)
