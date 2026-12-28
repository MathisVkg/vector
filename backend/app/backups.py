"""TASK-027: the backups the backup service made (deploy/backup/backup.sh), and asking it for work.

The backend mounts the backups folder read only and has no `pg_dump`: "Back up now", deleting a
manual copy and the restore check are small request files in BACKUP_REQUEST_DIR (the only folder
of the backup service it can write). The service picks one up within about 15 seconds, says what
runs in `running.json` and leaves the result in `last_request.json`."""

import json
import os
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from app.config import get_settings

FOLDERS = {"daily": "nightly", "weekly": "weekly", "manual": "manual"}  # folder -> kind
NAME = re.compile(r"vector-\d{4}-\d{2}-\d{2}_\d{6}")
KINDS = ("nightly", "weekly", "manual", "start")
# a request nobody picked up in this time: the backup service isn't running (or is an old image)
PICKUP = timedelta(minutes=2)
# a job this old was interrupted (the service clears its own marker when it starts)
JOB_MAX = timedelta(hours=3)


class BackupError(Exception):
    """A refused request: the code is the API's answer."""

    def __init__(self, code: str, extra: dict[str, Any] | None = None):
        self.code = code
        self.extra = extra or {}
        super().__init__(code)


@dataclass(frozen=True)
class BackupFile:
    id: str  # "manual/vector-2026-12-28_180000"
    kind: str
    created_at: datetime
    size: int
    ok: bool = True
    note: str | None = None
    sha256: str | None = None
    duration_s: int | None = None
    error: str | None = None
    downloadable: bool = False

    @property
    def folder(self) -> str:
        return self.id.split("/")[0]


def folder() -> Path | None:
    status = get_settings().BACKUP_STATUS_FILE
    return Path(status).parent if status is not None else None


def request_dir() -> Path | None:
    path = get_settings().BACKUP_REQUEST_DIR
    return Path(path) if path is not None else None


def _json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _time(value: Any) -> datetime | None:
    try:
        when = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return when if when.tzinfo else when.replace(tzinfo=UTC)


def _count(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


# --- the list -------------------------------------------------------------------------------


def list_backups() -> list[BackupFile]:
    """Every backup, newest first: from its note file, or (made before 1.2.0) from the dump's own
    folder, time and size. A note without a dump is a failed backup."""
    root = folder()
    out: list[BackupFile] = []
    for name, kind in FOLDERS.items() if root is not None else ():
        try:
            files = {p.name: p for p in (root / name).iterdir()}
        except OSError:
            continue
        stems = {n.rsplit(".", 1)[0] for n in files if n.endswith((".dump", ".json"))}
        for stem in stems:
            if not NAME.fullmatch(stem):
                continue
            item = _read(f"{name}/{stem}", kind, files.get(f"{stem}.dump"),
                         files.get(f"{stem}.json"))  # fmt: skip
            if item is not None:
                out.append(item)
    return sorted(out, key=lambda b: (b.created_at, b.id), reverse=True)


def _read(id_: str, kind: str, dump: Path | None, note: Path | None) -> BackupFile | None:
    data = (_json(note) if note is not None else None) or {}
    size, when = None, None
    if dump is not None:
        try:
            stat = dump.stat()
        except OSError:
            return None  # just removed
        size, when = stat.st_size, datetime.fromtimestamp(stat.st_mtime, UTC)
    elif data.get("ok") is not False:
        return None
    created = _time(data.get("created_at")) or when
    if created is None:
        return None
    return BackupFile(
        id=id_,
        kind=data["kind"] if data.get("kind") in KINDS else kind,
        created_at=created,
        size=size if size is not None else 0,
        ok=dump is not None,
        note=_text(data.get("note")),
        sha256=_text(data.get("sha256")),
        duration_s=_count(data.get("duration_s")),
        error=_text(data.get("error")),
        downloadable=dump is not None and os.access(dump, os.R_OK),
    )


def find(folder_: str, name: str) -> BackupFile | None:
    return next((b for b in list_backups() if b.id == f"{folder_}/{name}"), None)


def dump_path(backup: BackupFile) -> Path:
    root = folder()
    assert root is not None  # the backup came from its list
    return root / f"{backup.id}.dump"


def to_replace(keep: int) -> list[BackupFile]:
    """The oldest manual copies the service removes once one more is made (it keeps `keep`)."""
    manual = [b for b in list_backups() if b.folder == "manual" and b.ok]
    return manual[max(0, keep - 1) :][::-1]


# --- what runs --------------------------------------------------------------------------------


def restore_check() -> dict[str, Any] | None:
    """The last restore check (None: none yet, or an unreadable file)."""
    root = folder()
    data = _json(root / "restore_check.json") if root is not None else None
    if data is None or data.get("status") not in ("passed", "failed"):
        return None
    counts = data.get("counts") if isinstance(data.get("counts"), dict) else {}
    return {
        "status": data["status"],
        "time": _text(data.get("time")),
        "file": _text(data.get("file")),
        "duration_s": _count(data.get("duration_s")),
        "counts": {
            str(k): {"backup": _count(v.get("backup")), "live": _count(v.get("live"))}
            for k, v in counts.items()
            if isinstance(v, dict)
        },
        "error": _text(data.get("error")),
    }


def last_request() -> dict[str, Any] | None:
    root = folder()
    data = _json(root / "last_request.json") if root is not None else None
    if data is None or not _text(data.get("id")):
        return None
    return {
        "id": data["id"],
        "action": _text(data.get("action")),
        "ok": data.get("ok") is True,
        "time": _text(data.get("time")),
        "error": _text(data.get("error")),
    }


def _waiting() -> list[tuple[Path, datetime]]:
    """Requests not picked up yet, with their time."""
    where = request_dir()
    out = []
    try:
        for path in where.glob("*.json") if where is not None else ():
            out.append((path, datetime.fromtimestamp(path.stat().st_mtime, UTC)))
    except OSError:
        pass
    return out


def busy(now: datetime | None = None) -> dict[str, Any] | None:
    """The job that runs or waits to be picked up; None: free."""
    now = now or datetime.now(UTC)
    root = folder()
    running = _json(root / "running.json") if root is not None else None
    if running is not None:
        since = _time(running.get("started_at"))
        if since is not None and now - since < JOB_MAX:
            return {"state": "running", "action": _text(running.get("action")),
                    "id": _text(running.get("id")), "since": since}  # fmt: skip
    for path, since in _waiting():
        if now - since < PICKUP:
            data = _json(path) or {}
            return {"state": "waiting", "action": _text(data.get("action")), "id": path.stem,
                    "since": since}  # fmt: skip
    return None


def service_state() -> str:
    """Whether the app can ask for work: ok / off (not set up, or a backup image from before
    1.2.0) / silent (a request wasn't picked up)."""
    root, where = folder(), request_dir()
    if root is None or where is None or not (_json(root / "service.json") or {}).get("requests"):
        return "off"
    if not os.access(where, os.W_OK | os.X_OK):
        return "off"
    now = datetime.now(UTC)
    if busy(now) is None and any(now - since >= PICKUP for _, since in _waiting()):
        return "silent"
    return "ok"


# --- asking for work ---------------------------------------------------------------------------


def clean_note(note: str | None) -> str:
    """One line without control characters."""
    return " ".join("".join(c if c.isprintable() else " " for c in note or "").split())


def ask(action: str, user_id: uuid.UUID, *, note: str = "", file: str = "") -> str:
    """Write the request; one at a time. Nothing awaits between the check and the file, and the
    app runs as one process, so two clicks can't both pass."""
    if service_state() == "off":
        raise BackupError("BACKUP_SERVICE_OFF")
    if busy() is not None:
        raise BackupError("BACKUP_RUNNING")
    where = request_dir()
    assert where is not None
    id_ = uuid.uuid4().hex
    body = {"id": id_, "action": action, "requested_by": str(user_id),
            "time": datetime.now(UTC).isoformat(timespec="seconds"), "file": file,
            "note": clean_note(note)}  # fmt: skip
    try:
        for old, _ in _waiting():  # never picked up: replaced
            old.unlink(missing_ok=True)
        tmp = where / f"{id_}.tmp"
        # ASCII with \" and \uXXXX: the service copies the note as it is into its own JSON
        tmp.write_text(json.dumps(body), encoding="ascii")
        tmp.replace(where / f"{id_}.json")
    except OSError as exc:
        raise BackupError("BACKUP_SERVICE_OFF") from exc
    return id_
