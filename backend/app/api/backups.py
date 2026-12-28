"""TASK-027: System → Backups (admins only): the list, "Back up now", download, deleting a manual
copy and the restore check. There is no restore here: it stays a manual step."""

import logging
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app import backups
from app.api.me import check_password
from app.profiles.users import CurrentAdmin, UserManager, current_admin, get_user_manager
from app.security.throttle import backup_download_limit, backup_request_limit
from app.system import backup_status

# Every action is one INFO line: when, who, what, which backup. Never at ERROR: those lines are
# shown on the System page.
logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/admin/backups", tags=["admin"], dependencies=[Depends(current_admin)]
)  # fmt: skip


class BackupRead(BaseModel):
    id: str
    kind: str  # nightly / weekly / manual / start
    created_at: datetime
    size: int
    ok: bool
    note: str | None
    sha256: str | None
    duration_s: int | None
    error: str | None
    downloadable: bool  # False: made before 1.2.0 (readable by root only) or failed
    deletable: bool  # manual copies only


class BusyRead(BaseModel):
    state: str  # waiting / running
    action: str | None  # nightly / backup / delete / restore_check
    id: str | None
    since: datetime


class BackupsRead(BaseModel):
    configured: bool  # BACKUP_STATUS_FILE is set
    service: str  # ok / off / silent
    status: dict[str, Any] | None  # as on GET /admin/system (schedule, last run, restore check)
    items: list[BackupRead]
    replaces: list[BackupRead]  # the manual copies one more manual backup removes
    busy: BusyRead | None
    last_request: dict[str, Any] | None


class BackupNow(BaseModel):
    note: str | None = Field(None, max_length=120)
    # the ids of `replaces` the user confirmed
    replace: list[str] = Field(default_factory=list, max_length=100)


class Asked(BaseModel):
    id: str


class PasswordBody(BaseModel):
    password: str = Field(max_length=1024)


def _read(b: backups.BackupFile) -> BackupRead:
    return BackupRead(
        id=b.id, kind=b.kind, created_at=b.created_at, size=b.size, ok=b.ok, note=b.note,
        sha256=b.sha256, duration_s=b.duration_s, error=b.error, downloadable=b.downloadable,
        deletable=b.folder == "manual",
    )  # fmt: skip


def _replaces() -> list[backups.BackupFile]:
    schedule = (backup_status() or {}).get("schedule") or {}
    return backups.to_replace(int(schedule.get("keep_manual", 5)))


def _limit(limit, key: str) -> None:
    if not limit.hit(key):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            detail="BACKUP_TOO_MANY",
            headers={"Retry-After": str(int(limit.window))},
        )


def _ask(action: str, admin, **kw) -> Asked:
    try:
        id_ = backups.ask(action, admin.id, **kw)
    except backups.BackupError as exc:
        off = exc.code == "BACKUP_SERVICE_OFF"
        code = status.HTTP_503_SERVICE_UNAVAILABLE if off else status.HTTP_409_CONFLICT
        raise HTTPException(code, detail=exc.code) from None
    logger.info("Backup action=%s request=%s backup=%s by=%s", action, id_, kw.get("file") or "-",
                admin.id)  # fmt: skip
    return Asked(id=id_)


def _find(folder: str, name: str) -> backups.BackupFile:
    found = backups.find(folder, name)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="BACKUP_NOT_FOUND")
    return found


@router.get("", response_model=BackupsRead)
async def list_backups() -> BackupsRead:
    return BackupsRead(
        configured=backups.folder() is not None,
        service=backups.service_state(),
        status=backup_status(),
        items=[_read(b) for b in backups.list_backups()],
        replaces=[_read(b) for b in _replaces()],
        busy=backups.busy(),
        last_request=backups.last_request(),
    )


@router.post("", status_code=status.HTTP_202_ACCEPTED, response_model=Asked)
async def back_up_now(body: BackupNow, admin: CurrentAdmin) -> Asked:
    """Ask the backup service for a manual backup. Past the manual limit the oldest copy goes:
    the request has to name it (409 BACKUP_MANUAL_LIMIT otherwise)."""
    if backups.busy() is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="BACKUP_RUNNING")
    if {b.id for b in _replaces()} - set(body.replace):
        raise HTTPException(status.HTTP_409_CONFLICT, detail="BACKUP_MANUAL_LIMIT")
    _limit(backup_request_limit, str(admin.id))
    return _ask("backup", admin, note=body.note or "")


@router.post("/restore-check", status_code=status.HTTP_202_ACCEPTED, response_model=Asked)
async def run_restore_check(admin: CurrentAdmin) -> Asked:
    if backups.busy() is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="BACKUP_RUNNING")
    _limit(backup_request_limit, str(admin.id))
    return _ask("restore_check", admin)


@router.delete(
    "/{folder}/{name}", status_code=status.HTTP_202_ACCEPTED, response_model=Asked
)  # fmt: skip
async def delete_backup(folder: str, name: str, admin: CurrentAdmin) -> Asked:
    """Manual copies only (the service checks it again); the rotation removes the others."""
    found = _find(folder, name)
    if found.folder != "manual":
        raise HTTPException(status.HTTP_409_CONFLICT, detail="BACKUP_NOT_MANUAL")
    return _ask("delete", admin, file=f"{found.id}.dump")


@router.post("/{folder}/{name}/download")
async def download_backup(
    folder: str,
    name: str,
    body: PasswordBody,
    request: Request,
    admin: CurrentAdmin,
    manager: Annotated[UserManager, Depends(get_user_manager)],
) -> FileResponse:
    """The dump itself (everyone's data): only after the admin's password, counted like a
    sign-in, and at most 10 an hour."""
    found = _find(folder, name)
    check_password(request, admin, manager, body.password)
    if not found.downloadable:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="BACKUP_NOT_READABLE")
    _limit(backup_download_limit, str(admin.id))
    logger.info("Backup action=download backup=%s by=%s", found.id, admin.id)
    return FileResponse(
        backups.dump_path(found),
        media_type="application/octet-stream",
        filename=f"{name}.dump",
        headers={"Cache-Control": "no-store"},
    )
