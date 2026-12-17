"""TASK-023: single-use account links (invites, password resets), sessions, closing an account.

A token is 32 random bytes (URL-safe). Only its SHA-256 is stored: the token is high-entropy
and random, so a fast hash can't be brute-forced like a password, and the hash can be looked
up directly. The token itself appears once, in the link the admin copies.

Links go in the URL fragment (`/register#invite=…`, `/reset#token=…`): a fragment never reaches
a server, so the token isn't written to the proxies' access logs or sent as a Referer.
"""

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.profiles.tables import AccessToken, AccountToken, User

INVITE_LIFETIME = timedelta(days=7)
RESET_LIFETIME = timedelta(hours=1)
DELETION_GRACE = timedelta(days=7)

TokenKind = Literal["invite", "reset"]
TokenState = Literal["pending", "used", "expired", "revoked"]


def hash_token(token: str) -> str:
    return hashlib.sha256(token.strip().encode()).hexdigest()


def new_token() -> tuple[str, str]:
    """(token for the link, hash to store)."""
    token = secrets.token_urlsafe(32)
    return token, hash_token(token)


def token_state(tok: AccountToken, now: datetime) -> TokenState:
    if tok.revoked_at is not None:
        return "revoked"
    if tok.used_at is not None:
        return "used"
    return "expired" if tok.expires_at <= now else "pending"


async def find_token(session: AsyncSession, kind: TokenKind, token: str) -> AccountToken | None:
    if not token or len(token) > 200:
        return None
    return await session.scalar(
        select(AccountToken).where(
            AccountToken.kind == kind, AccountToken.token_hash == hash_token(token)
        )
    )


def link_path(kind: TokenKind, token: str) -> str:
    return f"/register#invite={token}" if kind == "invite" else f"/reset#token={token}"


def link(kind: TokenKind, token: str) -> dict[str, str | None]:
    """`url` from PUBLIC_URL (None when it's empty: the browser adds its own origin to `path`).
    Never built from the request's Host header."""
    path = link_path(kind, token)
    base = get_settings().PUBLIC_URL.strip().rstrip("/")
    return {"url": f"{base}{path}" if base else None, "path": path}


async def end_sessions(session: AsyncSession, user_id: uuid.UUID, keep: str | None = None) -> int:
    """Log the user out everywhere (all their session rows), except the session `keep`."""
    stmt = delete(AccessToken).where(AccessToken.user_id == user_id)
    if keep is not None:
        stmt = stmt.where(AccessToken.token != keep)
    result = await session.execute(stmt)
    return result.rowcount or 0


async def active_admins(session: AsyncSession) -> int:
    """Admins who can sign in (closed accounts not counted)."""
    return (
        await session.scalar(
            select(func.count())
            .select_from(User)
            .where(User.is_superuser, User.is_active, User.deleted_at.is_(None))
        )
        or 0
    )


async def issue_reset(
    session: AsyncSession, user: User, created_by: uuid.UUID | None
) -> tuple[str, AccountToken]:
    """A new reset link for `user` (single use, 1 hour); it revokes their older unused ones.
    `created_by` = the admin, or None when the user asked by email. Not committed."""
    now = datetime.now(UTC)
    await session.execute(
        update(AccountToken)
        .where(AccountToken.kind == "reset", AccountToken.user_id == user.id,
               AccountToken.used_at.is_(None), AccountToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )  # fmt: skip
    token, digest = new_token()
    tok = AccountToken(kind="reset", token_hash=digest, user_id=user.id, created_by=created_by,
                       created_at=now, expires_at=now + RESET_LIFETIME)  # fmt: skip
    session.add(tok)
    return token, tok
