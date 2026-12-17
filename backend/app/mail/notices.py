"""TASK-023 phase 2: the five mails the app sends (2.2 plus the System page's test mail)."""

from datetime import datetime

from app.config import get_settings
from app.mail.templates import Mail, format_date, render


def _public_url() -> str:
    return get_settings().PUBLIC_URL.strip().rstrip("/")


def invite(to: str, url: str, expires_at: datetime, tz: str | None) -> Mail:
    date = format_date(expires_at, tz, with_time=True)
    return render("invite", to, public_url=_public_url(), link=url, date=date)


def reset(to: str, url: str, expires_at: datetime, tz: str | None) -> Mail:
    date = format_date(expires_at, tz, with_time=True)
    return render("reset", to, public_url=_public_url(), link=url, date=date)


def password_changed(to: str) -> Mail:
    return render("changed", to, public_url=_public_url())


def account_closed(to: str, purge_after: datetime, tz: str | None) -> Mail:
    return render("deleted", to, public_url=_public_url(), date=format_date(purge_after, tz))


def test(to: str) -> Mail:
    return render("test", to, public_url=_public_url())
