"""Bounded stage selection through NVIDIA NIM or Nous Research chat completions."""

from __future__ import annotations

import json
import logging
import os
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Iterator, Literal

import httpx
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from ..db import app_settings

ProviderId = Literal["nvidia", "nous"]

ENDPOINT = "https://integrate.api.nvidia.com/v1/chat/completions"
DEFAULT_MODEL = "nvidia/nemotron-3.5-bolt-e4b"
SETTING_KEY = "save_city_llm"
log = logging.getLogger(__name__)


@dataclass(frozen=True)
class ProviderSpec:
    id: ProviderId
    label: str
    endpoint: str
    default_model: str
    models: tuple[str, ...]
    env_key: str
    env_model: str
    timeout_s: float
    max_tokens: int


PROVIDERS: dict[ProviderId, ProviderSpec] = {
    "nvidia": ProviderSpec(
        id="nvidia",
        label="NVIDIA NIM",
        endpoint=ENDPOINT,
        default_model=DEFAULT_MODEL,
        models=(DEFAULT_MODEL, "meta/llama-3.3-70b-instruct"),
        env_key="NVIDIA_API_KEY",
        env_model="NVIDIA_NIM_MODEL",
        timeout_s=12.0,
        max_tokens=64,
    ),
    "nous": ProviderSpec(
        id="nous",
        label="Nous Research",
        endpoint="https://inference-api.nousresearch.com/v1/chat/completions",
        default_model="stealth/tinsel-alpha",
        models=("stealth/tinsel-alpha",),
        env_key="NOUS_API_KEY",
        env_model="NOUS_MODEL",
        timeout_s=25.0,
        max_tokens=1024,
    ),
}
TIMEOUT = httpx.Timeout(12.0, connect=3.0)
_ACTIVE_ENGINE: ContextVar[Engine | None] = ContextVar("save_city_llm_engine", default=None)


@contextmanager
def using_engine(engine: Engine | None) -> Iterator[None]:
    """Bind the database engine for choose_step calls made without an explicit engine arg."""
    token = _ACTIVE_ENGINE.set(engine)
    try:
        yield
    finally:
        _ACTIVE_ENGINE.reset(token)


class NIMUnavailable(Exception):
    """An optional model decision could not be fetched and can be retried."""


def _default_provider() -> ProviderId:
    configured = os.environ.get("SAVE_CITY_LLM_PROVIDER", "").strip().lower()
    if configured in PROVIDERS:
        return configured  # type: ignore[return-value]
    if os.environ.get("NVIDIA_API_KEY", "").strip():
        return "nvidia"
    if os.environ.get("NOUS_API_KEY", "").strip():
        return "nous"
    return "nvidia"


def _default_model(spec: ProviderSpec) -> str:
    return os.environ.get(spec.env_model, "").strip() or spec.default_model


def get_llm_settings(engine: Engine | None = None) -> tuple[ProviderId, str]:
    """Return the active (provider, model) from app_settings, falling back to env defaults."""
    if engine is not None:
        try:
            with engine.connect() as connection:
                stored = connection.scalar(
                    select(app_settings.c.value).where(app_settings.c.key == SETTING_KEY)
                )
            if isinstance(stored, dict):
                provider = stored.get("provider")
                if provider in PROVIDERS:
                    spec = PROVIDERS[provider]
                    model = str(stored.get("model") or "").strip() or _default_model(spec)
                    return spec.id, model
        except SQLAlchemyError:
            log.debug("Could not read %s from app_settings; falling back to env", SETTING_KEY)

    provider = _default_provider()
    return provider, _default_model(PROVIDERS[provider])


def save_llm_settings(engine: Engine, *, provider: ProviderId, model: str | None = None) -> tuple[ProviderId, str]:
    """Persist the Save the city planner provider and model in app_settings."""
    if provider not in PROVIDERS:
        raise ValueError(f"Unsupported LLM provider: {provider}")
    spec = PROVIDERS[provider]
    chosen_model = (model or "").strip() or _default_model(spec)
    payload = {"provider": spec.id, "model": chosen_model}
    stmt = pg_insert(app_settings).values(key=SETTING_KEY, value=payload, updated_at=func.now())
    stmt = stmt.on_conflict_do_update(
        index_elements=[app_settings.c.key],
        set_={"value": payload, "updated_at": func.now()},
    )
    with engine.begin() as connection:
        connection.execute(stmt)
    return spec.id, chosen_model


def _build_body(spec: ProviderSpec, model: str, actions: list[dict[str, Any]]) -> dict[str, Any]:
    body: dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": (
                "Select one step from the JSON list of ready city adaptation analyses. "
                "Prioritize risks to residents and continuity of critical services. "
                "Reply only with an object of the form {\"step\":\"one-provided-key\"}."
            )},
            {"role": "user", "content": json.dumps(actions, separators=(",", ":"))},
        ],
        "temperature": 0,
        "max_tokens": spec.max_tokens,
    }
    if spec.id == "nvidia" and model == DEFAULT_MODEL:
        body["chat_template_kwargs"] = {"enable_thinking": False}
    elif spec.id == "nous" and model == "stealth/tinsel-alpha":
        # Tinsel Alpha mandates reasoning tokens against max_tokens; low effort keeps latency bounded.
        body["reasoning"] = {"effort": "low"}
    return body


def choose_step(
    eligible: list[dict[str, Any]],
    *,
    client: httpx.Client | None = None,
    engine: Engine | None = None,
    provider: ProviderId | None = None,
    model: str | None = None,
) -> str:
    """Pick one dependency-ready step, with the registry order as the default."""
    keys = [step["key"] for step in eligible]
    default = keys[0]
    if len(keys) < 2:
        return default

    if provider is not None:
        if provider not in PROVIDERS:
            raise ValueError(f"Unsupported LLM provider: {provider}")
        active_provider = provider
        active_model = (model or "").strip() or _default_model(PROVIDERS[provider])
    else:
        active_provider, stored_model = get_llm_settings(engine if engine is not None else _ACTIVE_ENGINE.get())
        active_model = (model or "").strip() or stored_model

    spec = PROVIDERS[active_provider]
    key = os.environ.get(spec.env_key, "").strip()
    if not key:
        return default

    actions = [{field: step[field] for field in ("key", "status", "outputs") if field in step}
               for step in eligible]
    body = _build_body(spec, active_model, actions)
    timeout = TIMEOUT if spec.id == "nvidia" else httpx.Timeout(spec.timeout_s, connect=3.0)
    post = client.post if client else httpx.post
    try:
        response = post(spec.endpoint, headers={"Authorization": f"Bearer {key}"},
                        json=body, timeout=timeout, follow_redirects=False)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
        log.warning("%s decision failed (model=%s, HTTP=%s)", spec.label, body["model"], status)
        raise NIMUnavailable(
            f"The {spec.label} model is unavailable. Retry to continue from the last completed step."
        ) from None
    try:
        content = response.json()["choices"][0]["message"]["content"]
        chosen = json.loads(content)["step"]
    except (TypeError, ValueError, KeyError, IndexError):
        return default
    return chosen if chosen in keys else default
