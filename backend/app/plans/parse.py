"""Free-text week description -> planner options (TASK-009 Part B).

The model only reads the text; this module decides. Every option is checked against the rules
like `/plans/generate` would; an invalid one is dropped and explained in a note. Pain, climbing
and exercise requests only become notes (hints), never options, and are never stored.
"""

import re
import uuid
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.llm_gateway import client
from app.llm_gateway.prompts import load_prompt
from app.planner.base import InvalidRequest, check_days
from app.plans.schema import WEEKDAYS, Weekday
from app.rules.models import RuleSet

FEATURE = "parse_request"
MINUTES_STEP = 5  # the form offers 5-minute steps


class ParsedRequest(BaseModel):
    """What the model returns. Only what the text says; nulls / empty lists otherwise."""

    sessions_per_week: int | None = None
    max_session_min: int | None = None
    goal_mode: str | None = None
    days: list[Weekday] = []
    days_since_last_session: int | None = None
    pain: list[str] = Field(default=[], description="body parts mentioned as painful or injured")
    climbing: bool = False
    exercises: list[str] = Field(default=[], description="exercises the text asks for or avoids")

    @field_validator("days", mode="before")
    @classmethod
    def _short_days(cls, value: object) -> object:
        # "Monday" / "MON" -> "mon"
        if isinstance(value, list):
            return [v.strip().lower()[:3] if isinstance(v, str) else v for v in value]
        return value


class ParsedOptions(BaseModel):
    """The same fields as `/plans/generate`; only what the text says is filled in."""

    sessions_per_week: int | None = None
    max_session_min: int | None = None
    goal_mode: str | None = None
    days: list[Weekday] | None = None
    days_since_last_session: int | None = None


class ParseNote(BaseModel):
    code: str  # translation key suffix: parse_note_<code>
    params: dict[str, str] = {}
    message: str  # the English text (API clients without translations)


class ParseResult(BaseModel):
    options: ParsedOptions
    notes: list[ParseNote]
    source: Literal["llm", "unavailable"]


MESSAGES = {
    "sessions_range": "{value} sessions a week isn't possible: pick {min} to {max}.",
    "minutes_range": "{value} minutes isn't possible: pick {min} to {max} minutes.",
    "minutes_rounded": "{value} minutes was rounded to {rounded}.",
    "goal_unknown": "The goal “{value}” isn't one of the plan goals.",
    "days_count": "{count} days were listed for {sessions} sessions: pick the days in the form.",
    "days_spacing": "{sessions} sessions on {days} is too close together: "
    "pick days with a rest day between.",
    "days_since_invalid": "The time since your last session wasn't clear.",
    "pain": "You mentioned {part} pain. You can add it as a limitation in your profile.",
    "climbing": "Climbing days aren't used by the planner yet.",
    "exercises": "Use Swap on the card after generating.",
    "nothing": "Nothing in the text changes the form.",
}


def note(code: str, **params: object) -> ParseNote:
    p = {k: str(v) for k, v in params.items()}
    return ParseNote(code=code, params=p, message=MESSAGES[code].format(**p))


def _day_list(days: list[str]) -> str:
    ordered = sorted(days, key=WEEKDAYS.index)
    return ", ".join(d.capitalize() for d in ordered)


def _body_part(text: str) -> str:
    """A short plain body-part word for the note (the model's words are not trusted)."""
    clean = re.sub(r"[^a-z \-]", "", text.lower()).strip()
    return re.sub(r"\s+", " ", clean)[:30]


def validate_parsed(parsed: ParsedRequest, rules: RuleSet) -> tuple[ParsedOptions, list[ParseNote]]:
    """Check every field like `/plans/generate`; drop invalid ones with a note."""
    inputs = rules.rule_set.inputs
    opts = ParsedOptions()
    notes: list[ParseNote] = []

    spw = parsed.sessions_per_week
    if spw is not None:
        if spw in inputs.sessions_per_week:
            opts.sessions_per_week = spw
        else:
            notes.append(note("sessions_range", value=spw, min=inputs.sessions_per_week.min,
                              max=inputs.sessions_per_week.max))  # fmt: skip

    minutes = parsed.max_session_min
    if minutes is not None:
        rounded = int(round(minutes / MINUTES_STEP) * MINUTES_STEP)
        if rounded in inputs.max_session_min:
            opts.max_session_min = rounded
            if rounded != minutes:
                notes.append(note("minutes_rounded", value=minutes, rounded=rounded))
        else:
            notes.append(note("minutes_range", value=minutes, min=inputs.max_session_min.min,
                              max=inputs.max_session_min.max))  # fmt: skip

    if parsed.goal_mode is not None:
        mode = parsed.goal_mode.strip().lower().replace(" ", "_")
        if mode in {m.value for m in rules.rule_set.goal_modes}:
            opts.goal_mode = mode
        elif mode:
            notes.append(note("goal_unknown", value=parsed.goal_mode.strip()[:40]))

    days = list(dict.fromkeys(parsed.days))  # unique, first order kept
    if days:
        # "Mon, Wed and Fri" without a count means three sessions.
        sessions = opts.sessions_per_week or len(days)
        if len(days) != sessions:
            notes.append(note("days_count", count=len(days), sessions=sessions))
        elif sessions not in inputs.sessions_per_week:
            notes.append(note("sessions_range", value=sessions, min=inputs.sessions_per_week.min,
                              max=inputs.sessions_per_week.max))  # fmt: skip
        else:
            try:
                opts.days = list(check_days(rules, sessions, tuple(days)))
                opts.sessions_per_week = sessions
            except InvalidRequest:
                notes.append(note("days_spacing", sessions=sessions, days=_day_list(days)))

    since = parsed.days_since_last_session
    if since is not None:
        if 0 <= since <= 365:
            opts.days_since_last_session = since
        else:
            notes.append(note("days_since_invalid"))

    parts = list(dict.fromkeys(p for p in (_body_part(x) for x in parsed.pain) if p))
    notes.extend(note("pain", part=p) for p in parts[:3])
    if parsed.climbing:
        notes.append(note("climbing"))
    if any(e.strip() for e in parsed.exercises):
        notes.append(note("exercises"))
    if not notes and opts == ParsedOptions():
        notes.append(note("nothing"))
    # The same problem can come from two fields ("1 session" + "only Friday"): say it once.
    unique = list({(n.code, tuple(sorted(n.params.items()))): n for n in notes}.values())
    return opts, unique


async def parse_request(
    text: str, week_start: date | None, today: date, rules: RuleSet, user_id: uuid.UUID
) -> ParseResult:
    prompt = load_prompt(FEATURE)
    modes = ", ".join(m.value for m in rules.rule_set.goal_modes)
    today_text = f"{today.isoformat()} ({WEEKDAYS[today.weekday()]})"
    system = prompt.render(goal_modes=modes, today=today_text)
    context = f"Today: {today_text}."
    if week_start:
        context += f" The week being planned starts on Monday {week_start.isoformat()}."
    user = f"{context}\nDescription: {text}"
    result = await client.call(
        feature=FEATURE,
        prompt=prompt,
        system=system,
        user=user,
        schema=ParsedRequest,
        log_input={"text": text, "today": today.isoformat(),
                   "week_start": week_start.isoformat() if week_start else None},
        user_id=user_id,
    )  # fmt: skip
    if result.value is None:
        return ParseResult(options=ParsedOptions(), notes=[], source="unavailable")
    options, notes = validate_parsed(result.value, rules)
    return ParseResult(options=options, notes=notes, source="llm")
