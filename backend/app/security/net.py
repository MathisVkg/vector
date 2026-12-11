"""TASK-020: the real client behind proxies, allowed hosts and the Cloudflare Access check.

The request path in production: browser → (Cloudflare →) NPM on the LAN → Caddy (`web`) →
backend. Each proxy appends the address it received the request from to X-Forwarded-For, so the
chain is walked from the right, skipping trusted proxies (`TRUSTED_PROXIES`): the first address
that is not trusted is the hop that reached our proxies. `CF-Connecting-IP` is believed only when
that hop is a Cloudflare address (the request really came through Cloudflare); anyone else could
send the header. Headers from a peer that is not trusted are ignored entirely.
"""

import html
import ipaddress
import logging
import time
from collections.abc import Iterable
from contextvars import ContextVar
from dataclasses import dataclass
from functools import lru_cache

from starlette.types import ASGIApp, Receive, Scope, Send

from app.config import Settings, get_settings
from app.security import access

logger = logging.getLogger(__name__)
access_logger = logging.getLogger("vector.access")

Network = ipaddress.IPv4Network | ipaddress.IPv6Network
Address = ipaddress.IPv4Address | ipaddress.IPv6Address

# Cloudflare's published ranges (https://www.cloudflare.com/ips/, December 2026).
CLOUDFLARE_RANGES = (
    "173.245.48.0/20,103.21.244.0/22,103.22.200.0/22,103.31.4.0/22,141.101.64.0/18,"
    "108.162.192.0/18,190.93.240.0/20,188.114.96.0/20,197.234.240.0/22,198.41.128.0/17,"
    "162.158.0.0/15,104.16.0.0/13,104.24.0.0/14,172.64.0.0/13,131.0.72.0/22,"
    "2400:cb00::/32,2606:4700::/32,2803:f800::/32,2405:b500::/32,2405:8100::/32,"
    "2a06:98c0::/29,2c0f:f248::/32"
)


@lru_cache(maxsize=16)
def networks(spec: str) -> tuple[Network, ...]:
    """Comma-separated CIDRs (or single addresses) → networks; invalid entries are skipped."""
    out: list[Network] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            out.append(ipaddress.ip_network(part, strict=False))
        except ValueError:
            logger.warning("Ignoring invalid network %r", part)
    return tuple(out)


def parse_ip(value: str | None) -> Address | None:
    if not value:
        return None
    value = value.strip().strip('"')
    if value.startswith("[") and "]" in value:  # [v6]:port
        value = value[1 : value.index("]")]
    elif value.count(":") == 1:  # v4:port
        value = value.split(":")[0]
    try:
        addr = ipaddress.ip_address(value)
    except ValueError:
        return None
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        return addr.ipv4_mapped
    return addr


def within(addr: Address | None, nets: Iterable[Network]) -> bool:
    return addr is not None and any(addr.version == n.version and addr in n for n in nets)


@dataclass(frozen=True)
class ClientInfo:
    ip: str  # the real client address ("unknown" when there is none, e.g. a test client)
    scheme: str  # http / https as the browser used it
    lan: bool  # inside LAN_RANGES (no Access check)
    trusted_peer: bool  # the direct peer is a trusted proxy
    # the hop that reached our proxies (or the direct peer) is a Cloudflare address
    via_cloudflare: bool = False


def _headers(scope: Scope) -> dict[str, str]:
    out: dict[str, str] = {}
    for key, value in scope.get("headers") or ():
        name = key.decode("latin-1").lower()
        text = value.decode("latin-1")
        out[name] = f"{out[name]},{text}" if name in out else text
    return out


def resolve(scope: Scope, settings: Settings | None = None) -> ClientInfo:
    """The real client IP and scheme of a request (see the module docstring)."""
    settings = settings or get_settings()
    trusted = networks(settings.TRUSTED_PROXIES)
    headers = _headers(scope)
    peer_host = (scope.get("client") or (None, None))[0]
    peer = parse_ip(peer_host)
    scheme = scope.get("scheme", "http")
    if scheme == "ws":
        scheme = "http"
    elif scheme == "wss":
        scheme = "https"
    cloudflare = networks(CLOUDFLARE_RANGES)
    if not within(peer, trusted):
        ip = str(peer) if peer else (peer_host or "unknown")
        lan = within(peer, networks(settings.LAN_RANGES))
        return ClientInfo(ip, scheme, lan, False, within(peer, cloudflare))

    proto = headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    if proto in ("http", "https"):
        scheme = proto

    # the hop that reached our proxies: X-Forwarded-For walked from the right past trusted
    # proxies, else X-Real-IP
    chain = [parse_ip(x) for x in headers.get("x-forwarded-for", "").split(",") if x.strip()]
    xff: Address | None = None
    for addr in reversed(chain):
        if addr is None:
            break  # garbage: stop believing the rest of the chain
        xff = addr
        if not within(addr, trusted):
            break
    hop = xff or parse_ip(headers.get("x-real-ip"))
    via_cloudflare = within(hop, cloudflare)

    mode = settings.REAL_IP_HEADER.strip().lower() or "auto"
    real: Address | None
    if mode == "auto":
        cf = parse_ip(headers.get("cf-connecting-ip"))
        real = cf if cf is not None and via_cloudflare else hop
    elif mode == "x-forwarded-for":
        real = xff
    else:
        real = parse_ip(headers.get(mode))
    if real is None:
        real = peer
    ip = str(real) if real else "unknown"
    lan = within(real, networks(settings.LAN_RANGES))
    return ClientInfo(ip, scheme, lan, True, via_cloudflare)


def host_allowed(host_header: str | None, settings: Settings | None = None) -> bool:
    settings = settings or get_settings()
    allowed = {h.strip().lower() for h in settings.ALLOWED_HOSTS.split(",") if h.strip()}
    if "*" in allowed:
        return True
    if not host_header:
        return False
    host = host_header.strip().lower()
    if host.startswith("["):
        host = host[: host.index("]") + 1] if "]" in host else host
    elif host.count(":") == 1:
        host = host.split(":")[0]
    return host.rstrip(".") in allowed


# The scheme of the request being handled (the session cookie's `Secure` flag, TASK-020).
current_client: ContextVar[ClientInfo | None] = ContextVar("current_client", default=None)


def cookie_secure() -> bool:
    mode = get_settings().COOKIE_SECURE
    if mode in ("true", "false"):
        return mode == "true"
    client = current_client.get()
    return client is not None and client.scheme == "https"


FORBIDDEN_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>vector</title></head>
<body style="font-family:system-ui,sans-serif;background:#101317;color:#e8eaed;padding:2rem">
<h1 style="font-size:1.25rem">Open vector through {host}</h1>
<p>This address can't be used from outside the home network.</p>
</body></html>
"""


async def _respond(send: Send, status: int, body: bytes, content_type: str) -> None:
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", content_type.encode()),
                (b"content-length", str(len(body)).encode()),
                (b"cache-control", b"no-store"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


async def _forbidden(scope: Scope, send: Send, settings: Settings) -> None:
    if scope["type"] == "http":
        page = FORBIDDEN_PAGE.format(host=html.escape(access.public_host(settings)))
        await _respond(send, 403, page.encode(), "text/html; charset=utf-8")
    else:
        await send({"type": "websocket.close", "code": 1008})


class ProxyMiddleware:
    """Real client IP and scheme (put into the ASGI scope, so `request.client.host` is the real
    client everywhere), the Host check (400), the Cloudflare-only check (`REQUIRE_CLOUDFLARE`,
    403) and the Cloudflare Access check (403)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        settings = get_settings()
        info = resolve(scope, settings)
        headers = _headers(scope)
        if not host_allowed(headers.get("host"), settings):
            if scope["type"] == "http":
                await _respond(send, 400, b"Bad Request: unknown host\n", "text/plain")
            else:
                await send({"type": "websocket.close", "code": 1008})
            return
        if settings.REQUIRE_CLOUDFLARE and not info.lan and not info.via_cloudflare:
            # TASK-020: only Cloudflare may bring outside traffic (no bypass via the public IP)
            logger.warning("Not through Cloudflare: %s (%s) refused", info.ip, scope["path"])
            await _forbidden(scope, send, settings)
            return
        if access.enabled(settings) and not info.lan:
            token = headers.get("cf-access-jwt-assertion") or _cookie(headers, "CF_Authorization")
            reason = await access.verify(token, settings)
            if reason is not None:
                logger.warning(
                    "Access check failed for %s (%s): %s", info.ip, scope["path"], reason
                )
                await _forbidden(scope, send, settings)
                return
        port = (scope.get("client") or (None, 0))[1] or 0
        scope = {
            **scope,
            "client": (info.ip, port),
            "scheme": info.scheme if scope["type"] == "http" else scope["scheme"],
        }
        token = current_client.set(info)
        start = time.monotonic()
        status_holder: list[int] = []

        async def _send(message: dict) -> None:  # type: ignore[type-arg]
            if message["type"] == "http.response.start":
                status_holder.append(message["status"])
            await send(message)

        try:
            await self.app(scope, receive, _send)
        finally:
            current_client.reset(token)
            if scope["type"] == "http" and scope["path"] != "/gate":
                access_logger.info(
                    "%s %s %s %s %.0f ms",
                    info.ip,
                    scope["method"],
                    scope["path"],
                    status_holder[0] if status_holder else "-",
                    (time.monotonic() - start) * 1000,
                )


def _cookie(headers: dict[str, str], name: str) -> str | None:
    for part in headers.get("cookie", "").split(";"):
        key, _, value = part.strip().partition("=")
        if key == name:
            return value
    return None
