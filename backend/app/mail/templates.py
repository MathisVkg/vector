"""TASK-023 phase 2: the mail texts (plain text + simple HTML in the app's look).

The words live in `messages/<locale>.json`, in the same message format as the frontend
(Paraglide / inlang: flat keys, `{name}` placeholders), so a French file can be added later.
The HTML has inline styles only: no images, fonts or anything else loaded from outside, and
no tracking.
"""

import json
from dataclasses import dataclass
from datetime import datetime
from functools import cache
from html import escape
from pathlib import Path
from urllib.parse import urlsplit

from app.clock import zone

MESSAGES = Path(__file__).parent / "messages"
DEFAULT_LOCALE = "en"

# the app's colours (frontend/src/lib/styles/tokens.css)
BG, SURFACE, BORDER = "#0b0d10", "#14181e", "#232932"
TEXT, MUTED, ACCENT, ON_ACCENT = "#f2f4f7", "#9aa3ae", "#c6f432", "#0b0d10"
FONT = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif"


@cache
def _messages(locale: str) -> dict[str, str]:
    path = MESSAGES / f"{locale}.json"
    if not path.is_file():
        path = MESSAGES / f"{DEFAULT_LOCALE}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    return {k: v for k, v in data.items() if not k.startswith("$")}


def t(key: str, locale: str = DEFAULT_LOCALE, **params: object) -> str:
    text = _messages(locale).get(key) or _messages(DEFAULT_LOCALE)[key]
    for name, value in params.items():
        text = text.replace("{" + name + "}", str(value))
    return text


def format_date(when: datetime, tz: str | None, locale: str = DEFAULT_LOCALE, *,
                with_time: bool = False) -> str:  # fmt: skip
    """`24 December 2026` (or `…, 11:05`) in the user's time zone."""
    local = when.astimezone(zone(tz))
    parts = {
        "day": local.day,
        "month": t(f"mail_month_{local.month}", locale),
        "year": local.year,
        "time": f"{local:%H:%M}",
    }
    return t("mail_date_time" if with_time else "mail_date", locale, **parts)


@dataclass(frozen=True)
class Mail:
    kind: str  # invite | reset | changed | deleted | test (logs and the System page)
    to: str
    subject: str
    text: str
    html: str


def _site(public_url: str) -> str:
    return urlsplit(public_url).netloc or "vector"


def render(kind: str, to: str, *, public_url: str, locale: str = DEFAULT_LOCALE,
           link: str | None = None, **params: object) -> Mail:  # fmt: skip
    """One mail: title, paragraphs, an optional button with its link, the closing lines."""
    k = f"mail_{kind}"
    paragraphs = [t(f"{k}_body", locale, **params)]
    after: list[str] = []
    if kind in ("invite", "reset"):
        after = [t(f"{k}_expiry", locale, **params), t(f"{k}_ignore", locale)]
    footer = t("mail_footer", locale, site=_site(public_url))
    subject = t(f"{k}_subject", locale)
    title = t(f"{k}_title", locale)

    # plain text
    lines = [title, "", *paragraphs, ""]
    if link:
        lines += [f"{t(f'{k}_action', locale)}:", link, ""]
    lines += [*after, "", "--", footer]
    text = "\n".join(lines).replace("\n\n\n", "\n\n").strip() + "\n"

    # HTML
    p = f"margin:0 0 16px;font:16px/1.5 {FONT};color:{TEXT};"
    small = f"margin:0 0 12px;font:14px/1.5 {FONT};color:{MUTED};"
    body = [f'<p style="{p}">{escape(x)}</p>' for x in paragraphs]
    if link:
        href = escape(link, quote=True)
        body.append(
            f'<p style="margin:24px 0;"><a href="{href}" style="display:inline-block;'
            f"padding:12px 20px;border-radius:10px;background:{ACCENT};color:{ON_ACCENT};"
            f'font:600 16px {FONT};text-decoration:none;">{escape(t(f"{k}_action", locale))}'
            "</a></p>"
        )
    body += [f'<p style="{small}">{escape(x)}</p>' for x in after]
    if link:
        body.append(
            f'<p style="{small}">{escape(t("mail_link_hint", locale))}<br>'
            f'<span style="color:{TEXT};word-break:break-all;">{escape(link)}</span></p>'
        )
    html = (
        f'<!doctype html><html lang="{locale}"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width">'
        # TASK-024: the dark background on every outer layer (Proton showed a white frame
        # around the dark mail): body + bgcolor on the full-width wrapper, dark color scheme
        '<meta name="color-scheme" content="dark">'
        '<meta name="supported-color-schemes" content="dark">'
        f"<style>:root{{color-scheme:dark;supported-color-schemes:dark;}}"
        f"html,body{{margin:0;padding:0;background:{BG};}}</style>"
        f"<title>{escape(subject)}</title></head>"
        f'<body bgcolor="{BG}" style="margin:0;padding:0;background:{BG};color-scheme:dark;">'
        f'<table role="presentation" width="100%" bgcolor="{BG}" cellpadding="0" '
        f'cellspacing="0" border="0" style="width:100%;background:{BG};">'
        f'<tr><td align="center" bgcolor="{BG}" style="padding:32px 16px;background:{BG};">'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        f'style="max-width:520px;">'
        f'<tr><td style="padding:0 0 20px;font:700 24px {FONT};color:{TEXT};">'
        f'vector<span style="color:{ACCENT};">.</span></td></tr>'
        f'<tr><td style="background:{SURFACE};border:1px solid {BORDER};border-radius:14px;'
        f'padding:28px 24px;">'
        f'<h1 style="margin:0 0 16px;font:700 22px {FONT};color:{TEXT};">{escape(title)}</h1>'
        f"{''.join(body)}</td></tr>"
        f'<tr><td style="padding:20px 4px 0;font:12px/1.5 {FONT};color:{MUTED};">'
        f"{escape(footer)}</td></tr>"
        "</table></td></tr></table></body></html>"
    )
    return Mail(kind=kind, to=to, subject=subject, text=text, html=html)
