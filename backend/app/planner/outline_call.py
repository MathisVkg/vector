"""The block outline call (prompt `planner_outline`, TASK-011; TASK-013: the only model call of
a block besides the strategy). The model names the block and writes each week's focus, intent,
volume level, deload and focus preset; the RulePlanner builds every week (strategist mode).

When the model is off, slow or wrong, the block uses `template_outline()`. Every text passes the
text checks (`texts.safe_text`); key exercises must be eligible for this person; a week's preset
must be one of the strategy's presets.
"""

import json
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, model_validator

from app.config import get_settings
from app.llm_gateway import client
from app.llm_gateway.prompts import load_prompt
from app.planner.base import PlanContext
from app.planner.texts import LIMITS, safe_text
from app.plans.schema import PlanDraft

FEATURE = "planner_outline"
Step = Callable[[str, str, str | None], Awaitable[None]]  # (key, status, detail)


def Text(limit: int):  # noqa: N802 - a type factory
    # the limit is told in the description only: a `maxLength` made the server's grammar stop
    # the string mid-word (TASK-012, H2); a longer text is rejected by `safe_text`
    return Annotated[str, Field(description=f"Plain text, at most {limit} characters.")]


class OutlineWeek(BaseModel):
    focus: Text(LIMITS["week_focus"])
    intent: Text(LIMITS["week_intent"])
    volume_level: Literal["low", "normal", "high"]
    deload: bool = False
    emphasis: str | None = None  # one of the strategy's presets for this week, or null


class BlockOutline(BaseModel):
    title: Text(LIMITS["outline_title"])
    summary: Text(LIMITS["outline_summary"])
    weeks: list[OutlineWeek] = Field(min_length=4, max_length=4)
    session_pattern: Text(LIMITS["session_pattern"])
    key_exercises: list[str] = Field(default=[], max_length=12)

    @model_validator(mode="after")
    def _one_deload(self) -> "BlockOutline":
        if sum(w.deload for w in self.weeks) > 1:
            raise ValueError("at most one deload week")
        return self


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


def template_outline() -> dict[str, Any]:
    """Used when the model can't write the outline: a plain progressive block."""
    levels = ["normal", "normal", "high", "low"]
    return {
        "title": "Four-week block",
        "summary": "A steady block: two normal weeks, a harder third week and a lighter fourth.",
        "weeks": [
            {
                "focus": f"Week {i + 1}",
                "intent": "",
                "volume_level": lv,
                "deload": i == 3,
                "emphasis": None,
            }
            for i, lv in enumerate(levels)
        ],  # fmt: skip
        "session_pattern": "",
        "key_exercises": [],
    }


def outline_brief(ctx: PlanContext, goal: str) -> dict[str, Any]:
    """Only what the outline needs: the goal, the strategy, the profile, the equipment and the
    exercise ids this person can do (by pattern)."""
    from app.planner.strategy_call import eligible_by_pattern, setup_summary

    req = ctx.request
    brief: dict[str, Any] = {
        "goal": goal,
        "profile": {
            "level": ctx.profile.level.value,
            "goal_mode": req.goal_mode.value,
            "sessions_per_week": req.sessions_per_week,
            "max_session_min": req.max_session_min,
        },
        "setup": setup_summary(ctx),
        "candidates": eligible_by_pattern(ctx),
    }
    if ctx.strategy is not None:
        st = ctx.strategy
        brief["strategy"] = {
            "summary": st.summary,
            "emphasis": list(st.emphasis),
            "required_patterns": list(st.required_patterns),
            "external_activity": st.external_activity.model_dump(),
        }
    return brief


async def _no_step(_key: str, _status: str, _detail: str | None) -> None:
    return None


async def ask_outline(
    ctx: PlanContext, goal: str, user_id: uuid.UUID | None, step: Step | None = None
) -> OutlineResult:
    step = step or _no_step
    await step("outline", "running", None)
    brief = outline_brief(ctx, goal)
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
        await step("outline", "done", "template outline (the assistant did not answer)")
        meta["fallback_reason"] = res.error
        return OutlineResult(template_outline(), meta, False)
    o = res.value
    cat = ctx.catalogue
    presets = set(ctx.strategy.emphasis) if ctx.strategy is not None else set()
    allowed = {i for ids in brief["candidates"].values() for i in ids}

    def safe(value: str, fallback: str, limit: str) -> str:
        return safe_text(value, cat, set(), fallback, allow_week_digits=True,
                         max_chars=LIMITS[limit]).text  # fmt: skip

    out = template_outline()
    out["title"] = safe(o.title, out["title"], "outline_title")
    out["summary"] = safe(o.summary, "", "outline_summary")
    out["session_pattern"] = safe(o.session_pattern, "", "session_pattern")
    out["key_exercises"] = [e for e in o.key_exercises if e in allowed][:8]
    out["weeks"] = [
        {
            "focus": safe(w.focus, f"Week {i + 1}", "week_focus"),
            "intent": safe(w.intent, "", "week_intent"),
            "volume_level": w.volume_level,
            "deload": w.deload,
            "emphasis": w.emphasis if w.emphasis in presets else None,
        }
        for i, w in enumerate(o.weeks)
    ]
    await step("outline", "done", out["title"])
    return OutlineResult(out, meta, True)
