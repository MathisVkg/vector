"""TASK-023 phase 2: sending mail through any SMTP server (Brevo in production).

Plain `smtplib`, no provider SDK. A request never waits for SMTP: routes hand the mail to
FastAPI's background tasks (`queue`), which run after the response is sent. Each mail gets 3
tries with a short backoff. The log and the System page get the kind of mail, the try and the
error – never the password, the recipient or the links (they hold tokens).

Email is off while SMTP_HOST or MAIL_FROM is empty: nothing is sent and the app works as in
phase 1 (the admin copies the links).
"""

import ipaddress
import logging
import smtplib
import ssl
import threading
import time
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import formatdate, make_msgid, parseaddr
from typing import Any

from fastapi import BackgroundTasks

from app.config import get_settings
from app.mail.templates import Mail

logger = logging.getLogger(__name__)

TRIES = 3
BACKOFF = (2.0, 6.0)  # seconds before the 2nd and the 3rd try (tests set 0)
TIMEOUT = 20.0


class MailError(Exception):
    pass


def enabled() -> bool:
    s = get_settings()
    return bool(s.SMTP_HOST.strip() and s.MAIL_FROM.strip())


def links_enabled() -> bool:
    """Mails with a link (invite, reset) also need PUBLIC_URL: a link from the request's Host
    would be wrong (TASK-023 1.1)."""
    return enabled() and bool(get_settings().PUBLIC_URL.strip())


# --- what the System page shows ---------------------------------------------------------------

_lock = threading.Lock()
_last: dict[str, Any] | None = None
_counts = {"sent": 0, "failed": 0}


def _record(kind: str, ok: bool, tries: int, error: str | None) -> None:
    global _last
    with _lock:
        _last = {"at": datetime.now(UTC), "kind": kind, "ok": ok, "tries": tries,
                 "error": error}  # fmt: skip
        _counts["sent" if ok else "failed"] += 1


def status() -> dict[str, Any]:
    s = get_settings()
    missing = [n for n in ("SMTP_HOST", "MAIL_FROM") if not getattr(s, n).strip()]
    with _lock:
        last = dict(_last) if _last else None
        counts = dict(_counts)
    return {
        "enabled": not missing,
        "missing": missing,
        "links": bool(s.PUBLIC_URL.strip()),
        "host": s.SMTP_HOST.strip() or None,
        "port": s.SMTP_PORT,
        "sender": s.MAIL_FROM.strip() or None,
        "reply_to": s.MAIL_REPLY_TO.strip() or None,
        "last": last,
        **counts,
    }


def reset_status() -> None:
    """Tests only."""
    global _last
    with _lock:
        _last = None
        _counts.update(sent=0, failed=0)


# --- sending ------------------------------------------------------------------------------------


def _message(mail: Mail) -> EmailMessage:
    s = get_settings()
    msg = EmailMessage()
    msg["From"] = s.MAIL_FROM.strip()
    msg["To"] = mail.to
    if s.MAIL_REPLY_TO.strip():
        msg["Reply-To"] = s.MAIL_REPLY_TO.strip()
    msg["Subject"] = mail.subject
    msg["Date"] = formatdate(localtime=False)
    domain = parseaddr(s.MAIL_FROM)[1].rpartition("@")[2] or None
    msg["Message-ID"] = make_msgid(domain=domain)
    msg["Auto-Submitted"] = "auto-generated"
    msg.set_content(mail.text)
    msg.add_alternative(mail.html, subtype="html")
    return msg


def _loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _send_once(msg: EmailMessage) -> None:
    s = get_settings()
    host, port = s.SMTP_HOST.strip(), s.SMTP_PORT
    password = s.SMTP_PASSWORD.get_secret_value()
    context = ssl.create_default_context()
    if port == 465:
        smtp: smtplib.SMTP = smtplib.SMTP_SSL(host, port, timeout=TIMEOUT, context=context)
    else:
        smtp = smtplib.SMTP(host, port, timeout=TIMEOUT)
    with smtp:
        smtp.ehlo()
        if port != 465:
            if smtp.has_extn("starttls"):
                smtp.starttls(context=context)
                smtp.ehlo()
            elif not _loopback(host):
                raise MailError("the server offers no STARTTLS; not sending in clear")
        if s.SMTP_USER.strip():
            smtp.login(s.SMTP_USER.strip(), password)
        smtp.send_message(msg)


def _clean(exc: BaseException) -> str:
    """The error for the log and the System page, without secrets."""
    text = f"{type(exc).__name__}: {exc}"[:300]
    password = get_settings().SMTP_PASSWORD.get_secret_value()
    if password:
        text = text.replace(password, "***")
    return text


def send(mail: Mail) -> bool:
    """Send now, with up to 3 tries (blocking: call it in the background, see `queue`)."""
    if not enabled():
        return False
    msg = _message(mail)
    error = ""
    for attempt in range(1, TRIES + 1):
        try:
            _send_once(msg)
        except (OSError, smtplib.SMTPException, MailError) as exc:
            error = _clean(exc)
            if attempt < TRIES:
                logger.warning("Mail '%s' failed (try %d of %d): %s", mail.kind, attempt, TRIES,
                               error)  # fmt: skip
                time.sleep(BACKOFF[min(attempt - 1, len(BACKOFF) - 1)])
            continue
        logger.info("Mail '%s' sent (try %d)", mail.kind, attempt)
        _record(mail.kind, True, attempt, None)
        return True
    logger.error("Mail '%s' not sent after %d tries: %s", mail.kind, TRIES, error)
    _record(mail.kind, False, TRIES, error)
    return False


def queue(background: BackgroundTasks, mail: Mail) -> bool:
    """Send after the response (in a worker thread). False when email is off."""
    if not enabled():
        return False
    background.add_task(send, mail)
    return True
