"""TASK-020: Cloudflare Access JWT check (`Cf-Access-Jwt-Assertion`).

With `CF_ACCESS_TEAM_DOMAIN` and `CF_ACCESS_AUD` set, a request from outside the LAN must carry
a token signed by the team's keys (`https://<team>.cloudflareaccess.com/cdn-cgi/access/certs`),
for this application (`aud`), from this team (`iss`) and not expired. This stops someone who
knows the home IP from reaching NPM with `Host: vector.nebulab.fyi` and skipping Access.

The keys are fetched once and cached for an hour; a token with an unknown key id refetches them
(at most once a minute, so bad tokens can't make us hammer Cloudflare). A failed fetch keeps the
old keys; with none, every outside request is refused (fail closed).
"""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

import httpx2 as httpx
import jwt

from app.config import Settings, get_settings

logger = logging.getLogger(__name__)

KEYS_TTL_S = 3600.0
REFETCH_MIN_S = 60.0
LEEWAY_S = 30  # clock skew between Cloudflare and the NAS


def enabled(settings: Settings | None = None) -> bool:
    settings = settings or get_settings()
    return bool(settings.CF_ACCESS_TEAM_DOMAIN.strip() and settings.CF_ACCESS_AUD.strip())


def team_url(settings: Settings) -> str:
    """`https://<team>.cloudflareaccess.com` (the token's issuer)."""
    team = settings.CF_ACCESS_TEAM_DOMAIN.strip().lower()
    team = team.removeprefix("https://").removeprefix("http://").rstrip("/")
    if "." not in team:
        team = f"{team}.cloudflareaccess.com"
    return f"https://{team}"


def public_host(settings: Settings) -> str:
    """The name shown on the 403 page: the first allowed host that looks like a domain."""
    for host in settings.ALLOWED_HOSTS.split(","):
        host = host.strip()
        if "." in host and not host.replace(".", "").isdigit() and host != "*":
            return host
    return "the vector address"


Fetcher = Callable[[str], Awaitable[dict[str, Any]]]


async def _http_fetch(url: str) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        return resp.json()


class KeyCache:
    def __init__(self, fetch: Fetcher = _http_fetch, clock: Callable[[], float] = time.monotonic):
        self.fetch = fetch
        self.clock = clock
        self.keys: dict[str, Any] = {}
        self.fetched_at = -1e18
        self.url = ""
        self.fetches = 0
        self._lock = asyncio.Lock()

    def reset(self) -> None:
        self.keys = {}
        self.fetched_at = -1e18
        self.url = ""
        self.fetches = 0

    async def _refresh(self, url: str) -> None:
        async with self._lock:
            now = self.clock()
            if url == self.url and now - self.fetched_at < REFETCH_MIN_S:
                return  # someone else just did it
            try:
                self.fetches += 1
                data = await self.fetch(url)
                keys = {}
                for jwk in data.get("keys", []):
                    if jwk.get("kid"):
                        keys[jwk["kid"]] = jwt.PyJWK.from_dict(jwk).key
                if keys:
                    self.keys, self.url = keys, url
                else:
                    logger.warning("Cloudflare Access: no keys at %s", url)
            except Exception as exc:  # network, JSON, key format
                logger.warning("Cloudflare Access: fetching keys from %s failed: %s", url, exc)
            finally:
                self.fetched_at = now

    async def get(self, url: str, kid: str) -> Any | None:
        now = self.clock()
        stale = url != self.url or now - self.fetched_at >= KEYS_TTL_S
        if stale or (kid not in self.keys and now - self.fetched_at >= REFETCH_MIN_S):
            await self._refresh(url)
        return self.keys.get(kid) if url == self.url else None


keys = KeyCache()


async def verify(token: str | None, settings: Settings | None = None) -> str | None:
    """None when the token is valid, else a short reason (logged, never shown)."""
    settings = settings or get_settings()
    if not token:
        return "missing token"
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError:
        return "malformed token"
    kid = header.get("kid")
    if not kid or header.get("alg") != "RS256":
        return "unexpected token header"
    issuer = team_url(settings)
    key = await keys.get(f"{issuer}/cdn-cgi/access/certs", kid)
    if key is None:
        return "unknown signing key"
    try:
        jwt.decode(
            token,
            key,
            algorithms=["RS256"],
            audience=settings.CF_ACCESS_AUD.strip(),
            issuer=issuer,
            leeway=LEEWAY_S,
            options={"require": ["exp", "iss", "aud"]},
        )
    except jwt.ExpiredSignatureError:
        return "expired"
    except jwt.InvalidAudienceError:
        return "wrong audience"
    except jwt.InvalidIssuerError:
        return "wrong issuer"
    except jwt.PyJWTError as exc:
        return f"invalid token ({type(exc).__name__})"
    return None


def describe() -> dict[str, Any]:
    """For the System page: on / off and the team (never the audience tag)."""
    settings = get_settings()
    return {"enabled": enabled(settings), "team": team_url(settings) if enabled(settings) else None}
