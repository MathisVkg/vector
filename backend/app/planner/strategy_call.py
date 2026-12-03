"""The strategy call (prompt `planner_strategy/1`, TASK-012): the user's goal → `PlanStrategy`.

One model call: goal + form + equipment summary + level (limitations only with
`LLM_ALLOW_HEALTH_DATA`). The gateway retries once (invalid JSON, a rejected format, or an answer
cut at `max_tokens`); after that the plan uses `default_strategy(form)` with a fallback note.
"""

import json
import time
import uuid
from typing import Any

from app.config import get_settings
from app.llm_gateway import client
from app.llm_gateway.prompts import load_prompt
from app.planner.base import PlanContext
from app.planner.outline_call import planner_model
from app.planner.rule_planner import _Run
from app.planner.strategy import (
    FALLBACK_NOTE,
    Checks,
    FormValues,
    ModelAnswer,
    PlanStrategy,
    default_strategy,
    resolve,
)
from app.planner.texts import text_problem
from app.validator.rules_math import achievable_loads, exclusion

FEATURE = "planner_strategy"
MAX_TOKENS = 1500  # planner_strategy/3: a quote with every value
PRESET_TEXT = {
    "pull_priority": "more pulling: vertical pull mains, rows every session",
    "push_priority": "more pushing: overhead press mains, push-ups or presses every session",
    "single_leg_priority": "single-leg leg work every session",
    "posterior_chain": "hips and hamstrings: a hinge main every session, hip thrusts or bridges",
    "running_support": "for runners: single-leg work, calves, hip stability, no conditioning",
    "shoulder_health": "rotator cuff and shoulder blade work every session",
    "core_priority": "an extra core exercise every session",
    "conditioning": "a short conditioning finisher every session",
}


def checks_for(ctx: PlanContext) -> Checks:
    run = _Run(ctx)
    rctx = run.rctx
    cat = ctx.catalogue
    chains = ctx.rules.selection.slot_fallbacks

    def eligible(ex_id: str) -> bool:
        ex = cat.get(ex_id)
        return ex is not None and exclusion(ex, ex.pattern, rctx) is None

    def pattern_ok(pattern: str) -> bool:
        for p in (pattern, *chains.chain(pattern)):
            if any(exclusion(e, p, rctx) is None for e in cat.exercises if e.pattern == p):
                return True
        return False

    def summary_problem(text: str, names: set[str]) -> str | None:
        # the summary may name the strategy's preferred exercises (TASK-013)
        problem = text_problem(text, cat, names, allow_week_digits=True)
        return None if problem == "contains a digit" else problem  # "two sessions" or "2": both ok

    def name(ex_id: str) -> str:
        ex = cat.get(ex_id)
        return ex.name if ex is not None else ex_id

    return Checks(
        rules=ctx.rules,
        known=lambda i: cat.get(i) is not None,
        eligible=eligible,
        pattern_ok=pattern_ok,
        text_problem=summary_problem,
        name=name,
    )


def setup_summary(ctx: PlanContext) -> dict[str, Any]:
    caps = ctx.capabilities
    loads = {}
    for kind in ("dumbbell_pair", "dumbbell_single", "kettlebell", "barbell"):
        values = achievable_loads(caps, kind) or []
        if values:
            loads[kind] = [min(values), max(values)]
    return {
        "equipment": sorted(caps.equipment),
        "best_support": caps.support.value if caps.support else None,
        "load_ranges_kg": loads,
    }


def eligible_by_pattern(ctx: PlanContext) -> dict[str, list[str]]:
    """Exercise ids passing the §10.1 hard filters for this person, by pattern."""
    rctx = _Run(ctx).rctx
    by_pattern: dict[str, list[str]] = {}
    for ex in sorted(ctx.catalogue.exercises, key=lambda e: e.id):
        if exclusion(ex, ex.pattern, rctx) is None:
            by_pattern.setdefault(ex.pattern, []).append(ex.id)
    return by_pattern


def strategy_facts(ctx: PlanContext, form: FormValues, goal: str) -> dict[str, Any]:
    by_pattern = eligible_by_pattern(ctx)
    facts: dict[str, Any] = {
        "goal": goal,
        "form": {
            "goal_mode": form.goal_mode,
            "sessions_per_week": form.sessions_per_week,
            "max_session_min": form.max_session_min,
            "days": list(form.days),
            "finisher": form.finisher,
        },
        "level": ctx.profile.level.value,
        "equipment": setup_summary(ctx),
        "exercises": by_pattern,
        "presets": {k: v for k, v in PRESET_TEXT.items() if k in ctx.rules.emphasis.presets},
        "patterns": [p for p in by_pattern if p != "conditioning"],
    }
    if get_settings().LLM_ALLOW_HEALTH_DATA and ctx.limitations:
        facts["joint_limitations"] = dict(ctx.limitations)
    return facts


async def ask_strategy(
    ctx: PlanContext, form: FormValues, goal: str, user_id: uuid.UUID | None
) -> tuple[PlanStrategy, dict[str, Any]]:
    """The strategy for `goal`, and the call's meta (latency, fallback reason, notes)."""
    started = time.monotonic()
    prompt = load_prompt(FEATURE)
    facts = strategy_facts(ctx, form, goal)
    settings = get_settings()
    res = await client.call(
        feature=FEATURE,
        prompt=prompt,
        system=prompt.render(),
        user="Facts (JSON):\n" + json.dumps(facts, ensure_ascii=False, separators=(",", ":")),
        schema=ModelAnswer,
        log_input={"goal": goal, "form": facts["form"]},
        user_id=user_id,
        model=planner_model(),
        timeout=settings.LLM_PLANNER_TIMEOUT_S,
        max_tokens=MAX_TOKENS,
    )
    meta: dict[str, Any] = {
        "prompt_version": prompt.version,
        "model": planner_model(),
        "latency_ms": res.latency_ms,
        "truncated": res.truncated,
    }
    if res.value is None:
        meta["fallback_reason"] = res.error
        strategy = default_strategy(form, FALLBACK_NOTE)
    else:
        strategy = resolve(res.value.to_answer(), form, checks_for(ctx), goal)
        meta["answer"] = res.value.model_dump(mode="json")
    meta["total_ms"] = int((time.monotonic() - started) * 1000)
    return strategy, meta
