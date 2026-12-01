"""Login, logout and invite-only registration. These routes are public (no login needed).

There is no open sign-up: `/auth/register` needs a valid invite code (see `/admin/invites`).
"""

import math
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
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

router = APIRouter(prefix="/auth", tags=["auth"])

Session = Annotated[AsyncSession, Depends(get_async_session)]
Manager = Annotated[UserManager, Depends(get_user_manager)]
Strategy = Annotated[DatabaseStrategy, Depends(get_database_strategy)]

BAD_CREDENTIALS = "LOGIN_BAD_CREDENTIALS"


@router.post("/login", status_code=status.HTTP_204_NO_CONTENT)
async def login(body: LoginBody, manager: Manager, strategy: Strategy) -> Response:
    """Sets the HTTP-only session cookie. 429 after 5 failed attempts for one email in 15 min."""
    email = str(body.email).lower()
    if wait := login_throttle.locked_for(email):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            detail="LOGIN_TOO_MANY_ATTEMPTS",
            headers={"Retry-After": str(math.ceil(wait))},
        )
    user = await manager.authenticate(SimpleNamespace(username=email, password=body.password))
    if user is None or not user.is_active:
        login_throttle.failure(email)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=BAD_CREDENTIALS)
    login_throttle.success(email)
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
async def register(body: RegisterBody, session: Session, manager: Manager) -> User:
    """Create an account with an invite code. The code is single use."""
    now = datetime.now(UTC)
    email = str(body.email).lower()
    invite = await session.scalar(select(Invite).where(Invite.code == body.code))
    if invite is None or invite.used_at is not None or invite.expires_at <= now:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="INVITE_INVALID")
    if invite.email and invite.email.lower() != email:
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
