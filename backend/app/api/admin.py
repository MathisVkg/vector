"""Admin routes: invites, the user list (reset links, restoring closed accounts), the LLM call
log and the running app (TASK-020, TASK-023).

All require an admin (`is_superuser`).
"""

import logging
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.clock import user_timezone
from app.config import get_settings
from app.db import get_async_session
from app.llm_gateway.tables import LlmCall
from app.mail import notices, sender
from app.profiles.accounts import INVITE_LIFETIME, issue_reset, link, new_token, token_state
from app.profiles.schemas import (
    InviteCreate,
    InviteCreated,
    InviteRead,
    LinkRead,
    UserListItem,
)
from app.profiles.tables import AccountToken, Profile, User
from app.profiles.users import CurrentAdmin, current_admin
from app.security import access
from app.security.net import current_client
from app.security.throttle import signin
from app.system import STARTED_AT, app_version, backup_status, errors

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(current_admin)])

Session = Annotated[AsyncSession, Depends(get_async_session)]


def _read(invite: AccountToken, used_by_email: str | None, now: datetime) -> InviteRead:
    return InviteRead(
        id=invite.id,
        email=invite.email,
        note=invite.note,
        created_at=invite.created_at,
        expires_at=invite.expires_at,
        used_at=invite.used_at,
        used_by_email=used_by_email,
        revoked_at=invite.revoked_at,
        status=token_state(invite, now),
    )


@router.post("/invites", status_code=status.HTTP_201_CREATED, response_model=InviteCreated)
async def create_invite(
    body: InviteCreate, admin: CurrentAdmin, session: Session, background: BackgroundTasks
) -> InviteCreated:
    """A single-use invite link, valid 7 days, optionally only for one address and with a
    note. The link is returned once: only the token's hash is stored. Phase 2: with an address
    and email on, the link is also mailed (in the background); the admin still sees it."""
    now = datetime.now(UTC)
    token, digest = new_token()
    invite = AccountToken(
        kind="invite",
        token_hash=digest,
        email=str(body.email).lower() if body.email else None,
        note=body.note.strip() or None if body.note else None,
        created_by=admin.id,
        created_at=now,
        expires_at=now + INVITE_LIFETIME,
    )
    session.add(invite)
    await session.commit()
    invite_link = link("invite", token)
    emailed = False
    if invite.email and invite_link["url"] and sender.links_enabled():
        tz = await user_timezone(session, admin.id)
        mail = notices.invite(invite.email, invite_link["url"], invite.expires_at, tz)
        emailed = sender.queue(background, mail)
    return InviteCreated(
        **_read(invite, None, now).model_dump(),
        link=LinkRead(**invite_link, expires_at=invite.expires_at),
        emailed=emailed,
    )


@router.get("/invites", response_model=list[InviteRead])
async def list_invites(session: Session) -> list[InviteRead]:
    now = datetime.now(UTC)
    used_by = aliased(User)
    rows = await session.execute(
        select(AccountToken, used_by.email)
        .outerjoin(used_by, used_by.id == AccountToken.used_by)
        .where(AccountToken.kind == "invite")
        .order_by(AccountToken.created_at.desc(), AccountToken.id.desc())
    )
    return [_read(invite, email, now) for invite, email in rows.all()]


@router.delete("/invites/{invite_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_invite(invite_id: int, session: Session) -> None:
    """Revoke an unused invite: its link stops working; it stays in the list as revoked."""
    invite = await session.get(AccountToken, invite_id)
    if invite is None or invite.kind != "invite":
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="invite not found")
    if invite.used_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="invite already used")
    if invite.revoked_at is None:
        invite.revoked_at = datetime.now(UTC)
        await session.commit()


def _state(u: User) -> str:
    if u.deleted_at is not None:
        return "deletion_pending"
    return "active" if u.is_active else "inactive"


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
            last_login_at=u.last_login_at,
            deleted_at=u.deleted_at,
            purge_after=u.purge_after,
            state=_state(u),  # type: ignore[arg-type]
        )
        for u, name in rows.all()
    ]


async def _user(session: AsyncSession, user_id: uuid.UUID) -> User:
    user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="user not found")
    return user


@router.post("/users/{user_id}/reset-link", status_code=status.HTTP_201_CREATED,
             response_model=LinkRead)  # fmt: skip
async def create_reset_link(user_id: uuid.UUID, admin: CurrentAdmin, session: Session) -> LinkRead:
    """TASK-023 (no email yet): a password-reset link for the admin to pass on. Single use,
    1 hour; a newer link revokes the user's older unused ones."""
    user = await _user(session, user_id)
    if user.deleted_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="ACCOUNT_DELETION_PENDING")
    token, tok = await issue_reset(session, user, admin.id)
    await session.commit()
    logger.info("Reset link for %s created by %s", user.id, admin.id)
    return LinkRead(**link("reset", token), expires_at=tok.expires_at)


@router.post("/users/{user_id}/restore", response_model=UserListItem)
async def restore_user(user_id: uuid.UUID, session: Session) -> UserListItem:
    """Undo a closed account before its purge: it can sign in again with its old password."""
    user = await _user(session, user_id)
    if user.deleted_at is None:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="ACCOUNT_NOT_DELETED")
    user.deleted_at = None
    user.purge_after = None
    user.is_active = True
    await session.commit()
    logger.info("Closed account %s restored", user.id)
    name = await session.scalar(select(Profile.display_name).where(Profile.user_id == user.id))
    return UserListItem(
        id=user.id, email=user.email, display_name=name, is_superuser=user.is_superuser,
        is_active=user.is_active, created_at=user.created_at, last_login_at=user.last_login_at,
        state="active",
    )  # fmt: skip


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


# --- TASK-020: the System page's running-app card ------------------------------------------


class SystemRead(BaseModel):
    version: str
    rules_version: str
    # how this request reached the app (checks the proxy setup): client IP, scheme, LAN or not
    client_ip: str
    scheme: str
    lan: bool
    access: dict[str, Any]  # Cloudflare Access: enabled, team (never the audience tag)
    allowed_hosts: list[str]
    public_url: str | None  # TASK-024: PUBLIC_URL (None = not set)
    require_cloudflare: bool  # TASK-024: outside the LAN only through Cloudflare
    started_at: datetime  # TASK-024: when the backend started
    backup: dict[str, Any] | None  # None = no BACKUP_STATUS_FILE configured
    signin_locks: list[dict[str, Any]]
    errors: list[dict[str, Any]]


@router.get("/system", response_model=SystemRead)
async def system_info() -> SystemRead:
    settings = get_settings()
    client = current_client.get()
    return SystemRead(
        version=app_version(),
        rules_version=settings.RULES_VERSION,
        client_ip=client.ip if client else "unknown",
        scheme=client.scheme if client else "http",
        lan=client.lan if client else False,
        access=access.describe(),
        allowed_hosts=[h.strip() for h in settings.ALLOWED_HOSTS.split(",") if h.strip()],
        public_url=settings.PUBLIC_URL or None,
        require_cloudflare=settings.REQUIRE_CLOUDFLARE,
        started_at=STARTED_AT,
        backup=backup_status(),
        signin_locks=[
            {"key": lock.key, "seconds": lock.seconds, "failures": lock.failures}
            for lock in signin.locked()
        ],
        errors=errors.recent(),
    )


# --- email (TASK-023 phase 2) -------------------------------------------------------------------


class EmailStatus(BaseModel):
    enabled: bool  # SMTP_HOST and MAIL_FROM set
    missing: list[str]  # the settings still empty
    links: bool  # PUBLIC_URL set: invite and reset mails can carry their link
    host: str | None
    port: int
    sender: str | None
    reply_to: str | None
    last: dict[str, Any] | None  # at, kind, ok, tries, error (since the last start)
    sent: int
    failed: int


@router.get("/email", response_model=EmailStatus)
async def email_status() -> EmailStatus:
    return EmailStatus(**sender.status())


@router.post("/email/test", status_code=status.HTTP_202_ACCEPTED)
async def send_test_email(admin: CurrentAdmin, background: BackgroundTasks) -> dict[str, str]:
    """A test mail to the admin's own address, sent in the background: the System page then
    shows the result under "Last send"."""
    if not sender.queue(background, notices.test(admin.email)):
        raise HTTPException(status.HTTP_409_CONFLICT, detail="EMAIL_OFF")
    logger.info("Test email queued by %s", admin.id)
    return {"to": admin.email}
