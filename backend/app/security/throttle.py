"""TASK-020: sign-in protection (login, register with an invite, password checks).

Failures are counted per key – the client IP (`ip:<addr>`) and the account (`acct:<email>`) –
within a sliding window. After `free` failures each further attempt has to wait longer (1 s,
2 s, 4 s … up to `max_delay`); at `max_failures` the key is locked for `lockout` seconds.

Kept in memory: the backend runs one process (one uvicorn worker, see backend/Dockerfile), so
every attempt goes through the same counters, and a restart only gives an attacker the few
attempts a restart costs us. With more than one worker this would have to move to PostgreSQL.
"""

import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class Locked:
    key: str
    seconds: float
    failures: int


class Throttle:
    def __init__(
        self,
        max_failures: int = 10,
        window: float = 15 * 60,
        lockout: float = 15 * 60,
        free: int = 3,
        max_delay: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.max_failures = max_failures
        self.window = window
        self.lockout = lockout
        self.free = free
        self.max_delay = max_delay
        self.clock = clock
        self._failures: dict[str, deque[float]] = {}
        self._locked_until: dict[str, float] = {}

    def _recent(self, key: str, now: float) -> deque[float]:
        failures = self._failures.get(key)
        if failures is None:
            return deque()
        while failures and failures[0] <= now - self.window:
            failures.popleft()
        if not failures:
            del self._failures[key]
        return failures

    def wait(self, *keys: str) -> float:
        """Seconds until all `keys` may try again (0 = now)."""
        now = self.clock()
        longest = 0.0
        for key in keys:
            until = self._locked_until.get(key)
            if until is not None:
                if until > now:
                    longest = max(longest, until - now)
                    continue
                del self._locked_until[key]
                self._failures.pop(key, None)
            failures = self._recent(key, now)
            if len(failures) >= self.free:
                delay = min(self.max_delay, 2.0 ** (len(failures) - self.free))
                longest = max(longest, failures[-1] + delay - now)
        return max(longest, 0.0)

    def failure(self, *keys: str) -> None:
        now = self.clock()
        for key in keys:
            failures = self._recent(key, now)
            failures.append(now)
            self._failures[key] = failures
            if len(failures) >= self.max_failures:
                self._locked_until[key] = now + self.lockout
                failures.clear()
        if len(self._failures) > 10_000:  # keep memory bounded under a spray of keys
            for key in list(self._failures):
                self._recent(key, now)

    def success(self, *keys: str) -> None:
        for key in keys:
            self._failures.pop(key, None)
            self._locked_until.pop(key, None)

    def locked(self) -> list[Locked]:
        """Keys locked now or waiting a delay (the System page)."""
        now = self.clock()
        out = [
            Locked(k, round(until - now), self.max_failures)
            for k, until in self._locked_until.items()
            if until > now
        ]
        for key in list(self._failures):
            n = len(self._recent(key, now))
            if n >= self.free and key not in self._locked_until:
                out.append(Locked(key, round(self.wait(key)), n))
        return sorted(out, key=lambda x: -x.seconds)

    def reset(self) -> None:
        self._failures.clear()
        self._locked_until.clear()


def ip_key(ip: str) -> str:
    return f"ip:{ip}"


def account_key(email: str) -> str:
    return f"acct:{email.strip().lower()}"


signin = Throttle()


class RateLimit:
    """TASK-023 phase 2: at most `limit` events per key within `window` seconds (the
    "Forgot password?" form: per client IP and per address). In memory, like `Throttle`."""

    def __init__(
        self, limit: int, window: float, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self.limit = limit
        self.window = window
        self.clock = clock
        self._events: dict[str, deque[float]] = {}

    def hit(self, key: str) -> bool:
        """Count one event; False when the key is over its limit (the event isn't counted)."""
        now = self.clock()
        events = self._events.setdefault(key, deque())
        while events and events[0] <= now - self.window:
            events.popleft()
        if len(events) >= self.limit:
            return False
        events.append(now)
        if len(self._events) > 10_000:  # keep memory bounded
            for k in [k for k, v in self._events.items() if not v or v[-1] <= now - self.window]:
                del self._events[k]
        return True

    def reset(self) -> None:
        self._events.clear()


# "Forgot password?": 10 requests an hour per client IP (then 429), 3 mails an hour per address
# (further requests get the same answer but send nothing).
forgot_per_ip = RateLimit(10, 3600)
forgot_per_address = RateLimit(3, 3600)

# TASK-024: "Log out other devices": 10 an hour per account (then 429)
logout_others_limit = RateLimit(10, 3600)

# TASK-027, per admin and hour: backup downloads, and backups / restore checks started by hand
backup_download_limit = RateLimit(10, 3600)
backup_request_limit = RateLimit(20, 3600)
