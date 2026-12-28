"""TASK-020: what the System page shows about the running app – the version (the `VERSION`
file, baked into the image), the last backup (the status file the backup service writes) and
the most recent server errors (in memory, without personal data)."""

import json
import logging
import threading
from collections import deque
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.backups import restore_check
from app.config import get_settings


def _version_file() -> Path:
    here = Path(__file__).resolve()
    candidates = (here.parents[1] / "VERSION", here.parents[2] / "VERSION")  # image, repo
    return next((c for c in candidates if c.is_file()), candidates[-1])


@lru_cache
def app_version() -> str:
    try:
        return _version_file().read_text(encoding="utf-8").strip() or "unknown"
    except OSError:
        return "unknown"


# --- backups ------------------------------------------------------------------------------


def backup_status() -> dict[str, Any] | None:
    """The backup service's status file (deploy/backup/backup.sh), or None when not configured.
    Shape: {"status": "ok"|"error", "time": ISO, "file": name, "size_bytes": n, "message": …}."""
    path = get_settings().BACKUP_STATUS_FILE
    if path is None:
        return None
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"status": "none"}
    except (OSError, ValueError):
        return {"status": "unreadable"}
    if not isinstance(data, dict):
        return {"status": "unreadable"}
    keep = ("status", "time", "file", "size_bytes", "message", "last_ok_time", "last_ok_size",
            "last_manual_time", "last_manual_size")  # fmt: skip
    out = {k: data.get(k) for k in keep if k in data}
    if not out.get("last_manual_time"):  # "" before the first manual backup
        out.pop("last_manual_time", None)
        out.pop("last_manual_size", None)
    out["schedule"] = backup_schedule(data)
    out["restore_check"] = restore_check()  # TASK-027
    return out


# TASK-024: the backup service's defaults (docker-compose.yml), for a status file written by
# an older backup image that doesn't name its schedule yet
BACKUP_DEFAULTS = {"time": "03:30", "tz": "Europe/Brussels", "daily": 7, "weekly": 4, "manual": 5}


def backup_schedule(data: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
    """TASK-024: when the nightly backup runs (and its next run) and how many copies are kept,
    from the status file (`known`: False = the defaults, the file doesn't say)."""
    known = isinstance(data.get("schedule"), str) and bool(data.get("schedule"))
    at = str(data["schedule"]) if known else BACKUP_DEFAULTS["time"]
    tz_name = str(data.get("tz") or BACKUP_DEFAULTS["tz"])

    def count(key: str) -> int:
        value = data.get(f"keep_{key}")
        return value if isinstance(value, int) and value >= 0 else int(BACKUP_DEFAULTS[key])

    return {
        "known": known,
        "time": at,
        "tz": tz_name,
        "next_run": next_run(at, tz_name, now),
        "keep_daily": count("daily"),
        "keep_weekly": count("weekly"),
        "keep_manual": count("manual"),
    }


def next_run(at: str, tz_name: str, now: datetime | None = None) -> str | None:
    """The next `HH:MM` in the zone, as an ISO time (None: unreadable time or zone)."""
    try:
        hour, minute = (int(x) for x in at.split(":"))
        zone = ZoneInfo(tz_name)
        local = (now or datetime.now(UTC)).astimezone(zone)
        run = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
    except (ValueError, ZoneInfoNotFoundError):
        return None
    if run <= local:
        run = (run + timedelta(days=1)).replace(hour=hour, minute=minute)
    return run.isoformat()


# TASK-024: when this process started ("No server errors since the last start")
STARTED_AT = datetime.now(UTC)


# --- recent server errors -----------------------------------------------------------------


class ErrorBuffer(logging.Handler):
    """The last `size` ERROR records: the time, the logger, the message *template* (the
    `%s` arguments are left out, so no email, IP or payload gets in) and the exception type."""

    def __init__(self, size: int = 20) -> None:
        super().__init__(level=logging.ERROR)
        self.items: deque[dict[str, Any]] = deque(maxlen=size)
        self._items_lock = threading.Lock()

    def emit(self, record: logging.LogRecord) -> None:
        try:
            template = str(record.msg).splitlines()[0][:200] if record.msg else ""
            exc = record.exc_info[0].__name__ if record.exc_info and record.exc_info[0] else None
            item = {
                "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
                "logger": record.name,
                "message": template,
                "exception": exc,
            }
            with self._items_lock:
                self.items.append(item)
        except Exception:  # a logging handler must never raise
            self.handleError(record)

    def recent(self) -> list[dict[str, Any]]:
        with self._items_lock:
            return list(reversed(self.items))

    def clear(self) -> None:
        with self._items_lock:
            self.items.clear()


errors = ErrorBuffer()


def install_error_buffer() -> None:
    """Attach the buffer to the root logger and uvicorn's (which doesn't propagate)."""
    for name in ("", "uvicorn"):
        log = logging.getLogger(name)
        if errors not in log.handlers:
            log.addHandler(errors)
