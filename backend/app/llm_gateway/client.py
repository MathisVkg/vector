"""OpenAI-compatible chat client: the only code that talks to a model (architecture §5).

One feature call (`call`):
1. waits for the single model slot (a home GPU serves one request well),
2. asks for structured output (`response_format: json_schema`), temperature 0,
3. on a rejected `response_format` or an invalid answer, retries once with the schema written
   into the prompt,
4. strips a leading `<think>…</think>` block, parses the JSON, validates it with Pydantic and
   runs the feature's own checks,
5. logs the call in `llm_calls`.

Anything that goes wrong (off, down, slow, invalid) returns `value=None`: the caller uses its
deterministic fallback. The whole call, including the wait for the slot, is limited by the
feature's timeout (`LLM_SUGGEST_TIMEOUT_S`, `LLM_PLANNER_TIMEOUT_S`, `LLM_EXPLAIN_TIMEOUT_S`;
`LLM_TIMEOUT_S` for any other call). A call that can't reach the server or times out asks the
status for a new probe (TASK-018).

Servers: LM Studio and Ollama (TASK-018) both take `response_format: json_schema` (Ollama passes
the schema on as its `format`), map `max_tokens` to their token limit and answer
`finish_reason: "length"` when it was hit.
"""

import asyncio
import json
import logging
import re
import time
import uuid
import weakref
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx2 as httpx
from pydantic import BaseModel, ValidationError

from app.config import Settings, get_settings
from app.db import get_async_sessionmaker
from app.llm_gateway.prompts import Prompt
from app.llm_gateway.tables import LlmCall

logger = logging.getLogger(__name__)

THINK = re.compile(r"^\s*<think>.*?</think>\s*", re.DOTALL | re.IGNORECASE)
FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL)

# Tests (and nothing else) replace the transport with a fake OpenAI-compatible server.
_transport: httpx.AsyncBaseTransport | None = None
_semaphores: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore]" = (
    weakref.WeakKeyDictionary()
)
_last_latency_ms: int | None = None


@dataclass(frozen=True)
class LastCall:
    at: float  # unix time
    feature: str
    ok: bool
    latency_ms: int


_last_call: LastCall | None = None


def set_transport(transport: httpx.AsyncBaseTransport | None) -> None:
    global _transport
    _transport = transport


def last_latency_ms() -> int | None:
    return _last_latency_ms


def last_call() -> LastCall | None:
    return _last_call


def reset_state() -> None:
    """Forget the transport and the last latency (tests)."""
    global _last_latency_ms, _last_call
    set_transport(None)
    _last_latency_ms = None
    _last_call = None


def _semaphore() -> asyncio.Semaphore:
    """One model call at a time (per event loop; the app runs one loop)."""
    loop = asyncio.get_running_loop()
    sem = _semaphores.get(loop)
    if sem is None:
        sem = _semaphores[loop] = asyncio.Semaphore(1)
    return sem


def configured(settings: Settings | None = None) -> bool:
    s = settings or get_settings()
    return bool(s.LLM_ENABLED and s.LLM_BASE_URL.strip() and s.LLM_MODEL.strip())


def http_client(settings: Settings, timeout: float) -> httpx.AsyncClient:
    headers = {}
    if key := settings.LLM_API_KEY.get_secret_value():
        headers["Authorization"] = f"Bearer {key}"
    return httpx.AsyncClient(
        base_url=settings.LLM_BASE_URL.rstrip("/") + "/",
        headers=headers,
        timeout=timeout,
        transport=_transport,
    )


@dataclass
class CallResult[T: BaseModel]:
    value: T | None  # None = use the fallback
    model: str
    latency_ms: int
    error: str | None = None
    truncated: bool = False  # an answer stopped at max_tokens (finish_reason "length")

    @property
    def ok(self) -> bool:
        return self.value is not None


class _Rejected(Exception):
    """The server refused the request format (`response_format`)."""


class _Truncated(Exception):
    """The answer stopped at `max_tokens` (finish_reason "length"): never parsed (TASK-012)."""


def clean_output(text: str) -> str:
    """Drop a leading <think> block and a Markdown code fence around the JSON."""
    text = THINK.sub("", text, count=1)
    if m := FENCE.match(text):
        text = m.group(1)
    return text.strip()


def _schema_prompt(schema: type[BaseModel]) -> str:
    return (
        "\n\nAnswer with one JSON object only, no other text, matching this JSON schema:\n"
        + json.dumps(schema.model_json_schema(), separators=(",", ":"))
    )


async def _ask(
    client: httpx.AsyncClient,
    settings: Settings,
    messages: list[dict[str, str]],
    schema: type[BaseModel],
    structured: bool,
    model: str,
    max_tokens: int | None = None,
) -> str:
    body: dict[str, Any] = {
        "model": model,
        "temperature": 0,
        "messages": messages,
        "stream": False,
    }
    if max_tokens:
        body["max_tokens"] = max_tokens
    if structured:
        body["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": schema.__name__, "schema": schema.model_json_schema()},
        }
    resp = await client.post("chat/completions", json=body)
    if structured and 400 <= resp.status_code < 500:
        raise _Rejected(f"response_format rejected ({resp.status_code})")
    resp.raise_for_status()
    data = resp.json()
    choice = data["choices"][0]
    if choice.get("finish_reason") == "length":
        raise _Truncated()
    return choice["message"]["content"] or ""


def _parse[T: BaseModel](raw: str, schema: type[T]) -> T:
    return schema.model_validate_json(clean_output(raw))


async def call[T: BaseModel](
    *,
    feature: str,
    prompt: Prompt,
    system: str,
    user: str,
    schema: type[T],
    log_input: dict[str, Any],
    user_id: uuid.UUID | None,
    check: Callable[[T], str | None] | None = None,
    model: str | None = None,
    timeout: float | None = None,
    max_tokens: int | None = None,
    warmup: bool = False,
) -> CallResult[T]:
    """One feature call. `system` is the rendered prompt, `user` the facts or the user's text,
    `log_input` what is stored in `llm_calls`. `check` returns a rejection reason or None.
    `max_tokens` (default `LLM_MAX_TOKENS`) is always sent; an answer cut at the limit
    (finish_reason "length") is retried once, then the caller falls back.
    TASK-019 `warmup`: a background call that only loads the model: logged as
    `<feature>_warmup` (no user), it leaves the last-call status and the re-probe alone."""
    global _last_latency_ms, _last_call
    settings = get_settings()
    # The planner may use a bigger model and a longer timeout (TASK-011).
    model = (model or settings.LLM_MODEL).strip()
    timeout = timeout or settings.LLM_TIMEOUT_S
    max_tokens = max_tokens or settings.LLM_MAX_TOKENS
    truncated = False
    if not configured(settings):
        return CallResult(value=None, model=model, latency_ms=0, error="disabled")

    start = time.monotonic()
    errors: list[str] = []
    lost = False  # the server didn't answer in time or at all: re-probe the status
    raw: str | None = None
    value: T | None = None
    schema_ok = False
    try:
        async with asyncio.timeout(timeout), _semaphore():
            async with http_client(settings, timeout) as client:
                messages = [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ]
                # one retry: with the schema in the prompt after a rejected format or an
                # invalid answer; the same request again after a cut answer (TASK-012)
                attempts = [True, False]
                cut = 0
                while attempts:
                    structured = attempts[0]
                    msgs = messages
                    if not structured:
                        msgs = [
                            {"role": "system", "content": system + _schema_prompt(schema)},
                            messages[1],
                        ]
                    try:
                        raw = await _ask(client, settings, msgs, schema, structured, model,
                                         max_tokens)  # fmt: skip
                        _last_latency_ms = int((time.monotonic() - start) * 1000)
                        value = _parse(raw, schema)
                        schema_ok = True
                        break
                    except _Truncated:
                        truncated = True
                        cut += 1
                        errors.append(f"answer cut at max_tokens ({max_tokens})")
                        if cut >= 2:
                            break
                        attempts = [structured]  # retry once, same request
                    except _Rejected as exc:
                        errors.append(str(exc))
                        attempts = attempts[1:]
                    except (ValidationError, ValueError) as exc:
                        errors.append(f"invalid output: {_short(exc)}")
                        attempts = attempts[1:]
    except TimeoutError:
        errors.append(f"timeout after {timeout:g} s")
        lost = True
    except httpx.HTTPStatusError as exc:
        errors.append(f"server error {exc.response.status_code}{_server_message(exc.response)}")
        lost = exc.response.status_code >= 500
    except httpx.HTTPError as exc:
        errors.append(f"unreachable: {type(exc).__name__}")
        lost = True
    except (KeyError, IndexError, TypeError) as exc:
        errors.append(f"unexpected answer: {type(exc).__name__}")

    if value is not None and check is not None and (reason := check(value)):
        errors.append(f"rejected: {reason}")
        value = None
    latency = int((time.monotonic() - start) * 1000)
    error = "; ".join(errors) or None
    valid = value is not None
    logger.info(
        "LLM %s model=%s prompt=%s valid=%s latency=%dms%s",
        feature, model, prompt.version, valid, latency, f" error={error}" if error else "",
    )  # fmt: skip
    await _log(
        LlmCall(
            user_id=None if warmup else user_id,
            feature=f"{feature}_warmup" if warmup else feature,
            model=model,
            prompt_version=prompt.version,
            input=log_input,
            output=raw,
            valid=valid,
            fallback=not valid,
            latency_ms=latency,
            error=error if not valid or errors else None,
        )
    )
    if not schema_ok:
        value = None
    if warmup:
        return CallResult(
            value=value, model=model, latency_ms=latency, error=error, truncated=truncated
        )
    _last_call = LastCall(at=time.time(), feature=feature, ok=valid, latency_ms=latency)
    if lost:
        from app.llm_gateway import status  # here: status imports this module

        status.call_failed()
    return CallResult(
        value=value, model=model, latency_ms=latency, error=error, truncated=truncated
    )


def _server_message(resp: httpx.Response) -> str:
    """The message of an OpenAI-style error body (`{"error": {"message": ...}}`, Ollama and
    LM Studio) or of `{"error": "..."}`; empty when there is none."""
    try:
        err = resp.json().get("error")
    except (ValueError, AttributeError):
        return ""
    msg = err.get("message") if isinstance(err, dict) else err
    return f": {str(msg)[:160]}" if msg else ""


def _short(exc: Exception) -> str:
    text = str(exc).replace("\n", " ")
    return text[:200]


async def _log(row: LlmCall) -> None:
    try:
        async with get_async_sessionmaker()() as session:
            session.add(row)
            await session.commit()
    except Exception:  # logging must never break the feature
        logger.exception("Could not store the LLM call log")
