"""TASK-020: what the System page shows about the running app – the version (the `VERSION`
file, baked into the image), the last backup (the status file the backup service writes) and
the most recent server errors (in memory, without personal data)."""

import json
import logging
import threading
from collections import deque
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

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
    keep = ("status", "time", "file", "size_bytes", "message", "last_ok_time", "last_ok_size")
    return {k: data.get(k) for k in keep if k in data}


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
