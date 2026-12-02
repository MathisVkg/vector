"""Admin routes: invites, the user list and the LLM call log.

All require an admin (`is_superuser`).
"""

import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.db import get_async_session
from app.llm_gateway.tables import LlmCall
from app.profiles.schemas import InviteCreate, InviteRead, InviteStatus, UserListItem
from app.profiles.tables import Invite, Profile, User
from app.profiles.users import CurrentAdmin, current_admin

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(current_admin)])

Session = Annotated[AsyncSession, Depends(get_async_session)]
INVITE_LIFETIME = timedelta(days=14)


def invite_status(invite: Invite, now: datetime) -> InviteStatus:
    if invite.used_at is not None:
        return "used"
    return "expired" if invite.expires_at <= now else "open"


def _read(invite: Invite, used_by_email: str | None, now: datetime) -> InviteRead:
    return InviteRead(
        id=invite.id,
        code=invite.code,
        email=invite.email,
        created_at=invite.created_at,
        expires_at=invite.expires_at,
        used_at=invite.used_at,
        used_by_email=used_by_email,
        status=invite_status(invite, now),
    )


@router.post("/invites", status_code=status.HTTP_201_CREATED, response_model=InviteRead)
async def create_invite(body: InviteCreate, admin: CurrentAdmin, session: Session) -> InviteRead:
    """A random single-use code, valid for 14 days, optionally only for one email address."""
    now = datetime.now(UTC)
    invite = Invite(
        code=secrets.token_urlsafe(12),
        email=str(body.email).lower() if body.email else None,
        created_by=admin.id,
        created_at=now,
        expires_at=now + INVITE_LIFETIME,
    )
    session.add(invite)
    await session.commit()
    return _read(invite, None, now)


@router.get("/invites", response_model=list[InviteRead])
async def list_invites(session: Session) -> list[InviteRead]:
    now = datetime.now(UTC)
    used_by = aliased(User)
    rows = await session.execute(
        select(Invite, used_by.email)
        .outerjoin(used_by, used_by.id == Invite.used_by)
        .order_by(Invite.created_at.desc())
    )
    return [_read(invite, email, now) for invite, email in rows.all()]


@router.delete("/invites/{invite_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_invite(invite_id: int, session: Session) -> None:
    """Delete an unused invite (used ones are kept as history)."""
    invite = await session.get(Invite, invite_id)
    if invite is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="invite not found")
    if invite.used_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="invite already used")
    await session.execute(delete(Invite).where(Invite.id == invite_id))
    await session.commit()


@router.get("/users", response_model=list[UserListItem])
async def list_users(session: Session) -> list[UserListItem]:
    rows = await session.execute(
        select(User, Profile.display_name)
        .outerjoin(Profile, Profile.user_id == User.id)
        .order_by(User.created_at)
    )
    return [
        UserListItem(
            id=u.id,
            email=u.email,
            display_name=name,
            is_superuser=u.is_superuser,
            is_active=u.is_active,
            created_at=u.created_at,
        )
        for u, name in rows.all()
    ]


class LlmCallRead(BaseModel):
    id: int
    feature: str
    model: str
    prompt_version: str
    valid: bool
    fallback: bool
    latency_ms: int
    error: str | None
    created_at: datetime
    input: dict[str, Any]
    output: str | None


@router.get("/llm-calls", response_model=list[LlmCallRead])
async def list_llm_calls(
    session: Session, limit: Annotated[int, Query(ge=1, le=500)] = 50
) -> list[LlmCallRead]:
    """The newest LLM calls first (debugging; the log keeps 30 days / 2,000 rows)."""
    rows = await session.scalars(select(LlmCall).order_by(LlmCall.id.desc()).limit(limit))
    return [LlmCallRead.model_validate(r, from_attributes=True) for r in rows]
