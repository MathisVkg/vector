"""Authentication with FastAPI-Users: database strategy + HTTP-only cookie.

- Passwords: Argon2 (FastAPI-Users default `PasswordHelper` via pwdlib).
- Sessions: rows in `access_tokens`, valid for 30 days since the last use (sliding). The cookie
  is re-sent with every authenticated response so its expiry slides too.
- Roles: `is_superuser` = admin.
- Login throttling: in memory, per email (see `LoginThrottle`).
"""

import logging
import secrets
import time
import uuid
from collections import deque
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import Depends, Request, Response
from fastapi_users import BaseUserManager, FastAPIUsers, InvalidPasswordException, UUIDIDMixin
from fastapi_users import schemas as fu_schemas
from fastapi_users.authentication import AuthenticationBackend, CookieTransport
from fastapi_users.authentication.strategy.db import DatabaseStrategy
from fastapi_users_db_sqlalchemy import SQLAlchemyUserDatabase
from fastapi_users_db_sqlalchemy.access_token import SQLAlchemyAccessTokenDatabase
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_async_session, get_async_sessionmaker
from app.profiles.tables import AccessToken, Profile, User

logger = logging.getLogger(__name__)

COOKIE_NAME = "vector_session"
SESSION_LIFETIME = timedelta(days=30)
# Slide the stored session at most this often (one UPDATE per hour per session, not per request).
SESSION_REFRESH_AFTER = timedelta(hours=1)
MIN_PASSWORD_LENGTH = 10


class UserRead(fu_schemas.BaseUser[uuid.UUID]):
    pass


class UserCreate(fu_schemas.BaseUserCreate):
    pass


class UserUpdate(fu_schemas.BaseUserUpdate):
    pass


class UserManager(UUIDIDMixin, BaseUserManager[User, uuid.UUID]):
    # Required by FastAPI-Users for the reset / verify routers, which are not mounted.
    reset_password_token_secret = secrets.token_urlsafe(32)
    verification_token_secret = secrets.token_urlsafe(32)

    async def validate_password(self, password: str, user: object) -> None:
        if len(password) < MIN_PASSWORD_LENGTH:
            raise InvalidPasswordException(
                reason=f"Password must be at least {MIN_PASSWORD_LENGTH} characters"
            )
        name = (getattr(user, "email", "") or "").split("@")[0].lower()
        if len(name) >= 4 and name in password.lower():
            raise InvalidPasswordException(reason="Password must not contain the email name")


async def get_user_db(
    session: Annotated[AsyncSession, Depends(get_async_session)],
) -> AsyncIterator[SQLAlchemyUserDatabase]:
    yield SQLAlchemyUserDatabase(session, User)


async def get_user_manager(
    user_db: Annotated[SQLAlchemyUserDatabase, Depends(get_user_db)],
) -> AsyncIterator[UserManager]:
    yield UserManager(user_db)


async def get_access_token_db(
    session: Annotated[AsyncSession, Depends(get_async_session)],
) -> AsyncIterator[SQLAlchemyAccessTokenDatabase]:
    yield SQLAlchemyAccessTokenDatabase(session, AccessToken)


class SlidingDatabaseStrategy(DatabaseStrategy):
    """Database strategy whose 30-day lifetime counts from the last use, not from login."""

    async def read_token(self, token, user_manager):  # type: ignore[no-untyped-def]
        user = await super().read_token(token, user_manager)
        if user is not None and token is not None:
            access_token = await self.database.get_by_token(token)
            now = datetime.now(UTC)
            if access_token is not None and access_token.created_at < now - SESSION_REFRESH_AFTER:
                await self.database.update(access_token, {"created_at": now})
        return user


def get_database_strategy(
    access_token_db: Annotated[SQLAlchemyAccessTokenDatabase, Depends(get_access_token_db)],
) -> DatabaseStrategy:
    return SlidingDatabaseStrategy(
        access_token_db, lifetime_seconds=int(SESSION_LIFETIME.total_seconds())
    )


class _CookieTransport(CookieTransport):
    """Reads `COOKIE_SECURE` when the cookie is set, so tests and settings changes apply."""

    def _set_login_cookie(self, response: Response, token: str) -> Response:
        self.cookie_secure = get_settings().COOKIE_SECURE
        return super()._set_login_cookie(response, token)


transport = _CookieTransport(
    cookie_name=COOKIE_NAME,
    cookie_max_age=int(SESSION_LIFETIME.total_seconds()),
    cookie_httponly=True,
    cookie_samesite="lax",
)
auth_backend = AuthenticationBackend(
    name="cookie", transport=transport, get_strategy=get_database_strategy
)
fastapi_users = FastAPIUsers[User, uuid.UUID](get_user_manager, [auth_backend])

_active_user = fastapi_users.current_user(active=True)
_active_admin = fastapi_users.current_user(active=True, superuser=True)


def _slide_cookie(request: Request, response: Response) -> None:
    token = request.cookies.get(COOKIE_NAME)
    if token:
        transport._set_login_cookie(response, token)


async def current_user(
    request: Request, response: Response, user: Annotated[User, Depends(_active_user)]
) -> User:
    """Logged-in, active user (401 otherwise). Also renews the cookie's 30 days."""
    _slide_cookie(request, response)
    return user


async def current_admin(
    request: Request, response: Response, user: Annotated[User, Depends(_active_admin)]
) -> User:
    """Logged-in admin (401 without login, 403 for a normal user)."""
    _slide_cookie(request, response)
    return user


CurrentUser = Annotated[User, Depends(current_user)]
CurrentAdmin = Annotated[User, Depends(current_admin)]


# --- login throttling ---------------------------------------------------------------------


class LoginThrottle:
    """After `max_failures` failed logins for one email within `window` seconds, refuse further
    attempts for `lockout` seconds. In memory: per backend process, reset on restart."""

    def __init__(
        self,
        max_failures: int = 5,
        window: float = 15 * 60,
        lockout: float = 15 * 60,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.max_failures = max_failures
        self.window = window
        self.lockout = lockout
        self.clock = clock
        self._failures: dict[str, deque[float]] = {}
        self._locked_until: dict[str, float] = {}

    def locked_for(self, email: str) -> float:
        """Seconds until `email` may try again (0 = not locked)."""
        key = email.lower()
        until = self._locked_until.get(key, 0.0)
        left = until - self.clock()
        if left <= 0 and key in self._locked_until:
            del self._locked_until[key]
            self._failures.pop(key, None)
        return max(left, 0.0)

    def failure(self, email: str) -> None:
        key = email.lower()
        now = self.clock()
        failures = self._failures.setdefault(key, deque())
        failures.append(now)
        while failures and failures[0] <= now - self.window:
            failures.popleft()
        if len(failures) >= self.max_failures:
            self._locked_until[key] = now + self.lockout
            failures.clear()

    def success(self, email: str) -> None:
        key = email.lower()
        self._failures.pop(key, None)
        self._locked_until.pop(key, None)

    def reset(self) -> None:
        self._failures.clear()
        self._locked_until.clear()


login_throttle = LoginThrottle()


# --- profile defaults and bootstrap admin ---------------------------------------------------


def default_profile(user: User) -> Profile:
    """Profile with the TASK-006 defaults, kept inside the loaded rules' input ranges."""
    from app.rules import get_rules

    inputs = get_rules().rule_set.inputs
    return Profile(
        user_id=user.id,
        display_name=user.email.split("@")[0][:80],
        goal_mode="general_fitness",
        goal_id=get_rules().goals.default_goal,
        level="beginner",
        sessions_per_week=min(max(3, inputs.sessions_per_week.min), inputs.sessions_per_week.max),
        max_session_min=min(max(60, inputs.max_session_min.min), inputs.max_session_min.max),
        finisher="auto",
        units="metric",
        locale="en",
    )


async def bootstrap_admin() -> None:
    """Create the first admin from BOOTSTRAP_ADMIN_* when the user table is empty."""
    settings = get_settings()
    email = settings.BOOTSTRAP_ADMIN_EMAIL.strip()
    password = settings.BOOTSTRAP_ADMIN_PASSWORD.get_secret_value()
    if not (email and password):
        return
    async with get_async_sessionmaker()() as session:
        if await session.scalar(select(func.count()).select_from(User)):
            logger.warning(
                "BOOTSTRAP_ADMIN_PASSWORD is still set but users exist: remove it from the "
                "environment."
            )
            return
        manager = UserManager(SQLAlchemyUserDatabase(session, User))
        user = await manager.create(
            UserCreate(email=email, password=password, is_superuser=True, is_verified=True),
            safe=False,
        )
        session.add(default_profile(user))
        await session.commit()
    logger.warning(
        "Bootstrap admin %s created. Remove BOOTSTRAP_ADMIN_PASSWORD from the environment now.",
        email,
    )
