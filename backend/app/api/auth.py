"""Login, logout and invite-only registration. These routes are public (no login needed).

There is no open sign-up: `/auth/register` needs a valid invite code (see `/admin/invites`).
"""

import logging
import math
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi_users import InvalidPasswordException, exceptions
from fastapi_users.authentication.strategy.db import DatabaseStrategy
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_async_session
from app.profiles.schemas import LoginBody, RegisterBody
from app.profiles.tables import Invite, User
from app.profiles.users import (
    UserCreate,
    UserManager,
    UserRead,
    auth_backend,
    default_profile,
    fastapi_users,
    get_database_strategy,
    get_user_manager,
    login_throttle,
)
from app.security.throttle import account_key, ip_key

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])

Session = Annotated[AsyncSession, Depends(get_async_session)]
Manager = Annotated[UserManager, Depends(get_user_manager)]
Strategy = Annotated[DatabaseStrategy, Depends(get_database_strategy)]

BAD_CREDENTIALS = "LOGIN_BAD_CREDENTIALS"


def too_many(wait: float) -> HTTPException:
    return HTTPException(
        status.HTTP_429_TOO_MANY_REQUESTS,
        detail="LOGIN_TOO_MANY_ATTEMPTS",
        headers={"Retry-After": str(max(1, math.ceil(wait)))},
    )


def client_ip(request: Request) -> str:
    """The real client (TASK-020: ProxyMiddleware puts it into the scope)."""
    return request.client.host if request.client else "unknown"


@router.post("/login", status_code=status.HTTP_204_NO_CONTENT)
async def login(
    body: LoginBody, request: Request, manager: Manager, strategy: Strategy
) -> Response:
    """Sets the HTTP-only session cookie. TASK-020: one generic error for a wrong email or
    password; 429 while the client IP or the account has to wait (app/security/throttle.py)."""
    email = str(body.email).lower()
    ip = client_ip(request)
    keys = (ip_key(ip), account_key(email))
    if wait := login_throttle.wait(*keys):
        logger.warning("Sign-in refused for %s (waiting %.0f s)", ip, wait)
        raise too_many(wait)
    user = await manager.authenticate(SimpleNamespace(username=email, password=body.password))
    if user is None or not user.is_active:
        login_throttle.failure(*keys)
        logger.warning("Sign-in failed from %s", ip)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=BAD_CREDENTIALS)
    login_throttle.success(account_key(email))
    logger.info("Signed in from %s", ip)
    return await auth_backend.login(strategy, user)


_user_and_token = fastapi_users.authenticator.current_user_token(active=True)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    user_token: Annotated[tuple[User, str], Depends(_user_and_token)], strategy: Strategy
) -> Response:
    """Deletes the session and clears the cookie."""
    user, token = user_token
    return await auth_backend.logout(strategy, user, token)


@router.post("/register", status_code=status.HTTP_201_CREATED, response_model=UserRead)
async def register(
    body: RegisterBody, request: Request, session: Session, manager: Manager
) -> User:
    """Create an account with an invite code. The code is single use. TASK-020: a wrong code
    counts as a failed sign-in for the client IP (no guessing codes)."""
    now = datetime.now(UTC)
    email = str(body.email).lower()
    ip = client_ip(request)
    if wait := login_throttle.wait(ip_key(ip)):
        raise too_many(wait)
    invite = await session.scalar(select(Invite).where(Invite.code == body.code))
    if invite is None or invite.used_at is not None or invite.expires_at <= now:
        login_throttle.failure(ip_key(ip))
        logger.warning("Invalid invite code from %s", ip)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="INVITE_INVALID")
    if invite.email and invite.email.lower() != email:
        login_throttle.failure(ip_key(ip))
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="INVITE_EMAIL_MISMATCH")

    # Claim the invite first, so two registrations can't use the same code.
    claimed = await session.execute(
        update(Invite).where(Invite.id == invite.id, Invite.used_at.is_(None)).values(used_at=now)
    )
    if claimed.rowcount != 1:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="INVITE_INVALID")
    try:
        user = await manager.create(UserCreate(email=email, password=body.password), safe=True)
    except exceptions.UserAlreadyExists:
        await session.rollback()
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail="REGISTER_USER_ALREADY_EXISTS"
        ) from None
    except InvalidPasswordException as exc:
        await session.rollback()
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail={"code": "REGISTER_INVALID_PASSWORD", "reason": exc.reason},
        ) from None
    # manager.create committed the user together with the claim.
    await session.execute(update(Invite).where(Invite.id == invite.id).values(used_by=user.id))
    session.add(default_profile(user))
    await session.commit()
    return user
