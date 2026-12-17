"""Login, logout, invite-only registration and password reset links. These routes are
public (no login needed).

There is no open sign-up: `/auth/register` needs a valid invite link (see `/admin/invites`).
TASK-023: invite and reset links carry a token whose SHA-256 alone is stored
(app/profiles/accounts.py); checking or using a wrong token counts like a failed sign-in for
the client IP, so tokens can't be guessed. Phase 2: with email on, "Forgot password?" mails a
reset link, and a changed password is confirmed by mail.
"""

import logging
import math
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response, status
from fastapi_users import InvalidPasswordException, exceptions
from fastapi_users.authentication.strategy.db import DatabaseStrategy
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.clock import user_timezone
from app.db import get_async_session, get_async_sessionmaker
from app.mail import notices, sender
from app.profiles.accounts import end_sessions, find_token, issue_reset, link, token_state
from app.profiles.schemas import (
    AuthOptions,
    ForgotBody,
    LoginBody,
    RegisterBody,
    ResetBody,
    TokenBody,
    TokenCheck,
)
from app.profiles.tables import AccountToken, Profile, User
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
from app.security.throttle import account_key, forgot_per_address, forgot_per_ip, ip_key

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
    await manager.user_db.update(user, {"last_login_at": datetime.now(UTC)})
    return await auth_backend.login(strategy, user)


_user_and_token = fastapi_users.authenticator.current_user_token(active=True)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    user_token: Annotated[tuple[User, str], Depends(_user_and_token)], strategy: Strategy
) -> Response:
    """Deletes the session and clears the cookie."""
    user, token = user_token
    return await auth_backend.logout(strategy, user, token)


async def _token(
    session: AsyncSession, request: Request, kind: str, token: str
) -> tuple[AccountToken | None, str]:
    """The link's row and its state. An unknown token counts as a failure for the client IP;
    429 while that IP has to wait."""
    ip = client_ip(request)
    if wait := login_throttle.wait(ip_key(ip)):
        raise too_many(wait)
    tok = await find_token(session, kind, token)  # type: ignore[arg-type]
    if tok is None:
        login_throttle.failure(ip_key(ip))
        logger.warning("Unknown %s link from %s", kind, ip)
        return None, "invalid"
    return tok, token_state(tok, datetime.now(UTC))


@router.post("/invite/check", response_model=TokenCheck)
async def check_invite(body: TokenBody, request: Request, session: Session) -> TokenCheck:
    """What the sign-up page shows for an invite link: the form (pending; with the invite's
    address, locked) or one sentence (used, expired, revoked, invalid)."""
    tok, state = await _token(session, request, "invite", body.token)
    if tok is None or state != "pending":
        return TokenCheck(state=state)  # type: ignore[arg-type]
    return TokenCheck(state="pending", email=tok.email, expires_at=tok.expires_at)


@router.post("/register", status_code=status.HTTP_201_CREATED, response_model=UserRead)
async def register(
    body: RegisterBody, request: Request, session: Session, manager: Manager
) -> User:
    """Create an account with an invite link (single use, 7 days). The new user is a normal
    user, never an admin."""
    now = datetime.now(UTC)
    email = str(body.email).lower()
    tok, state = await _token(session, request, "invite", body.token)
    if tok is None or state != "pending":
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail={"code": "INVITE_INVALID", "state": state},
        )
    if tok.email and tok.email.lower() != email:
        login_throttle.failure(ip_key(client_ip(request)))
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="INVITE_EMAIL_MISMATCH")

    # Claim the invite first, so two registrations can't use the same link.
    claimed = await session.execute(
        update(AccountToken)
        .where(AccountToken.id == tok.id, AccountToken.used_at.is_(None),
               AccountToken.revoked_at.is_(None))
        .values(used_at=now)
    )  # fmt: skip
    if claimed.rowcount != 1:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail={"code": "INVITE_INVALID", "state": "used"}
        )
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
    await session.execute(
        update(AccountToken).where(AccountToken.id == tok.id).values(used_by=user.id)
    )
    profile: Profile = default_profile(user)
    if body.name:
        profile.display_name = body.name.strip()[:80] or profile.display_name
    session.add(profile)
    await session.commit()
    logger.info("Account %s created with invite %s", user.id, tok.id)
    return user


@router.post("/reset/check", response_model=TokenCheck)
async def check_reset(body: TokenBody, request: Request, session: Session) -> TokenCheck:
    """What the reset page shows: the new-password form (pending) or one sentence."""
    tok, state = await _token(session, request, "reset", body.token)
    if tok is None or state != "pending":
        return TokenCheck(state=state)  # type: ignore[arg-type]
    return TokenCheck(state="pending", expires_at=tok.expires_at)


@router.post("/reset", status_code=status.HTTP_204_NO_CONTENT)
async def reset_password(
    body: ResetBody,
    request: Request,
    session: Session,
    manager: Manager,
    background: BackgroundTasks,
) -> None:
    """Set a new password with a reset link (single use, 1 hour). Every session of the user
    is logged out; the link can't be used again."""
    tok, state = await _token(session, request, "reset", body.token)
    user = await session.get(User, tok.user_id) if tok is not None and tok.user_id else None
    if tok is None or state != "pending" or user is None or user.deleted_at is not None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail={"code": "RESET_INVALID", "state": state if state != "pending" else "invalid"},
        )
    try:
        await manager.validate_password(body.password, user)
    except InvalidPasswordException as exc:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail={"code": "RESET_INVALID_PASSWORD", "reason": exc.reason},
        ) from None
    claimed = await session.execute(
        update(AccountToken)
        .where(AccountToken.id == tok.id, AccountToken.used_at.is_(None))
        .values(used_at=datetime.now(UTC), used_by=user.id)
    )
    if claimed.rowcount != 1:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail={"code": "RESET_INVALID", "state": "used"}
        )
    user.hashed_password = manager.password_helper.hash(body.password)
    await end_sessions(session, user.id)
    await session.commit()
    login_throttle.success(account_key(user.email))
    logger.info("Password of %s reset with a link", user.id)
    sender.queue(background, notices.password_changed(user.email))


@router.get("/options", response_model=AuthOptions)
async def auth_options() -> AuthOptions:
    """What the login page offers: "Forgot password?" only while email (with PUBLIC_URL) is on;
    otherwise it says to ask the admin."""
    return AuthOptions(password_reset_by_email=sender.links_enabled())


async def _mail_reset_link(email: str) -> None:
    """After the response: find the account and mail it a reset link. Done here, not in the
    request, so the answer takes the same time whether the address exists or not."""
    if not forgot_per_address.hit(account_key(email)):
        logger.warning("Password reset by email: limit reached for one address")
        return
    async with get_async_sessionmaker()() as session:
        user = await session.scalar(select(User).where(func.lower(User.email) == email))
        if user is None or not user.is_active or user.deleted_at is not None:
            logger.info("Password reset by email asked for an unknown or closed account")
            return
        token, tok = await issue_reset(session, user, None)
        tz = await user_timezone(session, user.id)
        await session.commit()
        url = link("reset", token)["url"]
        assert url is not None  # links_enabled() checked PUBLIC_URL
        logger.info("Password reset link for %s mailed on request", user.id)
        mail = notices.reset(user.email, url, tok.expires_at, tz)
    await run_in_threadpool(sender.send, mail)


@router.post("/forgot", status_code=status.HTTP_202_ACCEPTED)
async def forgot_password(
    body: ForgotBody, request: Request, background: BackgroundTasks
) -> dict[str, bool]:
    """ "Forgot password?": always the same answer (the page says "If an account exists for
    this address, we sent a link."), whether the address exists or not. 10 requests an hour
    per client IP (then 429), 3 mails an hour per address."""
    if not sender.links_enabled():
        raise HTTPException(status.HTTP_409_CONFLICT, detail="EMAIL_OFF")
    ip = client_ip(request)
    if not forgot_per_ip.hit(ip_key(ip)):
        logger.warning("Password reset by email refused for %s (too many requests)", ip)
        raise too_many(600)
    background.add_task(_mail_reset_link, str(body.email).strip().lower())
    return {"accepted": True}
