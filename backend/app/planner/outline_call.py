"""The block outline call (prompt `planner_outline`). TASK-015: the model writes only the block
title, the block summary and one sentence per week; each week's title, volume level and focus
preset come from the goal's block (`block_weeks`, `week_title_keys`: translation keys), so the
texts can never contradict the week.

When the model is off, slow or wrong, the block uses `template_outline()` (translation keys
only). Every text passes the text checks (`texts.safe_text`); an empty or too long sentence is
replaced by the week's template sentence (`intent_key`); TASK-015: so is one under four words,
and a "Week N:" prefix is cut.
"""

import json
import re
import uuid
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from typing import Annotated, Any

from pydantic import BaseModel, Field

from app.config import get_settings
from app.llm_gateway import client
from app.llm_gateway.prompts import load_prompt
from app.planner.base import PlanContext
from app.planner.texts import LIMITS, safe_text
from app.plans.schema import PlanDraft
from app.rules.models import Goal

FEATURE = "planner_outline"
Step = Callable[[str, str, str | None], Awaitable[None]]  # (key, status, detail)


def Text(limit: int):  # noqa: N802 - a type factory
    # the limit is told in the description only: a `maxLength` made the server's grammar stop
    # the string mid-word (TASK-012, H2); a longer text is rejected by `safe_text`
    return Annotated[str, Field(description=f"Plain text, at most {limit} characters.")]


class OutlineWeekText(BaseModel):
    sentence: Text(LIMITS["week_intent"])


class BlockOutline(BaseModel):
    title: Text(LIMITS["outline_title"])
    summary: Text(LIMITS["outline_summary"])
    weeks: list[OutlineWeekText] = Field(min_length=4, max_length=4)


@dataclass
class OutlineResult:
    outline: dict[str, Any]
    meta: dict[str, Any]
    from_model: bool


@dataclass
class WeekResult:
    """A planned block / compare week before it is stored."""

    draft: PlanDraft
    meta: dict[str, Any]
    notes: dict[tuple[int, str], str] = field(default_factory=dict)
    sessions: dict[int, dict[str, str | None]] = field(default_factory=dict)


def planner_model() -> str:
    s = get_settings()
    return (s.LLM_PLANNER_MODEL or s.LLM_MODEL).strip()


def meta_json(meta: dict) -> dict:
    """JSON-safe copy for the database."""
    return json.loads(json.dumps(meta, default=str))


DEFAULT_LEVELS = ("normal", "normal", "high", "low")


def block_weeks(goal: Goal | None, emphasis: Iterable[str] = ()) -> list[dict[str, Any]]:
    """The 4 weeks of a block: volume level, focus preset (one of the strategy's presets) and
    whether it is a ramp week (an easier start, goal `ramp`). Without a goal: normal, normal,
    high, low."""
    if goal is None:
        return [{"n": i + 1, "volume_level": lv, "preset": None, "ramp": False}
                for i, lv in enumerate(DEFAULT_LEVELS)]  # fmt: skip
    presets = set(emphasis)
    return [
        {
            "n": i + 1,
            "volume_level": w.volume_level,
            "preset": w.preset if w.preset in presets else None,
            "ramp": bool(goal.ramp and w.sets_factor is not None and w.sets_factor < 1),
        }
        for i, w in enumerate(goal.block)
    ]


def week_title_keys(week: dict[str, Any]) -> list[str]:
    """The week's title as translation keys, joined with " · " by the app: "Pulling focus",
    "Shoulder health focus · Higher volume", "Lighter week", "Easier start"; "Week {n}" when
    there is nothing else to say."""
    keys = []
    if week.get("ramp"):
        keys.append("week_title_ramp")
    if week.get("preset"):
        keys.append(f"week_title_{week['preset']}")
    if week.get("volume_level") == "high":
        keys.append("week_title_high")
    elif week.get("volume_level") == "low":
        keys.append("week_title_low")
    return keys or ["week_title_plain"]


def intent_key(week: dict[str, Any]) -> str:
    """The template sentence of a week (used when the model's sentence is missing or bad)."""
    return week_title_keys(week)[0].replace("week_title_", "week_intent_", 1)


def template_outline(weeks: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """The outline without the model: translation keys only."""
    weeks = weeks or block_weeks(None)
    return {
        "title": "",
        "title_key": "block_title_default",
        "summary": "",
        "summary_key": "block_summary_default",
        "weeks": [
            {
                "n": w["n"],
                "title_keys": week_title_keys(w),
                "focus": "",
                "intent": "",
                "intent_key": intent_key(w),
                "volume_level": w["volume_level"],
                "deload": w["volume_level"] == "low",
                "emphasis": w["preset"],
            }
            for w in weeks
        ],
        "session_pattern": "",
        "key_exercises": [],
    }


def outline_brief(ctx: PlanContext, goal: str, weeks: list[dict[str, Any]]) -> dict[str, Any]:
    """Only what the texts need: the goal, the profile, the strategy and the weeks (TASK-015:
    the week presets and levels are given, not chosen)."""
    req = ctx.request
    brief: dict[str, Any] = {
        "goal": goal,
        "profile": {
            "level": ctx.profile.level.value,
            "sessions_per_week": req.sessions_per_week,
            "max_session_min": req.max_session_min,
        },
        "weeks": [{k: w[k] for k in ("n", "volume_level", "preset", "ramp")} for w in weeks],
    }
    if ctx.strategy is not None:
        st = ctx.strategy
        brief["strategy"] = {
            "goal_id": st.goal_id,
            "emphasis": list(st.emphasis),
            "required_patterns": list(st.required_patterns),
            "external_activity": st.external_activity.model_dump(),
        }
    return brief


async def _no_step(_key: str, _status: str, _detail: str | None) -> None:
    return None


_WEEK_PREFIX = re.compile(r"^\s*week\s*\d+\s*[:.,\-–—]\s*", re.IGNORECASE)
SENTENCE_MIN_WORDS = 4


def week_sentence(text: str) -> str:
    """The model's week sentence without a "Week N:" prefix (the title says it); too short
    ("Week") counts as missing (TASK-015 live check)."""
    t = _WEEK_PREFIX.sub("", text or "").strip()
    if len(t.split()) < SENTENCE_MIN_WORDS:
        return ""
    return t[0].upper() + t[1:]


async def ask_outline(
    ctx: PlanContext,
    goal: str,
    user_id: uuid.UUID | None,
    step: Step | None = None,
    weeks: list[dict[str, Any]] | None = None,
) -> OutlineResult:
    step = step or _no_step
    weeks = weeks or block_weeks(None)
    out = template_outline(weeks)
    await step("outline", "running", None)
    brief = outline_brief(ctx, goal, weeks)
    text = json.dumps(brief, ensure_ascii=False, separators=(",", ":"))
    prompt = load_prompt(FEATURE)
    settings = get_settings()
    res = await client.call(
        feature=FEATURE,
        prompt=prompt,
        system=prompt.render(),
        user=text,
        schema=BlockOutline,
        log_input={"goal": goal, "brief_chars": len(text), "brief": brief},
        user_id=user_id,
        model=planner_model(),
        timeout=settings.LLM_PLANNER_TIMEOUT_S,
        max_tokens=settings.LLM_MAX_TOKENS,
    )
    meta: dict[str, Any] = {
        "brief_chars": len(text),
        "prompt_version": prompt.version,
        "calls": [{"feature": FEATURE, "latency_ms": res.latency_ms, "ok": res.value is not None,
                   "error": res.error, "truncated": res.truncated}],
    }  # fmt: skip
    if res.value is None:
        await step("outline", "done", None)
        meta["fallback_reason"] = res.error
        return OutlineResult(out, meta, False)
    o = res.value
    cat = ctx.catalogue

    def safe(value: str, limit: str) -> str:
        return safe_text(value, cat, set(), "", allow_week_digits=True,
                         max_chars=LIMITS[limit]).text  # fmt: skip

    out["title"] = safe(o.title, "outline_title")
    out["summary"] = safe(o.summary, "outline_summary")
    replaced = 0
    for w, text_week in zip(out["weeks"], o.weeks, strict=True):
        sentence = week_sentence(safe(text_week.sentence, "week_intent"))
        if sentence:
            w["intent"] = sentence
            w["intent_key"] = None
        else:  # empty, too long or failing a text check: the template sentence stays
            replaced += 1
    meta["sentences_replaced"] = replaced
    await step("outline", "done", None)
    return OutlineResult(out, meta, True)
