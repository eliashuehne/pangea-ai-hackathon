"""Bounded stage selection through the NVIDIA NIM chat completions endpoint."""

from __future__ import annotations

import json
import logging
import os
from typing import Any

import httpx

ENDPOINT = "https://integrate.api.nvidia.com/v1/chat/completions"
DEFAULT_MODEL = "nvidia/nemotron-3.5-bolt-e4b"
log = logging.getLogger(__name__)
TIMEOUT = httpx.Timeout(12.0, connect=3.0)


class NIMUnavailable(Exception):
    """An optional model decision could not be fetched and can be retried."""


def choose_step(eligible: list[dict[str, Any]], *, client: httpx.Client | None = None) -> str:
    """Pick one dependency-ready step, with the registry order as the default."""
    keys = [step["key"] for step in eligible]
    default = keys[0]
    key = os.environ.get("NVIDIA_API_KEY", "").strip()
    if not key or len(keys) < 2:
        return default

    actions = [{field: step[field] for field in ("key", "status", "outputs") if field in step}
               for step in eligible]
    body = {
        "model": os.environ.get("NVIDIA_NIM_MODEL") or DEFAULT_MODEL,
        "messages": [
            {"role": "system", "content": (
                "Select one step from the JSON list of ready city adaptation analyses. "
                "Prioritize risks to residents and continuity of critical services. "
                "Reply only with an object of the form {\"step\":\"one-provided-key\"}."
            )},
            {"role": "user", "content": json.dumps(actions, separators=(",", ":"))},
        ],
        "temperature": 0,
        "max_tokens": 64,
    }
    if body["model"] == DEFAULT_MODEL:
        body["chat_template_kwargs"] = {"enable_thinking": False}
    post = client.post if client else httpx.post
    try:
        response = post(ENDPOINT, headers={"Authorization": f"Bearer {key}"},
                        json=body, timeout=TIMEOUT, follow_redirects=False)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
        log.warning("NVIDIA NIM decision failed (model=%s, HTTP=%s)", body["model"], status)
        raise NIMUnavailable("The NVIDIA model is unavailable. Retry to continue from the last completed step.") from None
    try:
        content = response.json()["choices"][0]["message"]["content"]
        chosen = json.loads(content)["step"]
    except (TypeError, ValueError, KeyError, IndexError):
        return default
    return chosen if chosen in keys else default
