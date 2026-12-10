"""`GET /llm/status` data: is the assistant on, reachable, which server and models (TASK-018).

The status is kept in memory and answered at once, never by asking the model server on the
request: a background loop probes the server (`GET {base}/models`, 1.5 s timeout) every 60 s,
and a failed model call asks for a new probe straight away. Before the first probe has finished
the answer says `checking: true` (the frontend asks again a moment later).

TASK-019: when a probe finds the server reachable and the one before did not (the first probe
after the backend starts, or the server came back), one background goal suggestion warms the
model up (`goal_suggest.warm_up`; logged as `goal_suggest_warmup`, not a user call), so the
person's first Suggest does not wait for the model to load.
"""

import asyncio
import contextlib
import logging
import time
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx2 as httpx
from pydantic import BaseModel

from app.config import get_settings
from app.llm_gateway import client

logger = logging.getLogger(__name__)

REFRESH_S = 60.0
PROBE_TIMEOUT_S = 1.5

Server = Literal["ollama", "lm_studio", "openai_compatible", "unknown"]


class LlmStatus(BaseModel):
    enabled: bool
    server: Server  # guessed from the /models answer and the port
    base_url_host: str  # host[:port] only: never the key or a path with credentials
    model: str
    reachable: bool  # false until the first probe has finished
    checking: bool  # no probe has finished yet for these settings, or one is running
    models: list[str]
    model_available: bool | None  # null when not reachable
    checked_at: float | None  # unix time of the last finished probe
    last_latency_ms: int | None  # the last model call (any feature)
    last_call_at: float | None
    last_call_ok: bool | None
    last_call_feature: str | None


# The last probe, with the settings it was made for (a settings change means a new probe).
_probe: tuple[tuple[str, str, bool], dict[str, Any]] | None = None
_task: "asyncio.Task[None] | None" = None
_warmup: "asyncio.Task[None] | None" = None


def host_of(url: str) -> str:
    parts = urlsplit(url.strip())
    host = parts.hostname or ""
    return f"{host}:{parts.port}" if parts.port else host


def server_kind(url: str, owners: list[str]) -> Server:
    """Ollama lists models as owned by "library" (or a user name) and listens on 11434;
    LM Studio says "organization_owner" and listens on 1234."""
    port = urlsplit(url.strip()).port
    if "organization_owner" in owners or (port == 1234 and not owners):
        return "lm_studio"
    if "library" in owners or port == 11434:
        return "ollama"
    return "openai_compatible" if owners else "unknown"


def model_matches(model: str, models: list[str]) -> bool:
    """Ollama lists `name:latest` for a model asked for as `name`."""
    return model in models or (":" not in model and f"{model}:latest" in models)


def reset_cache() -> None:
    """Forget the probe (tests, settings changes)."""
    global _probe, _task, _warmup
    _probe = None
    _warmup = None
    _task = None


def _key() -> tuple[str, str, bool]:
    s = get_settings()
    return (s.LLM_BASE_URL.strip(), s.LLM_MODEL.strip(), client.configured(s))


async def refresh() -> None:
    """Probe the server once and keep the result (never raises)."""
    global _probe
    settings = get_settings()
    key = _key()
    found: dict[str, Any] = {"reachable": False, "models": [], "owners": []}
    if key[2]:
        try:
            async with (
                asyncio.timeout(PROBE_TIMEOUT_S),
                client.http_client(settings, PROBE_TIMEOUT_S) as http,
            ):
                resp = await http.get("models")
                resp.raise_for_status()
                data: Any = resp.json()
                rows = [m for m in data.get("data", []) if isinstance(m, dict) and "id" in m]
                found = {
                    "reachable": True,
                    "models": sorted(str(m["id"]) for m in rows),
                    "owners": sorted({str(m.get("owned_by", "")) for m in rows} - {""}),
                }
        except (TimeoutError, httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
            pass
    found["checked_at"] = time.time()
    was = bool(_probe is not None and _probe[0] == key and _probe[1]["reachable"])
    _probe = (key, found)
    if found["reachable"] and not was and settings.LLM_WARMUP:
        start_warmup()


def start_warmup() -> None:
    """TASK-019: one background goal suggestion (never blocks; one at a time)."""
    global _warmup
    if _warmup is not None and not _warmup.done():
        return
    from app.planner import goal_suggest  # here: goal_suggest imports the gateway

    try:
        _warmup = asyncio.get_running_loop().create_task(goal_suggest.warm_up())
    except RuntimeError:
        return


def request_refresh() -> None:
    """Start a probe in the background unless one is running (needs a running event loop)."""
    global _task
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    if _task is not None and not _task.done() and _task.get_loop() is loop:
        return
    _task = loop.create_task(refresh())


async def run_loop() -> None:
    """The app's background refresher (started in the lifespan)."""
    while True:
        try:
            await refresh()
        except Exception:  # the loop must survive anything
            logger.exception("LLM status probe failed")
        await asyncio.sleep(REFRESH_S)


def call_failed() -> None:
    """A model call could not reach the server or timed out: check again now."""
    request_refresh()


def get_status() -> LlmStatus:
    """The kept status, at once. Starts a probe when there is none for the current settings,
    or when the kept one is older than two refresh periods (no background loop)."""
    settings = get_settings()
    key = _key()
    probe = _probe[1] if _probe is not None and _probe[0] == key else None
    if key[2] and (probe is None or time.time() - probe["checked_at"] > 2 * REFRESH_S):
        request_refresh()
    running = _task is not None and not _task.done()
    model = key[1]
    reachable = bool(probe and probe["reachable"])
    models: list[str] = probe["models"] if probe else []
    last = client.last_call()
    return LlmStatus(
        enabled=key[2],
        server=server_kind(settings.LLM_BASE_URL, probe["owners"] if probe else []),
        base_url_host=host_of(settings.LLM_BASE_URL),
        model=model,
        reachable=reachable,
        checking=key[2] and (probe is None or running),
        models=models,
        model_available=model_matches(model, models) if reachable else None,
        checked_at=probe["checked_at"] if probe else None,
        last_latency_ms=client.last_latency_ms(),
        last_call_at=last.at if last else None,
        last_call_ok=last.ok if last else None,
        last_call_feature=last.feature if last else None,
    )


async def stop(task: "asyncio.Task[None]") -> None:
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
