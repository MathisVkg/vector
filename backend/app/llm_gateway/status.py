"""`GET /llm/status` data: is the assistant on, reachable, and which models the server has.

The server is asked (`GET {base}/models`, 3 s timeout) at most every 30 s.
"""

import time
from typing import Any
from urllib.parse import urlsplit

import httpx2 as httpx
from pydantic import BaseModel

from app.config import get_settings
from app.llm_gateway import client

CACHE_S = 30.0
PROBE_TIMEOUT_S = 3.0

_cache: tuple[float, "LlmStatus"] | None = None


class LlmStatus(BaseModel):
    enabled: bool
    base_url_host: str  # host[:port] only: never the key or a path with credentials
    model: str
    reachable: bool
    models: list[str]
    model_available: bool | None  # null when not reachable
    last_latency_ms: int | None
    checked_at: float  # unix time of the probe


def host_of(url: str) -> str:
    parts = urlsplit(url.strip())
    host = parts.hostname or ""
    return f"{host}:{parts.port}" if parts.port else host


def reset_cache() -> None:
    global _cache
    _cache = None


async def get_status() -> LlmStatus:
    global _cache
    now = time.monotonic()
    if _cache is not None and now - _cache[0] < CACHE_S:
        cached = _cache[1]
        return cached.model_copy(update={"last_latency_ms": client.last_latency_ms()})
    settings = get_settings()
    enabled = client.configured(settings)
    models: list[str] = []
    reachable = False
    if enabled:
        try:
            async with client.http_client(settings, PROBE_TIMEOUT_S) as http:
                resp = await http.get("models")
                resp.raise_for_status()
                data: Any = resp.json()
                models = sorted(str(m["id"]) for m in data.get("data", []) if "id" in m)
                reachable = True
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
            reachable = False
    model = settings.LLM_MODEL.strip()
    status = LlmStatus(
        enabled=enabled,
        base_url_host=host_of(settings.LLM_BASE_URL),
        model=model,
        reachable=reachable,
        models=models,
        model_available=(model in models) if reachable else None,
        last_latency_ms=client.last_latency_ms(),
        checked_at=time.time(),
    )
    _cache = (now, status)
    return status
